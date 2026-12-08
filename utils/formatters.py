import html
import re

_FENCE = re.compile(r"```[ \t]*([\w+#.-]*)[ \t]*\r?\n(.*?)(?:```|\Z)", re.DOTALL)
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_INLINE = re.compile(r"`([^`\n]+)`")


def format_code_block(code: str, lang: str = "", max_length: int = 3900) -> str:
    escaped = html.escape(code.strip())
    if len(escaped) > max_length:
        escaped = escaped[:max_length] + "\n..."
    cls = f' class="language-{html.escape(lang)}"' if re.fullmatch(r"[\w+#.-]+", lang or "") else ""
    return f"<pre><code{cls}>{escaped}</code></pre>"


def _inline(text: str) -> str:
    out = html.escape(text)
    out = _INLINE.sub(r"<code>\1</code>", out)
    return _BOLD.sub(r"<b>\1</b>", out)


def render_markdown(text: str) -> str:
    """Convert the AI's markdown subset (fences, **bold**, `code`) to Telegram HTML."""
    parts, pos = [], 0
    for m in _FENCE.finditer(text):
        parts.append(_inline(text[pos:m.start()]))
        parts.append(format_code_block(m.group(2), m.group(1), max_length=10**7))
        pos = m.end()
    parts.append(_inline(text[pos:]))
    return "".join(parts).strip()


def looks_like_html(code: str) -> bool:
    low = code.lower()
    return "<!doctype html" in low or "<html" in low


def guess_extension(code: str) -> str:
    if looks_like_html(code):
        return "html"
    head = code.lstrip()[:200]
    if re.search(r"^(import |from \w+ import |def |class )", head, re.MULTILINE):
        return "py"
    if re.search(r"\b(const|let|function|=>)\b", head):
        return "js"
    return "txt"


DEBUG_RE = re.compile(
    r"traceback|exception|error|bug|crash|fail|not working|doesn'?t work|broken|fix |why (is|does)|stack ?trace",
    re.IGNORECASE,
)


def is_debug_request(prompt: str) -> bool:
    return bool(DEBUG_RE.search(prompt or ""))


def format_duration(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 60}:{s % 60:02d}"
