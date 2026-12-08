import asyncio
import html

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot import menus, strings
from bot.ui import I_BACK, I_GEAR, I_OK, I_PKG, screen
from utils.session import Session
from utils.validators import ORIENTATIONS, PERMISSIONS


async def send_with_animation(bot: Bot, message: Message, text: str, delay: float = 0.3, **kwargs):
    """Typing indicator, then the message."""
    try:
        await bot.send_chat_action(chat_id=message.chat.id, action="typing")
        await asyncio.sleep(delay)
    except Exception:
        pass
    return await message.answer(text, **kwargs)


def main_menu(is_admin: bool = False) -> InlineKeyboardMarkup:
    return menus.main_menu()


def back_menu() -> InlineKeyboardMarkup:
    return menus.with_back()


def build_actions_menu(show_build: bool = False) -> InlineKeyboardMarkup:
    return menus.result_menu(show_build)


def settings_text(s: Session) -> str:
    perms = ", ".join(sorted(s.permissions)) or "none"
    body = (
        f"Name: <code>{html.escape(s.app_name, quote=False)}</code>\n"
        f"Package: <code>{html.escape(s.effective_package, quote=False)}</code>\n"
        f"Version: <code>{html.escape(s.version_name, quote=False)}</code> ({s.version_code})\n"
        f"Theme: <code>{s.theme_color}</code> · {s.orientation}\n"
        f"Permissions: <code>{html.escape(perms, quote=False)}</code>"
    )
    return screen(I_GEAR, strings.T_SETTINGS, body)


def settings_menu(s: Session) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Name", callback_data="set:name")
    kb.button(text=f"{I_PKG} Package", callback_data="set:package")
    kb.button(text="Version", callback_data="set:version")
    kb.button(text="Theme", callback_data="set:theme")
    for o in ORIENTATIONS:
        kb.button(text=("• " if s.orientation == o else "") + o, callback_data=f"orient:{o}")
    for p in PERMISSIONS:
        kb.button(text=(f"{I_OK} " if p in s.permissions else "") + p, callback_data=f"perm:{p}")
    kb.button(text=f"{I_BACK} {strings.B_BACK}", callback_data="menu:main")
    kb.adjust(2, 2, 3, 2, 2, 1, 1)
    return kb.as_markup()
