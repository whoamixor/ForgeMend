import asyncio

_real_sleep = asyncio.sleep


async def _nosleep(*_a):
    await _real_sleep(0)


import httpx
import pytest

from services import ai_service
from utils.env import clean_secret, normalize_repo


@pytest.mark.parametrize("v", [None, "", "   ", "...", "…", '""', "'  '", "your_api_key", "xxx", "AIza...", "ghp_...", "has space", "kéy"])
def test_placeholders_rejected(v):
    assert clean_secret(v) is None


def test_real_keys_kept():
    assert clean_secret("  AIzaSyABC123_-  ") == "AIzaSyABC123_-"
    assert clean_secret('"gsk_abc123"') == "gsk_abc123"
    assert clean_secret("Bearer gsk_abc") == "gsk_abc"


def test_repo_normalization():
    assert normalize_repo("owner/repo") == ("owner/repo", None)
    assert normalize_repo("https://github.com/owner/repo.git")[0] == "owner/repo"
    assert normalize_repo("git@github.com:owner/repo.git")[0] == "owner/repo"
    for bad in (None, "", "repo", "a/b/c", "owner/", "my repo/x"):
        assert normalize_repo(bad)[0] is None


def run(coro):
    return asyncio.run(coro)


def _patch(monkeypatch, handler):
    monkeypatch.setattr(ai_service, "_TRANSPORT", httpx.MockTransport(handler))


def ok(text):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def test_placeholder_keys_are_skipped(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "...")
    monkeypatch.setenv("GROQ_API_KEY", "   ")
    assert ai_service.configured_providers() == []
    with pytest.raises(ai_service.AIUnavailableError) as e:
        run(ai_service.generate("make a page"))
    assert "isn't configured" in e.value.user_message


def test_fallback_chain(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "gem-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    calls = []

    def handler(req: httpx.Request):
        calls.append((req.url.host, req.headers["authorization"]))
        if "generativelanguage" in req.url.host:
            return httpx.Response(403, json={"error": {"message": "API key not valid"}})
        return ok("```html\n<html><body>hi</body></html>\n```")

    _patch(monkeypatch, handler)
    res = run(ai_service.generate("create a landing page"))
    assert res.provider == "Groq" and res.text == "<html><body>hi</body></html>"
    assert len([c for c in calls if "generativelanguage" in c[0]]) == 1  # 403 skips provider, no model retries


def test_404_tries_next_model_and_429_next_provider(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GROQ_API_KEY", "k2")
    seen = []

    def handler(req):
        import json
        model = json.loads(req.content)["model"]
        seen.append(model)
        if model == "gemini-2.5-flash":
            return httpx.Response(404, json=[{"error": {"message": "model not found"}}])
        if model == "gemini-2.0-flash":
            return httpx.Response(429, json={"error": {"message": "quota"}})
        return ok("print('x')")

    _patch(monkeypatch, handler)
    res = run(ai_service.generate("write a python script"))
    assert seen == ["gemini-2.5-flash", "gemini-2.0-flash", "llama-3.3-70b-versatile"]
    assert res.provider == "Groq"


def test_all_failed_messages(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    _patch(monkeypatch, lambda r: httpx.Response(401, json={"error": {"message": "bad"}}))
    with pytest.raises(ai_service.AIUnavailableError) as e:
        run(ai_service.generate("create x"))
    assert "keys were rejected" in e.value.user_message and e.value.attempts

    _patch(monkeypatch, lambda r: httpx.Response(429, json={}))
    with pytest.raises(ai_service.AIUnavailableError) as e:
        run(ai_service.generate("create x"))
    assert "rate-limited" in e.value.user_message


def test_network_error_and_timeout(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(ai_service.asyncio, "sleep", _nosleep)

    def boom(req):
        raise httpx.ConnectError("dns")

    _patch(monkeypatch, boom)
    with pytest.raises(ai_service.AIUnavailableError):
        run(ai_service.generate("create x"))

    def slow(req):
        raise httpx.ReadTimeout("slow")

    _patch(monkeypatch, slow)
    with pytest.raises(ai_service.AIUnavailableError) as e:
        run(ai_service.generate("create x"))
    assert "Try again shortly" in e.value.user_message


def test_malformed_prompts(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    with pytest.raises(ai_service.AIUnavailableError):
        run(ai_service.generate("   "))
    with pytest.raises(ai_service.AIUnavailableError) as e:
        run(ai_service.generate("x" * 9000))
    assert "too long" in e.value.user_message


def test_extract_code_and_intent():
    assert ai_service.extract_code("Sure!\n```js\nlet a=1\n```\nbye") == "let a=1"
    assert ai_service.extract_code("```html\n<p>cut") == "<p>cut"
    assert ai_service.extract_code("plain") == "plain"
    assert ai_service.detect_intent("Traceback (most recent call last): ValueError") == "explain"
    assert ai_service.detect_intent("create a todo app") == "code"


def test_kiro_only_with_base_url(monkeypatch):
    monkeypatch.setenv("KIRO_API_KEY", "k")
    assert not [p for p in ai_service.configured_providers() if p["name"] == "Kiro"]
    monkeypatch.setenv("KIRO_BASE_URL", "https://example.test/v1")
    assert [p for p in ai_service.configured_providers() if p["name"] == "Kiro"]
