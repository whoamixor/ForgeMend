import json
import os
import time

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import DeleteMessage, TelegramMethod
from aiogram.types import CallbackQuery, Chat, Message, Update, User

from bot import app as botmod
from services import config_store as store

ADMIN, OTHER = 5, 9
SECRET = "gsk_abcdefghijklmnopMBZS"


class FakeSession(BaseSession):
    def __init__(self, fail_delete=False):
        super().__init__()
        self.calls, self.fail_delete = [], fail_delete

    async def close(self): ...
    async def stream_content(self, *a, **k): yield b""

    async def make_request(self, bot, method: TelegramMethod, timeout=None):
        self.calls.append(method)
        if isinstance(method, DeleteMessage):
            if self.fail_delete:
                raise RuntimeError("cannot delete")
            return True
        if hasattr(method, "text") and type(method).__name__ in ("SendMessage", "EditMessageText"):
            return Message(message_id=len(self.calls) + 100, date=0, chat=Chat(id=1, type="private"), text=method.text).as_(bot)
        return True


@pytest.fixture
def env(monkeypatch, tmp_path):
    for r in (botmod.commands.router, botmod.admin.router, botmod.callbacks.router, botmod.documents.router):
        r._parent_router = None
    monkeypatch.setenv("CONFIG_STORE_PATH", str(tmp_path / "cfg.json"))
    for k in store.MANAGED_KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ADMIN_CHAT_ID", str(ADMIN))
    store.reload_settings()
    monkeypatch.setattr(botmod.config_store, "load_into_environ", store.load_into_environ)
    sess = FakeSession()
    b = Bot("123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", session=sess)
    yield b, botmod.build_dispatcher(b), sess, tmp_path
    for k in store.MANAGED_KEYS:
        os.environ.pop(k, None)
    store.reload_settings()


_n = [0]


async def say(env, text, uid=ADMIN, chat_type="private"):
    b, dp, sess, _ = env
    _n[0] += 1
    msg = Message(message_id=_n[0], date=int(time.time()), chat=Chat(id=uid, type=chat_type),
                  from_user=User(id=uid, is_bot=False, first_name="u"), text=text,
                  entities=[{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}] if text.startswith("/") else None)
    n = len(sess.calls)
    await dp.feed_update(b, Update(update_id=_n[0], message=msg))
    new = sess.calls[n:]
    return [getattr(c, "text", "") or "" for c in new], any(isinstance(c, DeleteMessage) for c in new)


async def test_setkey_deletes_message_and_masks(env):
    out, deleted = await say(env, f"/setkey GROQ_API_KEY {SECRET}")
    assert deleted
    assert "gsk_...MBZS" in out[-1] and SECRET not in " ".join(out)
    assert os.environ["GROQ_API_KEY"] == SECRET
    saved = json.loads((env[3] / "cfg.json").read_text())
    assert saved["GROQ_API_KEY"] == SECRET
    assert oct((env[3] / "cfg.json").stat().st_mode & 0o777) == "0o600"
    assert "volume" in out[-1] or "ephemeral" in out[-1] or "survives" in out[-1]


async def test_setkey_cleans_bearer_and_newlines(env):
    out, _ = await say(env, "/setkey GITHUB_TOKEN Bearer ghp_1234567890abcdefXYZ9")
    assert os.environ["GITHUB_TOKEN"] == "ghp_1234567890abcdefXYZ9" and "ghp_...XYZ9" in out[-1]


@pytest.mark.parametrize("val", ["...", "Bearer ", "short", "tok\u00e9n12345678"])
async def test_setkey_rejects_bad_values(env, val):
    out, deleted = await say(env, f"/setkey GEMINI_API_KEY {val}")
    assert deleted and "not changed" in out[-1] and "GEMINI_API_KEY" not in os.environ


async def test_setkey_unknown_key(env):
    out, _ = await say(env, "/setkey BOT_TOKEN 123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    assert "Unknown key" in out[-1]


async def test_non_admin_blocked_and_message_deleted(env):
    out, deleted = await say(env, f"/setkey GROQ_API_KEY {SECRET}", uid=OTHER)
    assert deleted and "admin only" in out[-1] and "GROQ_API_KEY" not in os.environ
    out, _ = await say(env, "/keys", uid=OTHER)
    assert "admin only" in out[-1]
    out, _ = await say(env, "/delkey GROQ_API_KEY", uid=OTHER)
    assert "admin only" in out[-1]


async def test_group_chat_refused(env):
    out, deleted = await say(env, f"/setkey GROQ_API_KEY {SECRET}", chat_type="supergroup")
    assert deleted and "private chat" in out[-1] and "GROQ_API_KEY" not in os.environ


async def test_delete_failure_warns(env):
    env[2].fail_delete = True
    out, deleted = await say(env, f"/setkey GROQ_API_KEY {SECRET}")
    assert "could not delete" in out[-1] and SECRET not in out[-1]


async def test_github_repo_validation_and_apply(env):
    out, _ = await say(env, "/setkey GITHUB_REPO not-a-repo")
    assert "owner/repo" in out[-1]
    out, _ = await say(env, "/setkey GITHUB_REPO https://github.com/whoamixor/ForgeMend.git")
    assert "whoamixor/ForgeMend" in out[-1]
    from config import settings
    assert settings.github_repo == "whoamixor/ForgeMend"
    out, _ = await say(env, "/setkey ADMIN_CHAT_ID abc")
    assert "numeric" in out[-1]


async def test_keys_list_masks_and_delkey(env):
    await say(env, f"/setkey GROQ_API_KEY {SECRET}")
    out, _ = await say(env, "/keys")
    assert "gsk_...MBZS" in out[-1] and SECRET not in out[-1]
    out, _ = await say(env, "/delkey GROQ_API_KEY")
    assert "removed" in out[-1] and "GROQ_API_KEY" not in os.environ
    assert "GROQ_API_KEY" not in json.loads((env[3] / "cfg.json").read_text())


async def test_interactive_flow(env):
    b, dp, sess, _ = env
    _n[0] += 1
    cb = CallbackQuery(id="1", from_user=User(id=ADMIN, is_bot=False, first_name="a"), chat_instance="x",
                       data="key:set:GEMINI_API_KEY",
                       message=Message(message_id=1, date=0, chat=Chat(id=ADMIN, type="private"), text="x"))
    await dp.feed_update(b, Update(update_id=_n[0], callback_query=cb))
    out, deleted = await say(env, "AIzaSyABCDEFGHIJKLMNOP1234")
    assert deleted and "AIza...1234" in out[-1] and os.environ["GEMINI_API_KEY"] == "AIzaSyABCDEFGHIJKLMNOP1234"
    # mode cleared: next plain text is not treated as a key
    out, deleted = await say(env, "hello")
    assert not deleted


async def test_interactive_callback_non_admin(env):
    b, dp, sess, _ = env
    _n[0] += 1
    cb = CallbackQuery(id="1", from_user=User(id=OTHER, is_bot=False, first_name="a"), chat_instance="x",
                       data="key:set:GEMINI_API_KEY",
                       message=Message(message_id=1, date=0, chat=Chat(id=OTHER, type="private"), text="x"))
    await dp.feed_update(b, Update(update_id=_n[0], callback_query=cb))
    out, deleted = await say(env, "AIzaSyABCDEFGHIJKLMNOP1234", uid=OTHER)
    assert "GEMINI_API_KEY" not in os.environ and not deleted


def test_persisted_values_load_on_startup(env, monkeypatch):
    (env[3] / "cfg.json").write_text(json.dumps({"GROQ_API_KEY": SECRET, "GITHUB_REPO": "bad", "BOT_TOKEN": "x"}))
    applied = store.load_into_environ()
    assert applied == ["GROQ_API_KEY"] and "BOT_TOKEN" not in applied


def test_corrupt_store_is_ignored(env):
    (env[3] / "cfg.json").write_text("{not json")
    assert store.load_into_environ() == []


async def test_myid_public(env):
    out, _ = await say(env, "/myid", uid=OTHER)
    assert str(OTHER) in out[-1]
