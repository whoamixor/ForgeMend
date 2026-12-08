"""Feed real updates through the dispatcher with a fake Telegram session."""
import asyncio
import datetime

import httpx
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import EditMessageText, SendMessage, TelegramMethod
from aiogram.types import Chat, Message, Update, User

from handlers import callbacks, commands, documents
from services import ai_service
from services.self_healer import SelfHealer


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    async def close(self): ...
    async def stream_content(self, *a, **k): yield b""

    async def make_request(self, bot, method: TelegramMethod, timeout=None):
        self.sent.append(method)
        if isinstance(method, (SendMessage, EditMessageText)):
            return Message(message_id=len(self.sent), date=datetime.datetime.now(), chat=Chat(id=1, type="private"),
                           text=method.text).as_(bot)
        return True


def make(text, uid=7):
    return Update(update_id=1, message=Message(
        message_id=1, date=datetime.datetime.now(), chat=Chat(id=1, type="private"),
        from_user=User(id=uid, is_bot=False, first_name="u"), text=text,
        entities=[{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}] if text.startswith("/") else None))


def setup():
    sess = FakeSession()
    bot = Bot("1:test", session=sess)
    for r in (commands.router, callbacks.router, documents.router):
        r._parent_router = None
    dp = Dispatcher()
    dp.include_router(commands.router)
    dp.include_router(callbacks.router)
    dp.include_router(documents.router)
    dp["healer"] = SelfHealer(bot, None)
    dp["user_sessions"] = {}
    return bot, dp, sess


def texts(sess):
    return [m.text for m in sess.sent if isinstance(m, SendMessage)]


def test_commands_and_validation():
    async def go():
        bot, dp, sess = setup()
        for t in ["/start", "/build Smart Calc", "/package bad", "/package com.me.calc", "/version 2.0.1 77",
                  "/theme red", "/settings", "/status"]:
            await dp.feed_update(bot, make(t))
        out = "\n".join(texts(sess))
        assert "Welcome to ForgeMend" in out and "Ready to build" in out
        assert "com.me.calc" in out and "2.0.1" in out and "code 77" in out
        assert "Package name must look like" in out and "6-digit hex" in out
        assert "admin" in out
    asyncio.run(go())


def test_ai_missing_keys_gives_clean_message(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "...")
    async def go():
        bot, dp, sess = setup()
        await dp.feed_update(bot, make("/ai build me a todo app"))
        assert any("configured yet" in (getattr(m, "text", "") or "") for m in sess.sent)
    asyncio.run(go())


def test_ai_success_text_flow(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(ai_service, "_TRANSPORT", httpx.MockTransport(lambda r: httpx.Response(
        200, json={"choices": [{"message": {"content": "```html\n<!doctype html><html><body>hi</body></html>\n```"}}]})))
    async def go():
        bot, dp, sess = setup()
        await dp.feed_update(bot, make("make a simple landing page please"))
        edits = [m for m in sess.sent if m.__class__.__name__ == "EditMessageText"]
        assert edits and "HTML" in edits[-1].text and "<pre>" in edits[-1].text
        assert edits[-1].reply_markup is not None
    asyncio.run(go())


def test_build_without_github_config():
    async def go():
        bot, dp, sess = setup()
        await dp.feed_update(bot, make("/build App"))
        await dp.feed_update(bot, make("<html><meta name='viewport'><body>x</body></html>"))
        out = "\n".join(getattr(m, "text", "") or "" for m in sess.sent)
        assert "Can't build yet" in out
    asyncio.run(go())
