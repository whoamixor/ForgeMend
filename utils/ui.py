import asyncio
import html

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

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
    kb = InlineKeyboardBuilder()
    kb.button(text="📱 Build APK", callback_data="build_apk")
    kb.button(text="🤖 AI Code", callback_data="ai_code")
    kb.button(text="⚙️ App Settings", callback_data="settings")
    kb.button(text="ℹ️ Help", callback_data="help")
    if is_admin:
        kb.button(text="🩺 Diagnostics", callback_data="self_heal")
        kb.button(text="🔑 Keys", callback_data="keys")
        kb.adjust(2, 2, 2)
    else:
        kb.adjust(2, 2)
    return kb.as_markup()


def back_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    return kb.as_markup()


def build_actions_menu(show_build: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Refine", callback_data="refine")
    kb.button(text="🔄 Regenerate", callback_data="regen")
    kb.button(text="📄 Get file", callback_data="get_file")
    if show_build:
        kb.button(text="🚀 Build APK", callback_data="build_last_code")
    kb.button(text="⬅️ Menu", callback_data="main_menu")
    kb.adjust(3, 2) if show_build else kb.adjust(3, 1)
    return kb.as_markup()


def settings_text(s: Session) -> str:
    perms = ", ".join(sorted(s.permissions)) or "none"
    return (
        "⚙️ <b>App settings</b>\n\n"
        f"• Name: <code>{html.escape(s.app_name)}</code>  (/name)\n"
        f"• Package: <code>{html.escape(s.effective_package)}</code>{'' if s.package else ' (auto)'}  (/package)\n"
        f"• Version: <code>{html.escape(s.version_name)}</code> code <code>{s.version_code}</code>  (/version)\n"
        f"• Theme: <code>{s.theme_color}</code>  (/theme)\n"
        f"• Orientation: <code>{s.orientation}</code>  (/orientation)\n"
        f"• Permissions: <code>{html.escape(perms)}</code>  (/permissions)\n\n"
        "Tip: put <code>icon.png</code> (1024×1024) and <code>splash.png</code> (2732×2732) in the ZIP root."
    )


def settings_menu(s: Session) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✏️ Name", callback_data="set:name")
    kb.button(text="📦 Package", callback_data="set:package")
    kb.button(text="🔢 Version", callback_data="set:version")
    kb.button(text="🎨 Theme", callback_data="set:theme")
    for o in ORIENTATIONS:
        kb.button(text=("● " if s.orientation == o else "○ ") + o, callback_data=f"orient:{o}")
    for p in PERMISSIONS:
        kb.button(text=("✅ " if p in s.permissions else "▫️ ") + p, callback_data=f"perm:{p}")
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    kb.adjust(2, 2, 3, 2, 2, 1, 1)
    return kb.as_markup()
