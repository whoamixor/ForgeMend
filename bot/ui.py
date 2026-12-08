"""Safe-HTML helpers, truncation guard and calm screen layout."""
import html
import re

SEP = "━━━━━━━━━━━━━"
LIMIT = 3900

# Approved icon set (the only emojis the UI may use).
I_WAIT, I_GEAR, I_SPARK, I_OK, I_ERR, I_WARN = "⏳", "⚙️", "✨", "✅", "❌", "⚠️"
I_FAST, I_KEY, I_PKG, I_STAT, I_HELP, I_BACK = "⚡", "🔑", "📦", "📊", "❓", "◀"
I_HOME, I_NEW, I_LIST, I_BUILD, I_SIGN, I_SEND = "🏠", "🆕", "📋", "🏗", "🔏", "📤"
I_REFRESH, I_CACHE = "🔄", "♻️"

_STEP_ICONS = {1: I_WAIT, 2: I_GEAR, 3: I_SPARK}
_TAGS = ("b", "i", "code", "pre")
_TAG_RE = re.compile(r"<(/?)(b|i|code|pre)(?:\s[^>]*)?>", re.IGNORECASE)
_FENCE_BLOCK = re.compile(r"```.*?```", re.DOTALL)


def escape_html(text) -> str:
    return html.escape("" if text is None else str(text), quote=False)


def screen(icon: str, title: str, body: str = "") -> str:
    """{icon} <b>Title</b> / separator / short description."""
    head = f"{icon} <b>{title}</b>\n{SEP}"
    return f"{head}\n{body}" if body else head


def step_line(index: int, total: int, label: str) -> str:
    return f"{_STEP_ICONS.get(index, I_GEAR)} Step {index}/{total} · {escape_html(label)}"


def done_line(label: str) -> str:
    return f"{I_OK} {escape_html(label)}"


def _scan(fragment: str) -> list[str]:
    """Return the stack of tags left open in fragment (names, lower-case)."""
    stack: list[str] = []
    for m in _TAG_RE.finditer(fragment):
        name = m.group(2).lower()
        if m.group(1):
            if name in stack:
                while stack and stack.pop() != name:
                    pass
        else:
            stack.append(name)
    return stack


def balance_html(fragment: str) -> str:
    """Close tags left open at the end of the fragment."""
    stack = _scan(fragment)
    return fragment + "".join(f"</{t}>" for t in reversed(stack))


def _unmatched_close(fragment: str) -> bool:
    depth = {t: 0 for t in _TAGS}
    for m in _TAG_RE.finditer(fragment):
        name = m.group(2).lower()
        if m.group(1):
            if depth[name] == 0:
                return True
            depth[name] -= 1
        else:
            depth[name] += 1
    return False


def chunk_html(text: str, limit: int = LIMIT) -> list[str]:
    """Split on newline/space boundaries; every chunk is tag-balanced and <= limit."""
    if not text:
        return []
    chunks: list[str] = []
    carry: list[str] = []  # tags still open, reopened at the start of the next chunk
    rest = text
    while rest:
        prefix = "".join(f"<{t}>" for t in carry)
        budget = max(limit - len(prefix) - 40, 1)  # 40 chars reserved for closing tags
        if len(rest) <= budget:
            piece, rest = rest, ""
        else:
            window = rest[:budget]
            cut = max(window.rfind("\n"), window.rfind(" "))
            if cut <= 0:
                cut = budget
            lt, gt = window.rfind("<", 0, cut), window.rfind(">", 0, cut)
            if lt > gt and lt > 0:  # never split inside a tag
                cut = lt
            amp = window.rfind("&", 0, cut)
            if amp > 0 and ";" not in window[amp:cut]:  # nor inside an entity
                cut = amp
            piece, rest = rest[:cut], rest[cut:]
            if rest[:1] in ("\n", " "):
                rest = rest[1:]
        body = prefix + piece
        stack = _scan(body)
        chunks.append(body + "".join(f"</{t}>" for t in reversed(stack)))
        carry = stack
    return chunks


def is_truncated(text) -> bool:
    """True when AI output looks cut off or malformed."""
    if text is None:
        return True
    s = str(text).strip()
    if not s:
        return True
    if len(s) < 20 and "error" not in s.lower():
        return True
    if s.count("```") % 2 == 1:
        return True
    if s.endswith(("...", "…")):
        return True
    outside = _FENCE_BLOCK.sub("", s)
    if _scan(outside) or _unmatched_close(outside):
        return True
    return False
