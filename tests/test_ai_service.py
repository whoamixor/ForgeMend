import httpx
import pytest

from services import ai_service as ai


def install(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(ai.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(ai, "RETRY_DELAY", 0)
    for p in ai.PROVIDERS:
        monkeypatch.delenv(p["key_env"], raising=False)
        monkeypatch.delenv(p["models_env"], raising=False)


def ok(text="hello"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.mark.parametrize("status,action", [(401, "skip_provider"), (403, "skip_provider"), (404, "next_model"),
                                           (429, "next_provider"), (500, "retry"), (503, "retry"), (400, "next_provider")])
def test_classify(status, action):
    assert ai.classify_status(status) == action


async def test_no_provider(monkeypatch):
    install(monkeypatch, lambda r: ok())
    with pytest.raises(ai.AIError, match="No AI provider"):
        await ai.ask("hi")


async def test_401_skips_to_next_provider(monkeypatch):
    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(401) if "googleapis" in str(req.url) else ok("from groq")

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    res = await ai.ask("hi")
    assert res.provider == "Groq" and res.text == "from groq"
    assert sum("googleapis" in c for c in calls) == 1  # no retry, no second model


async def test_404_tries_next_model(monkeypatch):
    models = []

    def handler(req):
        import json
        m = json.loads(req.content)["model"]
        models.append(m)
        return httpx.Response(404) if m == "openai/gpt-oss-120b" else ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    res = await ai.ask("hi")
    assert models == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"] and res.model == "openai/gpt-oss-20b"


async def test_429_moves_on(monkeypatch):
    n = {"gemini": 0}

    def handler(req):
        if "googleapis" in str(req.url):
            n["gemini"] += 1
            return httpx.Response(429)
        return ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    assert (await ai.ask("hi")).provider == "Groq" and n["gemini"] == 1


async def test_5xx_retries_once_then_succeeds(monkeypatch):
    n = {"c": 0}

    def handler(req):
        n["c"] += 1
        return httpx.Response(502) if n["c"] == 1 else ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    assert (await ai.ask("hi")).text == "hello" and n["c"] == 2


async def test_timeout_retry_once_then_next(monkeypatch):
    n = {"gemini": 0}

    def handler(req):
        if "googleapis" in str(req.url):
            n["gemini"] += 1
            raise httpx.ReadTimeout("slow")
        return ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    assert (await ai.ask("hi")).provider == "Groq" and n["gemini"] == 2


async def test_network_error_moves_on_and_all_fail(monkeypatch):
    def handler(req):
        raise httpx.ConnectError("down")

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    with pytest.raises(ai.AIError) as e:
        await ai.ask("hi")
    assert "k1" not in str(e.value) and "Groq" in str(e.value)


async def test_empty_or_malformed_body(monkeypatch):
    install(monkeypatch, lambda r: httpx.Response(200, json={"choices": []}))
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    with pytest.raises(ai.AIError):
        await ai.ask("hi")


def test_extract_code():
    assert ai.extract_code("intro\n```html\n<p>x</p>\n```\nbye") == "<p>x</p>"
    assert ai.extract_code("```html\n<p>cut") == "<p>cut"
    assert ai.extract_code("plain") == "plain"


# ---- default models / fallback order -------------------------------------------------------
STALE = {"llama-3.3-70b-versatile", "llama-3.1-8b-instant", "gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-pro"}


def test_default_chain_is_gemini_then_groq():
    assert [p["name"] for p in ai.PROVIDERS] == ["Gemini", "Groq"]
    gemini, groq = ai.PROVIDERS
    assert gemini["models"][:2] == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
    assert groq["models"] == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
    assert {p["key_env"] for p in ai.PROVIDERS} == {"GEMINI_API_KEY", "GROQ_API_KEY"}


def test_no_stale_model_ids_anywhere():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    for path in list(root.glob("*.py")) + list(root.glob("*.md")) + list(root.glob("*.example")) \
            + [p for d in ("services", "handlers", "utils", "ci") for p in (root / d).glob("*") if p.is_file()]:
        text = path.read_text(errors="ignore")
        for bad in STALE:
            assert bad not in text, f"{bad} found in {path.name}"


async def test_order_gemini_first_then_groq(monkeypatch):
    seen = []

    def handler(req):
        import json
        seen.append((("gemini" if "googleapis" in str(req.url) else "groq"), json.loads(req.content)["model"]))
        return ok("x")

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    res = await ai.ask("hi")
    assert seen == [("gemini", "gemini-3.8-flash")] and res.provider == "Gemini"


async def test_gemini_model_404_then_lite_then_groq(monkeypatch):
    seen = []

    def handler(req):
        import json
        body = json.loads(req.content)
        seen.append(body["model"])
        if body["model"].startswith("gemini"):
            return httpx.Response(404)
        assert body["reasoning_effort"] == "low"
        return ok("from groq")

    install(monkeypatch, handler)
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("GEMINI_API_KEY", "k2")
    res = await ai.ask("hi")
    assert seen == ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-4-hydrogen", "openai/gpt-oss-120b"]
    assert res.provider == "Groq"


async def test_legacy_provider_keys_are_ignored(monkeypatch):
    install(monkeypatch, lambda r: ok())
    for k in ("IFLOW_API_KEY", "QWEN_API_KEY", "KIRO_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.setenv(k, "validkey12345")
    assert ai.configured_providers() == []


async def test_models_env_override(monkeypatch):
    seen = []

    def handler(req):
        import json
        seen.append(json.loads(req.content)["model"])
        return ok()

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_MODELS", " gemini-4-neon , bad model!")
    assert ai.models_for(ai.PROVIDERS[0]) == ["gemini-4-neon"]
    await ai.ask("hi")
    assert seen == ["gemini-4-neon"]


async def test_truncated_output_is_never_returned(monkeypatch):
    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": "<html><body>cut"}, "finish_reason": "length"}]})

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    with pytest.raises(ai.AIError, match="cut off"):
        await ai.ask("hi")


async def test_truncated_gemini_falls_through_to_groq(monkeypatch):
    def handler(req):
        if "googleapis" in str(req.url):
            return httpx.Response(200, json={"choices": [{"message": {"content": "<html>cut"}, "finish_reason": "length"}]})
        return ok("<html></html>")

    install(monkeypatch, handler)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    assert (await ai.ask("hi")).provider == "Groq"


def test_is_complete_html():
    assert ai.is_complete_html("<!DOCTYPE html><html><body></body></html>")
    assert not ai.is_complete_html("<!DOCTYPE html><html><body><script>let a=1;")
    assert not ai.is_complete_html("<html><style>a{}</style><script>x</script>")
    assert ai.is_complete_html("print('hi')")
