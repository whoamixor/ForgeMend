import pytest

from bot import ui


@pytest.mark.parametrize("text", [
    "```python\nprint('hi there, this is long')",
    "<b>Hello this is a long bold text",
    "This is a long enough sentence...",
    "This is a long enough sentence…",
    "short",
    "",
    None,
])
def test_truncated_detected(text):
    assert ui.is_truncated(text)


@pytest.mark.parametrize("text", [
    "<b>Everything is complete here</b>",
    "A normal prose answer that is finished.",
    "```py\nprint('complete code block')\n```",
    "error",
])
def test_complete_accepted(text):
    assert not ui.is_truncated(text)


def test_chunk_html_balanced_and_limited():
    text = "<b>" + "word " * 2000 + "</b>"
    chunks = ui.chunk_html(text, limit=3900)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= 3900
        assert c.count("<b>") == c.count("</b>")


def test_chunk_html_pre_and_plain():
    text = "<pre><code>" + "line of code\n" * 800 + "</code></pre>"
    for c in ui.chunk_html(text):
        assert len(c) <= 3900 and c.count("<pre>") == c.count("</pre>")
    assert ui.chunk_html("hello") == ["hello"]
    assert ui.chunk_html("") == []


def test_balance_html():
    assert ui.balance_html("<b>x <i>y") == "<b>x <i>y</i></b>"


def test_escape_html():
    assert ui.escape_html("<script>") == "&lt;script&gt;"
    assert ui.escape_html('"q"') == '"q"'


def test_step_line_and_screen():
    assert ui.step_line(1, 3, "Validating request…") == "⏳ Step 1/3 · Validating request…"
    assert ui.step_line(2, 3, "Generating APK code…").startswith("⚙️ Step 2/3")
    assert ui.step_line(3, 3, "x").startswith("✨ Step 3/3")
    assert ui.screen("⚡", "T", "body") == "⚡ <b>T</b>\n━━━━━━━━━━━━━\nbody"
