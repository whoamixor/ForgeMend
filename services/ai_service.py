"""Multi-provider AI fallback chain (all providers speak the OpenAI chat API)."""
import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

import httpx

from utils.env import env_secret, env_str

logger = logging.getLogger(__name__)

# Providers are tried in order. Each may list several models; a 404 (model retired /
# not available to this key) moves to the next model of the same provider.
# Base URLs and models can be overridden with <PREFIX>_BASE_URL / <PREFIX>_MODEL.
PROVIDERS = [
    {"name": "Gemini", "prefix": "GEMINI", "key_env": "GEMINI_API_KEY",
     "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
     "models": ["gemini-2.5-flash", "gemini-2.0-flash"]},
    {"name": "Groq", "prefix": "GROQ", "key_env": "GROQ_API_KEY",
     "base_url": "https://api.groq.com/openai/v1",
     "models": ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]},
    {"name": "NVIDIA NIM", "prefix": "NVIDIA", "key_env": "NVIDIA_API_KEY",
     "base_url": "https://integrate.api.nvidia.com/v1",
     "models": ["qwen/qwen2.5-coder-32b-instruct", "meta/llama-3.3-70b-instruct"]},
    {"name": "iFlow", "prefix": "IFLOW", "key_env": "IFLOW_API_KEY",
     "base_url": "https://apis.iflow.cn/v1",
     "models": ["qwen3-coder-plus"]},
    {"name": "Qwen", "prefix": "QWEN", "key_env": "QWEN_API_KEY",
     # Intl endpoint. Mainland-China keys need QWEN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
     "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
     "models": ["qwen3-coder-plus", "qwen-plus"]},
    # Kiro has no public OpenAI-compatible endpoint: only used if KIRO_BASE_URL is set.
    {"name": "Kiro", "prefix": "KIRO", "key_env": "KIRO_API_KEY",
     "base_url": None, "models": ["claude-sonnet-4.5"]},
]

CONNECT_TIMEOUT = 10.0
READ_TIMEOUT = 75.0
MAX_PROMPT_CHARS = 8000
_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None  # injected by tests

DESIGN_RULES = (
    "For any web UI: output ONE self-contained file (inline CSS and JS, no external CDNs or fonts "
    "so it works offline inside an Android WebView). Include <meta name='viewport' "
    "content='width=device-width, initial-scale=1'>. Use a modern design: CSS variables for a "
    "cohesive palette, system-ui font stack with clear type scale, generous spacing, "
    "rounded cards, subtle shadows/gradients, responsive flex/grid layout, visible focus and "
    "hover/active states, smooth transitions (150-300ms), tasteful entrance animations, "
    "prefers-reduced-motion support and prefers-color-scheme dark mode. Make touch targets >= 44px."
)

CODE_PROMPT = (
    "You are a senior full-stack developer. Write clean, correct, production-ready code that "
    "runs as-is. Return ONLY one fenced code block, no commentary. " + DESIGN_RULES
)

EXPLAIN_PROMPT = (
    "You are a senior engineer helping debug code. Reply in this exact structure using Markdown:\n"
    "**Cause:** one or two sentences.\n**Fix:** short bullet list of changes.\n"
    "Then ONE fenced code block with the corrected code (only if code is involved).\n"
    "**Next step:** one sentence. Be concise and accurate; do not invent APIs."
)

_DEBUG_HINT = re.compile(
    r"(traceback|exception|stack ?trace|\berror\b|\bbug\b|doesn'?t work|not working|why (does|is|do)|"
    r"\bfix\b|\bdebug\b|\bexplain\b|what does|crash)", re.I)


def detect_intent(prompt: str) -> str:
    """'explain' for debugging/explanation requests, else 'code'."""
    if re.search(r"\b(create|build|make|generate|write|design)\b", prompt, re.I) and not re.search(
            r"traceback|exception", prompt, re.I):
        return "code"
    return "explain" if _DEBUG_HINT.search(prompt) else "code"


class AIUnavailableError(RuntimeError):
    """Raised when no provider produced a result. `attempts` is for logs/admin only."""

    def __init__(self, user_message: str, attempts: list[str]):
        super().__init__(user_message)
        self.user_message = user_message
        self.attempts = attempts


@dataclass
class GenerationResult:
    text: str
    provider: str
    model: str
    kind: str  # "code" | "explain"
    elapsed: float = 0.0
    attempts: list[str] = field(default_factory=list)


def configured_providers() -> list[dict]:
    """Providers with a usable key (placeholders like '...' are ignored)."""
    out = []
    for p in PROVIDERS:
        key = env_secret(p["key_env"])
        base = env_str(f"{p['prefix']}_BASE_URL", p["base_url"])
        if not key or not base:
            continue
        override = env_str(f"{p['prefix']}_MODEL")
        models = [override] if override else list(p["models"])
        out.append({"name": p["name"], "key": key, "url": base.rstrip("/") + "/chat/completions",
                    "models": models})
    return out


def parse_api_error(resp: httpx.Response) -> str:
    """Pull a human-readable message from OpenAI/Gemini style error bodies."""
    try:
        data = resp.json()
    except Exception:
        return (resp.text or "")[:200].strip() or resp.reason_phrase
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err.get("status") or err)[:300]
        return str(err)[:300]
    return str(data)[:200]


_FENCE = re.compile(r"```[\w+#.-]*[ \t]*\n(.*?)```", re.S)


def extract_code(text: str) -> str:
    """Return the largest fenced block, or the raw text when there is no fence."""
    blocks = _FENCE.findall(text)
    if blocks:
        return max(blocks, key=len).strip()
    # Unterminated fence (truncated output): drop the opening line only.
    m = re.match(r"\s*```[\w+#.-]*[ \t]*\n(.*)", text, re.S)
    return (m.group(1) if m else text).strip()


async def _call(client: httpx.AsyncClient, prov: dict, model: str, messages: list) -> tuple[str, str]:
    """One request. Returns (outcome, text_or_reason) where outcome is
    ok | next_model | next_provider | retry."""
    try:
        resp = await client.post(
            prov["url"],
            headers={"Authorization": f"Bearer {prov['key']}", "Content-Type": "application/json"},
            json={"model": model, "messages": messages, "temperature": 0.2, "max_tokens": 8192},
        )
    except httpx.TimeoutException:
        return "retry", "timeout"
    except httpx.HTTPError as e:
        return "next_provider", f"network error: {type(e).__name__}: {e}"

    s = resp.status_code
    if s == 200:
        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except Exception:
            return "next_model", "unexpected response shape"
        if not content or not str(content).strip():
            return "next_model", "empty completion"
        return "ok", str(content)

    detail = parse_api_error(resp)
    if s in (401, 403):
        return "next_provider", f"{s} auth rejected ({detail}) - check the API key/permissions"
    if s == 400 and re.search(r"api key|api_key|invalid.*key", detail, re.I):
        return "next_provider", f"400 invalid API key ({detail})"
    if s in (404, 400):
        return "next_model", f"{s} model/endpoint problem ({detail})"
    if s == 429:
        return "next_provider", f"429 rate-limited/quota exhausted ({detail})"
    if s >= 500:
        return "retry", f"{s} upstream error ({detail})"
    return "next_provider", f"{s} {detail}"


async def generate(
    prompt: str,
    on_attempt: Optional[Callable[[str, str], Awaitable[None]]] = None,
    system: Optional[str] = None,
    kind: Optional[str] = None,
) -> GenerationResult:
    prompt = (prompt or "").strip()
    if not prompt:
        raise AIUnavailableError("Please describe what you want me to build.", [])
    if len(prompt) > MAX_PROMPT_CHARS:
        raise AIUnavailableError(
            f"That prompt is too long ({len(prompt)} characters). Keep it under {MAX_PROMPT_CHARS}.", [])

    kind = kind or detect_intent(prompt)
    messages = [{"role": "system", "content": system or (CODE_PROMPT if kind == "code" else EXPLAIN_PROMPT)},
                {"role": "user", "content": prompt}]

    providers = configured_providers()
    if not providers:
        logger.error("No AI provider has a valid API key. Set GEMINI_API_KEY and/or GROQ_API_KEY "
                     "(placeholders such as '...' are ignored).")
        raise AIUnavailableError(
            "AI generation isn't configured yet: no valid API key found. "
            "The bot admin needs to set GEMINI_API_KEY or GROQ_API_KEY.", [])

    attempts: list[str] = []
    started = time.monotonic()
    timeout = httpx.Timeout(READ_TIMEOUT, connect=CONNECT_TIMEOUT)
    async with httpx.AsyncClient(timeout=timeout, transport=_TRANSPORT) as client:
        for prov in providers:
            for model in prov["models"]:
                for attempt in (1, 2):
                    if on_attempt:
                        try:
                            await on_attempt(prov["name"], model)
                        except Exception:
                            logger.debug("on_attempt callback failed", exc_info=True)
                    outcome, info = await _call(client, prov, model, messages)
                    if outcome == "ok":
                        text = extract_code(info) if kind == "code" else info.strip()
                        elapsed = time.monotonic() - started
                        logger.info("AI ok provider=%s model=%s kind=%s %.1fs", prov["name"], model, kind, elapsed)
                        return GenerationResult(text, prov["name"], model, kind, elapsed, attempts)
                    note = f"{prov['name']}/{model}: {info}"
                    logger.warning("AI attempt failed: %s", note)
                    attempts.append(note)
                    if outcome == "retry" and attempt == 1:
                        await asyncio.sleep(1.5)
                        continue
                    break
                if outcome == "next_provider" or outcome == "retry":
                    break

    logger.error("All AI providers failed: %s", " | ".join(attempts))
    if all("429" in a for a in attempts):
        msg = "The AI providers are rate-limited right now. Wait a minute and try again."
    elif all(("401" in a or "403" in a or "invalid API key" in a) for a in attempts):
        msg = "The AI provider keys were rejected. The bot admin needs to check the API keys."
    else:
        msg = "All AI providers failed. Try again shortly."
    raise AIUnavailableError(msg, attempts)


async def generate_code(prompt: str) -> str:
    """Backwards compatible helper returning only the text."""
    return (await generate(prompt)).text
