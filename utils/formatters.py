import html


def format_code_block(code: str, max_length: int = 3900) -> str:
    escaped = html.escape(code.strip())
    if len(escaped) > max_length:
        escaped = escaped[:max_length] + "\n..."
    return f"<pre><code>{escaped}</code></pre>"
