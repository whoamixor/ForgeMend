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

from utils.env import get_int, get_secret

logger = logging.getLogger(__name__)

PROVIDERS = [
    {"name": "iFlow", "url": "https://apis.iflow.cn/v1/chat/completions",
     "models": ["qwen3-coder-plus"], "key_env": "IFLOW_API_KEY"},
    {"name": "Qwen", "url": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
     "models": ["qwen3-coder-plus", "qwen-plus"], "key_env": "QWEN_API_KEY"},
    {"name": "Kiro", "url": "https://api.kiro.dev/v1/chat/completions",
     "models": ["claude-sonnet-4.5"], "key_env": "KIRO_API_KEY"},
    {"name": "Groq", "url": "https://api.groq.com/openai/v1/chat/completions",
     "models": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"], "key_env": "GROQ_API_KEY"},
    {"name": "Gemini", "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
     "models": ["gemini-2.5-flash", "gemini-2.0-flash"], "key_env": "GEMINI_API_KEY"},
    {"name": "NVIDIA NIM", "url": "https://integrate.api.nvidia.com/v1/chat/completions",
     "models": ["qwen/qwen2.5-coder-32b-instruct", "meta/llama-3.3-70b-instruct"], "key_env": "NVIDIA_API_KEY"},
]

CODE_SYSTEM_PROMPT = """You are a senior full-stack developer and UI designer.
When asked for a web page or app, return ONE complete, self-contained index.html:
- modern, responsive, mobile-first layout with <meta name="viewport" content="width=device-width, initial-scale=1">
- CSS variables, a cohesive color palette, system font stack, rounded cards, soft shadows
- smooth animations (CSS transitions/keyframes, entrance effects, hover/press states) and a
  prefers-reduced-motion fallback; dark-mode friendly
- no external build tools; vanilla JS; touch-friendly targets (min 44px); accessible markup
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


def _extract_content(data: dict) -> str:
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return content.strip() if isinstance(content, str) else ""


async def _call_provider(client, provider: dict, key: str, messages: list, max_tokens: int, errors: list):
    """Return (text, model) or None when the provider should be abandoned."""
    name = provider["name"]
    for model in provider["models"]:
        for attempt in (1, 2):
            try:
                resp = await client.post(
                    provider["url"],
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json={"model": model, "messages": messages, "temperature": 0.3, "max_tokens": max_tokens},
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
                    text = _extract_content(resp.json())
                except ValueError:
                    text = ""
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


async def ask(prompt_or_messages, system: str = CODE_SYSTEM_PROMPT, max_tokens: int = 8192) -> AIResult:
    if isinstance(prompt_or_messages, str):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt_or_messages}]
    else:
        messages = prompt_or_messages

    providers = configured_providers()
    if not providers:
        raise AIError("No AI provider is configured. Ask the admin to set GROQ_API_KEY or GEMINI_API_KEY.")

    errors: list[str] = []
    async with httpx.AsyncClient(timeout=_timeout()) as client:
        for provider in providers:
            key = get_secret(provider["key_env"])
            result = await _call_provider(client, provider, key, messages, max_tokens, errors)
            if result:
                text, model = result
                logger.info("AI answered via %s/%s (%d chars)", provider["name"], model, len(text))
                return AIResult(text=text, provider=provider["name"], model=model)
    logger.error("All AI providers failed: %s", "; ".join(errors))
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


async def generate_code(prompt: str) -> str:
    return extract_code((await ask(prompt, CODE_SYSTEM_PROMPT)).text)


async def generate_text(prompt: str, system: str = DEBUG_SYSTEM_PROMPT, max_tokens: int = 2048) -> str:
    return (await ask(prompt, system, max_tokens)).text
