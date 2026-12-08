import httpx
import pytest

from bot import providers as ai
from bot.constants import GEMINI_MODELS


def install(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(ai.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(ai, "RETRY_DELAY", 0)
    for p in ai.provider_specs():
        monkeypatch.delenv(p["key_env"], raising=False)


def ok(text="hello, this is a complete answer."):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.mark.parametrize("status,action", [(401, "skip_provider"), (403, "skip_provider"), (404, "next_model"),
                                           (429, "next_provider"), (500, "retry"), (503, "retry"), (400, "next_provider")])
def test_classify(status, action):
    assert ai.classify_status(status) == action


async def test_no_provider(monkeypatch):
    install(monkeypatch, lambda r: ok())
    with pytest.raises(ai.ProviderError, match="No AI provider"):
        await ai.ask("hi")


async def test_401_skips_to_next_provider(monkeypatch):
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(401) if "generativelanguage" in str(req.url) else ok("from groq, complete answer")

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GROQ_API_KEY", "k2")
    res = await ai.ask("hi")
    assert res.provider == "Groq" and res.text == "from groq, complete answer"
    assert sum("generativelanguage" in c for c in calls) == 1  # no retry, no second model


async def test_404_tries_next_model(monkeypatch):
    models = []

    def handler(req):
        import json
        m = json.loads(req.content)["model"]
        models.append(m)
        return httpx.Response(404) if m == GEMINI_MODELS[0] else ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    res = await ai.ask("hi")
    assert models == GEMINI_MODELS and res.model == GEMINI_MODELS[1]


async def test_429_moves_on(monkeypatch):
    n = {"gemini": 0}

    def handler(req):
        if "generativelanguage" in str(req.url):
            n["gemini"] += 1
            return httpx.Response(429)
        return ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GROQ_API_KEY", "k2")
    assert (await ai.ask("hi")).provider == "Groq" and n["gemini"] == 1


async def test_5xx_retries_once_then_succeeds(monkeypatch):
    n = {"c": 0}

    def handler(req):
        n["c"] += 1
        return httpx.Response(502) if n["c"] == 1 else ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    assert (await ai.ask("hi")).text == "hello, this is a complete answer." and n["c"] == 2


async def test_timeout_retry_once_then_next(monkeypatch):
    n = {"gemini": 0}

    def handler(req):
        if "generativelanguage" in str(req.url):
            n["gemini"] += 1
            raise httpx.ReadTimeout("slow")
        return ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    monkeypatch.setenv("GROQ_API_KEY", "k2")
    assert (await ai.ask("hi")).provider == "Groq" and n["gemini"] == 2


async def test_network_error_moves_on_and_all_fail(monkeypatch):
    def handler(req):
        raise httpx.ConnectError("down")

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    with pytest.raises(ai.ProviderError) as e:
        await ai.ask("hi")
    assert "k1" not in str(e.value) and "All providers failed" in str(e.value)


async def test_empty_or_malformed_body(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(200, json={"choices": []}))
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    with pytest.raises(ai.ProviderError):
        await ai.ask("hi")


def test_extract_code():
    assert ai.extract_code("intro\n```html\n<p>x</p>\n```\nbye") == "<p>x</p>"
    assert ai.extract_code("```html\n<p>cut") == "<p>cut"
    assert ai.extract_code("plain") == "plain"
