import html
import re

TG_LIMIT = 4000


def format_code_block(code: str, max_length: int = 3500, lang: str = "") -> str:
    escaped = html.escape(code.strip())
    if len(escaped) > max_length:
        escaped = escaped[:max_length].rsplit("\n", 1)[0] + "\n…"
    cls = f' class="language-{lang}"' if re.fullmatch(r"[\w+#-]+", lang or "") else ""
    return f"<pre><code{cls}>{escaped}</code></pre>"


def detect_language(code: str) -> tuple[str, str]:
    """Return (language, file extension) for generated code."""
    low = code.lower()
    if "<html" in low or "<!doctype html" in low or "<body" in low:
        return "html", "html"
    if re.search(r"^\s*(import |from \w+ import |def |class |async def )", code, re.M):
        return "python", "py"
    if re.search(r"^\s*[.#]?[\w-]+\s*\{[^}]*:[^}]*;", code, re.M) and "function" not in low:
        return "css", "css"
    if re.search(r"\b(const|let|function|=>|document\.)", code):
        return "javascript", "js"
    return "text", "txt"


def is_html(code: str) -> bool:
    low = code.lower()
    return "<html" in low or "<!doctype html" in low or "<body" in low or "<div" in low


def markdown_to_telegram_html(text: str) -> str:
    """Convert the small Markdown subset LLMs produce into Telegram-safe HTML."""
    parts = re.split(r"```[\w+#.-]*[ \t]*\n(.*?)(?:```|\Z)", text, flags=re.S)
    out = []
    for i, part in enumerate(parts):
        if i % 2 == 1:
            out.append(f"<pre><code>{html.escape(part.rstrip())}</code></pre>")
            continue
        seg = html.escape(part)
        seg = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", seg)
        seg = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", seg)
        seg = re.sub(r"^\s*[-*] ", "• ", seg, flags=re.M)
        out.append(seg)
    return "".join(out).strip()


def split_message(text: str, limit: int = TG_LIMIT) -> list[str]:
    """Split on blank lines/newlines without breaking inside <pre> blocks where possible."""
    if len(text) <= limit:
        return [text]
    chunks, cur = [], ""
    for block in re.split(r"(?<=</pre>)|\n\n", text):
        if len(cur) + len(block) + 2 > limit and cur:
            chunks.append(cur)
            cur = ""
        while len(block) > limit:  # a single oversized block: hard split
            chunks.append(block[:limit])
            block = block[limit:]
        cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        chunks.append(cur)
    return chunks
