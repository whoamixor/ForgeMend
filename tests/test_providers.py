import pytest

from bot import constants, providers
from bot.providers import ProviderError, ask

DEPRECATED = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "gemini-2.5-flash",
              "gemini-2.0-flash", "gemini-2.5-pro"]
GOOD = "Here is the complete and finished answer."


def caller(outputs, log, name):
    async def call(messages, max_tokens, errors):
        log.append((name, messages[-1]["content"]))
        out = outputs.pop(0) if outputs else None
        return (out, f"{name}-model") if out else None
    return call


def test_no_deprecated_ids():
    for model in constants.ALL_MODEL_IDS:
        assert model not in DEPRECATED
    blob = repr(constants.PROVIDER_SPECS)
    assert not any(d in blob for d in DEPRECATED)


def test_chain_order():
    assert constants.CHAIN == ["gemini", "groq"]
    assert list(providers.CALLERS) == ["gemini", "groq"]


async def test_primary_failure_uses_fallback_with_one_notice():
    log, notes = [], []

    async def notice(t):
        notes.append(t)

    callers = {"gemini": caller([], log, "gemini"), "groq": caller([GOOD], log, "groq")}
    res = await ask("hi", callers=callers, on_notice=notice)
    assert res.text == GOOD and res.provider == "Groq"
    assert notes == ["Primary provider unavailable. Switching to fallback…"]


async def test_truncated_retried_once_then_rejected():
    log = []
    callers = {"gemini": caller(["<b>cut off output that is long", "<b>still cut off output here"], log, "gemini"),
               "groq": caller([GOOD], log, "groq")}
    with pytest.raises(ProviderError):
        await ask("hi", callers=callers)
    assert [n for n, _ in log] == ["gemini", "gemini"]
    assert log[1][1] == "Return the COMPLETE output. Do not truncate."


async def test_truncated_then_complete_succeeds():
    log = []
    callers = {"gemini": caller(["```py\nprint(1)", GOOD], log, "gemini"), "groq": caller([], log, "groq")}
    assert (await ask("hi", callers=callers)).text == GOOD


async def test_all_fail_user_message():
    log = []
    callers = {"gemini": caller([], log, "gemini"), "groq": caller([], log, "groq")}
    with pytest.raises(ProviderError, match="All providers failed. Please try again later."):
        await ask("hi", callers=callers)


def test_system_prompt_selection():
    assert "Python" in providers.system_for("write a python script to rename files")
    assert "Android" in providers.system_for("kotlin ViewModel for login")
    assert providers.system_for("a landing page") == providers.CODE_SYSTEM_PROMPT


def test_groq_models_active():
    assert "openai/gpt-oss-120b" in constants.GROQ_MODELS
    assert not any("llama" in m for m in constants.GROQ_MODELS)
