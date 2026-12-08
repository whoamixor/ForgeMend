import time

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import Chat, Message, Update, User

import bot as botmod


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def close(self): ...
    async def stream_content(self, *a, **k): yield b""

    async def make_request(self, bot, method: TelegramMethod, timeout=None):
        self.calls.append(method)
        name = type(method).__name__
        if name in ("SendMessage", "EditMessageText"):
            return Message(message_id=len(self.calls) + 100, date=0, chat=Chat(id=1, type="private"), text=method.text).as_(bot)
        return True


@pytest.fixture
def env():
    for r in (botmod.commands.router, botmod.admin.router, botmod.callbacks.router, botmod.documents.router):
        r._parent_router = None  # routers are module singletons; allow one dispatcher per test
    sess = FakeSession()
    b = Bot("123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", session=sess)
    return b, botmod.build_dispatcher(b), sess


_n = [0]


async def say(env, text, uid=5):
    b, dp, sess = env
    _n[0] += 1
    msg = Message(message_id=_n[0], date=int(time.time()), chat=Chat(id=uid, type="private"),
                  from_user=User(id=uid, is_bot=False, first_name="u"), text=text,
                  entities=[{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}] if text.startswith("/") else None)
    n = len(sess.calls)
    await dp.feed_update(b, Update(update_id=_n[0], message=msg))
    return [getattr(c, "text", "") or "" for c in sess.calls[n:]]


async def test_settings_flow(env):
    out = await say(env, "/package Bad Pkg")
    assert "Invalid package" in out[-1]
    out = await say(env, "/package com.acme.shop")
    assert "com.acme.shop" in out[-1]
    out = await say(env, "/version 2.0 9")
    assert "2.0" in out[-1]
    out = await say(env, "/theme #abc")
    assert "#AABBCC" in out[-1]
    out = await say(env, "/permissions camera")
    assert "camera" in out[-1]
    out = await say(env, "/settings")
    assert "com.acme.shop" in out[-1] and "camera" in out[-1]


async def test_name_prompt_then_value(env):
    out = await say(env, "/name")
    assert "Send the app name" in out[-1]
    out = await say(env, "Shop App")
    assert "Saved" in out[-1] and "Shop App" in out[-1]


async def test_status_admin_only(env, monkeypatch):
    out = await say(env, "/status")
    assert "admin only" in out[-1]
    monkeypatch.setattr("config.settings.admin_chat_id", 5)
    out = await say(env, "/status")
    assert "Status" in out[-1] and "BOT_TOKEN" in out[-1]


async def test_ai_without_keys_is_friendly(env, monkeypatch):
    from services import ai_service
    for p in ai_service.PROVIDERS:
        monkeypatch.delenv(p["key_env"], raising=False)
    out = await say(env, "/ai make a landing page")
    assert "AI unavailable" in out[-1] and "No AI provider" in out[-1]


async def test_build_without_github_is_friendly(env, monkeypatch):
    monkeypatch.setattr("config.settings.github_token", None)
    out = await say(env, "/build Shop")
    assert "Building" in out[-1]
    out = await say(env, "<html><body><div>hi</div></body></html>")
    assert "not configured" in out[-1]


async def test_ai_flow_rejects_cut_off_page_and_accepts_complete(env, monkeypatch):
    from handlers import flows
    from services.ai_service import AIResult

    async def cut(*a, **k):
        return AIResult("```html\n<!DOCTYPE html><html><body><script>let a", "Gemini", "gemini-3.8-flash")

    monkeypatch.setattr(flows, "ask", cut)
    out = await say(env, "/ai make a calculator")
    assert "cut off" in out[-1]

    async def good(*a, **k):
        return AIResult("```html\n<!DOCTYPE html><html><body>ok</body></html>\n```", "Gemini", "gemini-3.8-flash")

    monkeypatch.setattr(flows, "ask", good)
    out = await say(env, "/ai make a calculator")
    assert "&lt;/html&gt;" in out[-1] and "via Gemini" in out[-1]
