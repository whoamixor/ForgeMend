from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram import Bot
from aiogram.types import Message
import asyncio

async def send_with_animation(bot: Bot, message: Message, text: str, delay: float = 0.3, **kwargs):
    """Send a message with a typing indicator for a smooth, professional feel."""
    await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    await asyncio.sleep(delay)
    await message.answer(text, **kwargs)

def main_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="📱 Build APK", callback_data="build_apk")
    kb.button(text="🤖 AI Code Generation", callback_data="ai_code")
    kb.button(text="🩺 Self-Heal Diagnostics", callback_data="self_heal")
    kb.button(text="ℹ️ Help", callback_data="help")
    kb.adjust(2, 2)
    return kb.as_markup()

def back_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    return kb.as_markup()

def build_actions_menu(show_build: bool = False):
    kb = InlineKeyboardBuilder()
    if show_build:
        kb.button(text="🚀 Build APK from Code", callback_data="build_last_code")
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    kb.adjust(1)
    return kb.as_markup()
