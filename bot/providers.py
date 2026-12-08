"""Gemini (primary) -> Groq (fallback) chain with a truncation guard."""
import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

import httpx

from bot import strings
from bot.constants import CHAIN, PROVIDER_SPECS
from bot.ui import is_truncated
from utils.env import auth_headers, get_int, get_secret

logger = logging.getLogger(__name__)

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

PYTHON_SYSTEM_PROMPT = """You are a senior Python engineer. Return ONE complete, runnable script:
- correct imports, type hints, docstrings, a main() with an `if __name__ == "__main__":` guard
- explicit error handling and timeouts for I/O and network calls; logging instead of bare prints
- idiomatic standard library first; no placeholder stubs, TODOs or pseudo-code
Return ONLY one fenced ```python block, no explanations."""

ANDROID_SYSTEM_PROMPT = """You are a senior Android engineer (Kotlin or Java, as requested; Kotlin by default).
Return complete, compilable components that fit a standard Gradle project:
- package declaration, all imports, AndroidManifest entries and Gradle dependencies noted in comments
- lifecycle-aware code (ViewModel, coroutines or executors), null-safety, proper error handling
- no placeholder stubs, TODOs or elided bodies
Return one fenced block per file, each preceded by its path on its own line."""

_PY_RE = re.compile(r"\b(python|\.py|pip|asyncio|django|flask|fastapi)\b", re.I)
_ANDROID_RE = re.compile(r"\b(kotlin|java|gradle|jetpack|compose|activity|fragment|\.kt)\b", re.I)
_WEB_RE = re.compile(r"\b(html|web ?page|website|landing|css)\b", re.I)


def system_for(prompt: str) -> str:
    """Pick the system prompt for a request: Android, Python, otherwise the web default."""
    if _WEB_RE.search(prompt):
        return CODE_SYSTEM_PROMPT
    if _ANDROID_RE.search(prompt):
        return ANDROID_SYSTEM_PROMPT
    if _PY_RE.search(prompt):
        return PYTHON_SYSTEM_PROMPT
    return CODE_SYSTEM_PROMPT


RETRY_DELAY = 1.5  # seconds; tests set this to 0


class ProviderError(RuntimeError):
    """No provider produced a complete answer. ``str(e)`` is safe to show users."""


@dataclass
class AIResult:
    text: str
    provider: str
    model: str


Caller = Callable[[list, int, list], Awaitable[Optional[tuple]]]
Notice = Callable[[str], Awaitable[None]]


def provider_specs() -> list[dict]:
    return [{"id": pid, "name": PROVIDER_SPECS[pid]["label"], **PROVIDER_SPECS[pid]} for pid in CHAIN]


def configured_providers() -> list[dict]:
    return [p for p in provider_specs() if get_secret(p["key_env"])]


def classify_status(status: int) -> str:
    if status in (401, 403):
        return "skip_provider"
    if status == 404:
        return "next_model"
    if status == 429:
        return "next_provider"
    if status >= 500:
        return "retry"
    return "next_provider"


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


async def _http_call(client, provider: dict, key: str, messages: list, max_tokens: int, errors: list):
    """Return (text, model), or None when this provider should be abandoned."""
    name = provider["name"]
    for model in provider["models"]:
        for attempt in (1, 2):
            try:
                resp = await client.post(
                    provider["url"],
                    headers=auth_headers(key, **{"Content-Type": "application/json"}),
                    json={"model": model, "messages": messages, "temperature": 0.3, "max_tokens": max_tokens},
                )
            except httpx.TimeoutException:
                if attempt == 1:
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                errors.append(f"{name}: timed out")
                return None
            except httpx.HTTPError as exc:
                errors.append(f"{name}: network error")
                logger.error("%s network error (%s)", name, type(exc).__name__)
                return None
            if resp.status_code == 200:
                try:
                    text = _extract_content(resp.json())
                except ValueError:
                    text = ""
                if text:
                    return text, model
                errors.append(f"{name}: empty response")
                return None
            action = classify_status(resp.status_code)
            if action == "skip_provider":
                errors.append(f"{name}: key rejected (HTTP {resp.status_code})")
                return None
            if action == "next_model":
                errors.append(f"{name}: model {model} not found")
                break
            if action == "retry":
                if attempt == 1:
                    await asyncio.sleep(RETRY_DELAY)
                    continue
                errors.append(f"{name}: server error {resp.status_code}")
                return None
            errors.append(f"{name}: " + ("rate limited" if resp.status_code == 429 else f"HTTP {resp.status_code}"))
            return None
    return None


def _make_caller(pid: str) -> Caller:
    async def call(messages: list, max_tokens: int, errors: list):
        spec = provider_specs()[CHAIN.index(pid)]
        key = get_secret(spec["key_env"])
        async with httpx.AsyncClient(timeout=_timeout()) as client:
            return await _http_call(client, spec, key, messages, max_tokens, errors)
    return call


CALLERS: dict[str, Caller] = {pid: _make_caller(pid) for pid in CHAIN}


async def _run_chain(messages: list, max_tokens: int, callers: dict, require_keys: bool,
                     on_notice: Optional[Notice], state: dict) -> AIResult:
    chain = [pid for pid in CHAIN if pid in callers
             and (not require_keys or get_secret(PROVIDER_SPECS[pid]["key_env"]))]
    if not chain:
        raise ProviderError(strings.NO_PROVIDER)
    errors: list[str] = []
    for i, pid in enumerate(chain):
        try:
            result = await callers[pid](messages, max_tokens, errors)
        except Exception as exc:  # a broken provider must never break the chain
            logger.error("%s raised %s", pid, type(exc).__name__)
            errors.append(f"{pid}: {type(exc).__name__}")
            result = None
        if result:
            text, model = result
            return AIResult(text=text, provider=PROVIDER_SPECS[pid]["label"], model=model)
        if i + 1 < len(chain) and not state.get("notified"):
            state["notified"] = True
            if on_notice:
                try:
                    await on_notice(strings.FALLBACK_NOTICE)
                except Exception:
                    pass
    logger.error("All providers failed: %s", "; ".join(errors))
    reason = errors[-1] if errors else ""
    raise ProviderError(f"{strings.ALL_FAILED} Reason: {reason}." if reason else strings.ALL_FAILED)


async def ask(prompt_or_messages, system: str = CODE_SYSTEM_PROMPT, max_tokens: int = 8192, *,
              on_notice: Optional[Notice] = None, callers: Optional[dict] = None) -> AIResult:
    """Ask the chain. Truncated output is retried once with a stricter prompt, then rejected."""
    if isinstance(prompt_or_messages, str):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt_or_messages}]
    else:
        messages = list(prompt_or_messages)
    require_keys = callers is None
    callers = callers if callers is not None else CALLERS
    state: dict = {}

    result = await _run_chain(messages, max_tokens, callers, require_keys, on_notice, state)
    if not is_truncated(result.text):
        return result
    logger.warning("Truncated output from %s; retrying once", result.provider)
    strict = messages + [{"role": "user", "content": strings.RETRY_PROMPT}]
    result = await _run_chain(strict, max_tokens, callers, require_keys, on_notice, state)
    if is_truncated(result.text):
        raise ProviderError(strings.TRUNCATED)
    return result


_FENCE_RE = re.compile(r"```[ \t]*([\w+#.-]*)[ \t]*\r?\n(.*?)```", re.DOTALL)


def extract_code(text: str) -> str:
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
    """One-token live probe per configured provider, for the status screen. No key material."""
    import time

    async def probe(provider: dict) -> dict:
        key = get_secret(provider["key_env"])
        model = provider["models"][0]
        start = time.monotonic()
        status, detail = "error", ""
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=10.0)) as client:
                resp = await client.post(
                    provider["url"], headers=auth_headers(key, **{"Content-Type": "application/json"}),
                    json={"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5},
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
