"""Admin-only key/config management from the Telegram inbox.

Every message that may contain a secret is deleted first; replies only ever show a masked value.
"""
import contextlib
import html
import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import menus, strings, ui
from config import is_admin, settings
from services import config_store as store
from services.config_store import ConfigError
from utils.session import SessionStore

logger = logging.getLogger(__name__)
router = Router()
KEY_MODE = "awaiting_key:"


async def scrub(message: Message) -> bool:
    """Delete the user's message so a raw secret does not stay in chat history."""
    with contextlib.suppress(Exception):
        await message.delete()
        return True
    return False


def _deleted_line(deleted: bool) -> str:
    return ("\nYour message with the value was deleted." if deleted else
            f"\n{ui.I_WARN} I could not delete your message. Delete it yourself now.")


def keys_text() -> str:
    lines = []
    for key, source, shown in store.describe():
        mark = ui.I_WARN if source == "unset" else ui.I_OK
        lines.append(f"{mark} <code>{key}</code>: <code>{html.escape(shown, quote=False)}</code>")
    lines.append("Tap a key to set it.")
    return ui.screen(ui.I_KEY, strings.T_KEYS, "\n".join(lines))


def keys_menu():
    return menus.keys_menu(list(store.MANAGED_KEYS))


async def _require_admin(message: Message, delete: bool = True) -> bool:
    if is_admin(message.from_user.id) and message.chat.type == "private":
        return True
    if delete:
        await scrub(message)
    if is_admin(message.from_user.id):
        await message.answer(f"{ui.I_WARN} Key commands only work in a private chat with me.")
    else:
        await message.answer(f"{ui.I_ERR} This command is for the bot admin only.")
    return False


@router.message(Command("myid"))
async def cmd_myid(message: Message) -> None:
    extra = "" if settings.admin_chat_id else "\nSet it as ADMIN_CHAT_ID in Railway variables to enable admin commands."
    await message.answer(f"Your Telegram id: <code>{message.from_user.id}</code>{extra}")


@router.message(Command("keys", "config"))
async def cmd_keys(message: Message) -> None:
    if not await _require_admin(message, delete=False):
        return
    await message.answer(keys_text(), reply_markup=keys_menu())


async def _apply(message: Message, key: str, value: str, deleted: bool) -> None:
    try:
        result = store.set_key(key, value)
    except ConfigError as exc:
        await message.answer(f"{ui.I_ERR} <code>{html.escape(key)}</code> not changed: {html.escape(str(exc))}"
                             + _deleted_line(deleted))
        return
    extra = ""
    if result.key == "ADMIN_CHAT_ID":
        extra = f"\n{ui.I_WARN} Admin rights moved to that id. If it was wrong, you are locked out until Railway is changed."
    if result.key in ("GITHUB_TOKEN", "GITHUB_REPO", "GITHUB_WORKFLOW_FILE", "GITHUB_REF"):
        extra += "\nOpen Status to test the GitHub connection."
    elif result.key.endswith("_API_KEY"):
        extra += "\nOpen Status to test the provider live."
    await message.answer(
        f"{ui.I_OK} <code>{result.key}</code> updated: <code>{html.escape(result.shown)}</code>{_deleted_line(deleted)}\n"
        f"{html.escape(result.note)}{extra}")


@router.message(Command("setkey", "setconfig"))
async def cmd_setkey(message: Message, command: CommandObject, sessions: SessionStore) -> None:
    if not command.args:
        if await _require_admin(message, delete=False):
            await message.answer("Usage: <code>/setkey NAME value</code>\nNames: "
                                 + ", ".join(f"<code>{k}</code>" for k in store.MANAGED_KEYS) + "\nOr use /keys.")
        return
    deleted = await scrub(message)  # first: the raw value must not stay in the chat
    if not (is_admin(message.from_user.id) and message.chat.type == "private"):
        await message.answer(f"{ui.I_ERR} This command is for the bot admin only." if not is_admin(message.from_user.id)
                             else f"{ui.I_WARN} Key commands only work in a private chat with me.")
        return
    try:
        key, value = store.parse_set_args(command.args)
    except ConfigError as exc:
        await message.answer(f"{ui.I_ERR} {html.escape(str(exc))}")
        return
    sessions.get(message.from_user.id).mode = None
    await _apply(message, key, value, deleted)


@router.message(Command("delkey"))
async def cmd_delkey(message: Message, command: CommandObject) -> None:
    if not await _require_admin(message, delete=False):
        return
    if not command.args:
        await message.answer("Usage: <code>/delkey NAME</code>")
        return
    try:
        key = command.args.split()[0].upper()
        had = store.delete_key(key)
    except ConfigError as exc:
        await message.answer(f"{ui.I_ERR} {html.escape(str(exc))}")
        return
    await message.answer(f"{ui.I_OK} <code>{html.escape(key)}</code> removed." if had else f"<code>{html.escape(key)}</code> was not set.")


@router.callback_query(F.data.in_({"keys", "menu:keys"}))
async def cb_keys(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        text = ui.screen(ui.I_KEY, strings.T_KEYS, strings.D_KEYS_DENIED)
        markup = menus.with_back()
    else:
        text, markup = keys_text(), keys_menu()
    from handlers.callbacks import edit_screen
    await edit_screen(callback, text, markup)
    await callback.answer()


@router.callback_query(F.data.startswith("key:set:"))
async def cb_key_set(callback: CallbackQuery, sessions: SessionStore) -> None:
    key = callback.data.split(":", 2)[2]
    if not is_admin(callback.from_user.id) or key not in store.MANAGED_KEYS:
        await callback.answer("Admin only.", show_alert=True)
        return
    sessions.get(callback.from_user.id).mode = KEY_MODE + key
    from handlers.callbacks import edit_screen
    await edit_screen(callback, ui.screen(ui.I_KEY, key, "Send the new value as your next message.\nI delete it right away."),
                      menus.with_back())
    await callback.answer()


async def _awaiting_key(message: Message, sessions: SessionStore) -> bool:
    text = message.text or ""
    return not text.startswith("/") and (sessions.get(message.from_user.id).mode or "").startswith(KEY_MODE)


@router.message(F.text, _awaiting_key)
async def on_key_value(message: Message, sessions: SessionStore) -> None:
    session = sessions.get(message.from_user.id)
    key = session.mode[len(KEY_MODE):]
    deleted = await scrub(message)
    session.mode = None
    if not (is_admin(message.from_user.id) and message.chat.type == "private"):
        await message.answer(f"{ui.I_ERR} This command is for the bot admin only.")
        return
    await _apply(message, key, message.text, deleted)
