"""Multi-provider AI client with classified error handling and fallback.

Per request, HTTP status handling:
  401/403   -> key rejected, skip the provider
  404       -> model unavailable, try the provider's next model
  429       -> rate limited, move to the next provider
  5xx/timeout -> retry once, then move to the next provider
  network   -> move to the next provider
"""
import asyncio
import logging
import re
from dataclasses import dataclass

import httpx

from utils.env import auth_headers, get_env, get_int, get_secret

logger = logging.getLogger(__name__)

# Free-tier friendly chain: Gemini first, Groq as the fast fallback.
# Model IDs checked against ai.google.dev/gemini-api/docs/models and console.groq.com/docs/models (2026-12-08).
# Override without a redeploy: GEMINI_MODELS / GROQ_MODELS (comma separated, first = preferred).
PROVIDERS = [
    {"name": "Gemini", "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
     "models": ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-4-hydrogen"],
     "key_env": "GEMINI_API_KEY", "models_env": "GEMINI_MODELS"},
    {"name": "Groq", "url": "https://api.groq.com/openai/v1/chat/completions",
     "models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
     "key_env": "GROQ_API_KEY", "models_env": "GROQ_MODELS",
     "extra": {"reasoning_effort": "low"}},  # gpt-oss are reasoning models: keep thinking short, leave room for code
]

CODE_SYSTEM_PROMPT = """You are a senior full-stack developer and UI designer.
When asked for a web page or app, return ONE complete, self-contained index.html:
- modern, responsive, mobile-first layout with <meta name="viewport" content="width=device-width, initial-scale=1">
- CSS variables, a cohesive color palette, system font stack, rounded cards, soft shadows
- smooth animations (CSS transitions/keyframes, entrance effects, hover/press states) and a
  prefers-reduced-motion fallback; dark-mode friendly
- no external build tools or CDN links (the page is packaged into an Android WebView app and must work offline);
  vanilla JS; touch-friendly targets (min 44px); accessible markup; respect safe-area insets
- keep it focused (under ~600 lines) and ALWAYS finish the file: it must end with </body></html>
Return ONLY one fenced code block with the full file, no explanations."""

DEBUG_SYSTEM_PROMPT = """You are a senior engineer helping debug code. Reply in exactly this structure:
**Cause:** one or two sentences naming the root cause.
**Fix:** short numbered steps.
Then the corrected code or command in a fenced code block with a language tag.
Be concise and specific; do not repeat the user's input."""


class AIError(RuntimeError):
    """Raised when no provider could answer. ``str(e)`` is safe to show users."""


@dataclass
class AIResult:
    text: str
    provider: str
    model: str


RETRY_DELAY = 1.5  # seconds; tests set this to 0


def models_for(provider: dict) -> list[str]:
    raw = get_env(provider.get("models_env", "")) if provider.get("models_env") else None
    custom = [m.strip() for m in (raw or "").split(",") if m.strip() and re.fullmatch(r"[\w./:-]+", m.strip())]
    return custom or list(provider["models"])


def configured_providers() -> list[dict]:
    return [p for p in PROVIDERS if get_secret(p["key_env"])]


def classify_status(status: int) -> str:
    if status in (401, 403):
        return "skip_provider"
    if status == 404:
        return "next_model"
    if status == 429:
        return "next_provider"
    if status >= 500:
        return "retry"
    return "next_provider"  # other 4xx (400, 413, 422...)


def _timeout() -> httpx.Timeout:
    read = float(get_int("AI_TIMEOUT_SECONDS", 120) or 120)
    return httpx.Timeout(connect=10.0, read=read, write=30.0, pool=10.0)


def _extract_content(data: dict) -> tuple[str, bool]:
    """Return (text, truncated). truncated is True when the model stopped at the token limit."""
    try:
        choice = data["choices"][0]
        content = choice["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return "", False
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    text = content.strip() if isinstance(content, str) else ""
    return text, choice.get("finish_reason") in ("length", "max_tokens")


async def _call_provider(client, provider: dict, key: str, messages: list, max_tokens: int, errors: list, cut_off: list):
    """Return (text, model) or None when the provider should be abandoned."""
    name = provider["name"]
    for model in models_for(provider):
        for attempt in (1, 2):
            try:
                resp = await client.post(
                    provider["url"],
                    headers=auth_headers(key, **{"Content-Type": "application/json"}),
                    json={"model": model, "messages": messages, "temperature": 0.3, "max_tokens": max_tokens,
                          **provider.get("extra", {})},
                )
            except httpx.TimeoutException:
                if attempt == 1:
                    logger.warning("%s/%s timeout, retrying once", name, model)
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                errors.append(f"{name}: timed out")
                logger.error("%s/%s timed out twice -> next provider", name, model)
                return None
            except httpx.HTTPError as exc:
                errors.append(f"{name}: network error")
                logger.error("%s network error (%s) -> next provider", name, type(exc).__name__)
                return None

            if resp.status_code == 200:
                try:
                    text, truncated = _extract_content(resp.json())
                except ValueError:
                    text, truncated = "", False
                if text and truncated:
                    errors.append(f"{name}: output cut off at the token limit")
                    logger.warning("%s/%s output truncated (finish_reason=length) -> next model", name, model)
                    cut_off.append(text)
                    break  # try the provider's next model, then the next provider
                if text:
                    return text, model
                errors.append(f"{name}: empty response")
                logger.error("%s/%s returned an empty/invalid body -> next provider", name, model)
                return None

            action = classify_status(resp.status_code)
            snippet = resp.text[:200].replace("\n", " ")
            if action == "skip_provider":
                errors.append(f"{name}: key rejected (HTTP {resp.status_code})")
                logger.error("%s HTTP %s: key rejected, skipping provider. %s", name, resp.status_code, snippet)
                return None
            if action == "next_model":
                logger.warning("%s model %s not found (404) -> next model", name, model)
                errors.append(f"{name}: model {model} not found")
                break
            if action == "retry":
                if attempt == 1:
                    logger.warning("%s/%s HTTP %s, retrying once", name, model, resp.status_code)
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                errors.append(f"{name}: server error {resp.status_code}")
                logger.error("%s HTTP %s twice -> next provider", name, resp.status_code)
                return None
            label = "rate limited" if resp.status_code == 429 else f"HTTP {resp.status_code}"
            errors.append(f"{name}: {label}")
            logger.warning("%s %s -> next provider. %s", name, label, snippet)
            return None
    return None


async def ask(prompt_or_messages, system: str = CODE_SYSTEM_PROMPT, max_tokens: int = 16384) -> AIResult:
    if isinstance(prompt_or_messages, str):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt_or_messages}]
    else:
        messages = prompt_or_messages

    providers = configured_providers()
    if not providers:
        raise AIError("No AI provider is configured. Ask the admin to set GROQ_API_KEY or GEMINI_API_KEY.")

    errors: list[str] = []
    cut_off: list[str] = []
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        for provider in providers:
            key = get_secret(provider["key_env"])
            result = await _call_provider(client, provider, key, messages, max_tokens, errors, cut_off)
            if result:
                text, model = result
                logger.info("AI answered via %s/%s (%d chars)", provider["name"], model, len(text))
                return AIResult(text=text, provider=provider["name"], model=model)
    logger.error("All AI providers failed: %s", "; ".join(errors))
    if cut_off:
        raise AIError("The answer was cut off at the model's length limit, so I did not use it. "
                      "Ask for a smaller or simpler result (fewer sections), or send Regenerate.")
    raise AIError(
        "All AI providers are unavailable right now (" + "; ".join(errors[:4]) + "). Try again in a minute."
    )


_FENCE_RE = re.compile(r"```[ \t]*([\w+#.-]*)[ \t]*\r?\n(.*?)```", re.DOTALL)


def extract_code(text: str) -> str:
    """Return the largest fenced block; tolerate an unterminated fence (truncated output)."""
    blocks = [m.group(2) for m in _FENCE_RE.finditer(text)]
    if blocks:
        return max(blocks, key=len).strip()
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```[\w+#.-]*[ \t]*\r?\n?", "", stripped)
        stripped = re.sub(r"\n?```\s*$", "", stripped)
    return stripped.strip()


async def generate_text(prompt: str, system: str = DEBUG_SYSTEM_PROMPT, max_tokens: int = 2048) -> str:
    return (await ask(prompt, system, max_tokens)).text


async def check_providers() -> list[dict]:
    """Live one-token probe per configured provider, for /status. Never includes key material."""
    import time

    async def probe(provider: dict) -> dict:
        key = get_secret(provider["key_env"])
        model = models_for(provider)[0]
        start = time.monotonic()
        status, detail = "error", ""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
                resp = await client.post(
                    provider["url"], headers=auth_headers(key, **{"Content-Type": "application/json"}),
                    json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 16,
                          **provider.get("extra", {})},
                )
            code = resp.status_code
            if code == 200:
                status = "ok"
            elif code in (401, 403):
                status, detail = "rejected", f"key rejected (HTTP {code})"
            elif code == 404:
                status, detail = "model", f"model {model} not found"
            elif code == 429:
                status, detail = "limited", "rate limited (key is valid)"
            else:
                detail = f"HTTP {code}"
        except httpx.TimeoutException:
            detail = "timed out"
        except (httpx.HTTPError, ValueError) as exc:
            detail = f"network error ({type(exc).__name__})"
        return {"name": provider["name"], "status": status, "detail": detail,
                "ms": int((time.monotonic() - start) * 1000)}

    return list(await asyncio.gather(*(probe(p) for p in configured_providers())))


def is_complete_html(code: str) -> bool:
    """A generated page must be closed; a missing </html> means the output was cut off."""
    low = code.lower()
    if "<html" not in low and "<!doctype" not in low:
        return True  # not a full page; nothing to verify
    return "</html>" in low and low.count("<script") <= low.count("</script>") and low.count("<style") <= low.count("</style>")
