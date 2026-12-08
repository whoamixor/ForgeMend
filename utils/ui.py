import asyncio
import contextlib
import html
import logging
import time
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.build_options import PERMISSION_LABELS, BuildOptions

logger = logging.getLogger(__name__)

SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


async def send_with_animation(bot: Bot, message: Message, text: str, delay: float = 0.3, **kwargs):
    """Show a typing indicator briefly before replying."""
    with contextlib.suppress(Exception):
        await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    await asyncio.sleep(delay)
    return await message.answer(text, **kwargs)


@contextlib.asynccontextmanager
async def typing(bot: Bot, chat_id: int):
    """Keep the 'typing…' indicator alive while a long task runs."""
    async def _loop():
        while True:
            with contextlib.suppress(Exception):
                await bot.send_chat_action(chat_id=chat_id, action="typing")
            await asyncio.sleep(4)
    task = asyncio.create_task(_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def safe_edit(msg: Message, text: str, reply_markup: Optional[InlineKeyboardMarkup] = None, **kw) -> Message:
    """edit_text that ignores 'message is not modified' and honours flood waits."""
    try:
        res = await msg.edit_text(text, reply_markup=reply_markup, **kw)
        return res if isinstance(res, Message) else msg
    except TelegramBadRequest as e:
        if "not modified" in str(e).lower():
            return msg
        raise
    except TelegramRetryAfter as e:
        await asyncio.sleep(min(e.retry_after, 5))
        return msg


def progress_bar(done: int, total: int, width: int = 10) -> str:
    done = max(0, min(done, total))
    filled = round(width * done / total) if total else 0
    return "▰" * filled + "▱" * (width - filled) + f" {round(100 * done / total) if total else 0}%"


def fmt_elapsed(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}m {s:02d}s" if m else f"{s}s"


class StageProgress:
    """A single Telegram message updated through named stages with spinner + progress bar."""

    def __init__(self, message: Message, title: str, stages: list[str], subtitle: str = "") -> None:
        self.message = message
        self.title = title
        self.stages = stages
        self.subtitle = subtitle
        self.index = 0
        self.detail = ""
        self.started = time.monotonic()
        self._frame = 0
        self._last_text = ""
        self._last_edit = 0.0

    def render(self, failed: bool = False, finished: bool = False) -> str:
        lines = [f"<b>{self.title}</b>"]
        if self.subtitle:
            lines.append(self.subtitle)
        lines.append("")
        for i, name in enumerate(self.stages):
            if finished or i < self.index:
                icon = "✅"
            elif i == self.index:
                icon = "❌" if failed else SPINNER[self._frame % len(SPINNER)]
            else:
                icon = "▫️"
            line = f"{icon} {name}"
            if i == self.index and self.detail and not finished:
                line += f"\n      <i>{html.escape(self.detail)}</i>"
            lines.append(line)
        done = len(self.stages) if finished else self.index
        lines += ["", progress_bar(done, len(self.stages)) + f"  ·  {fmt_elapsed(time.monotonic() - self.started)}"]
        return "\n".join(lines)

    async def update(self, index: Optional[int] = None, detail: Optional[str] = None, force: bool = False) -> None:
        if index is not None:
            self.index = max(self.index, min(index, len(self.stages) - 1))
        if detail is not None:
            self.detail = detail
        self._frame += 1
        now = time.monotonic()
        if not force and now - self._last_edit < 2.5:  # stay well under Telegram edit limits
            return
        text = self.render()
        if text == self._last_text:
            return
        try:
            await safe_edit(self.message, text)
            self._last_text, self._last_edit = text, now
        except Exception:
            logger.debug("progress edit failed", exc_info=True)

    async def finish(self, final_text: str, reply_markup: Optional[InlineKeyboardMarkup] = None) -> None:
        await safe_edit(self.message, final_text, reply_markup=reply_markup, disable_web_page_preview=True)


def main_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📱 Build APK", callback_data="build_apk")
    kb.button(text="🤖 Generate Code", callback_data="ai_code")
    kb.button(text="⚙️ Build Settings", callback_data="settings")
    kb.button(text="ℹ️ Help", callback_data="help")
    kb.adjust(2, 2)
    return kb.as_markup()


def back_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    return kb.as_markup()


def build_actions_menu(show_build: bool = False, can_download: bool = True) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if show_build:
        kb.button(text="🚀 Build APK", callback_data="build_last_code")
    kb.button(text="✏️ Refine", callback_data="refine")
    kb.button(text="🔁 Regenerate", callback_data="regen")
    if can_download:
        kb.button(text="📄 Get file", callback_data="download_code")
    kb.button(text="⬅️ Menu", callback_data="main_menu")
    kb.adjust(2, 2, 1) if show_build else kb.adjust(2, 2)
    return kb.as_markup()


def retry_menu(retry_data: Optional[str] = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if retry_data:
        kb.button(text="🔁 Try again", callback_data=retry_data)
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    kb.adjust(2)
    return kb.as_markup()


def settings_menu(opts: BuildOptions, ready: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, label in (("auto", "🔄 Auto"), ("portrait", "📱 Portrait"), ("landscape", "🖥 Landscape")):
        mark = "● " if opts.orientation == key else ""
        kb.button(text=f"{mark}{label}", callback_data=f"orient:{key}")
    for key, label in PERMISSION_LABELS.items():
        mark = "✅" if key in opts.permissions else "⬜"
        kb.button(text=f"{mark} {label}", callback_data=f"perm:{key}")
    kb.button(text="⬅️ Main Menu", callback_data="main_menu")
    kb.adjust(3, 2, 2, 1, 1)
    return kb.as_markup()


def settings_text(opts: BuildOptions, header: str = "⚙️ <b>Build settings</b>") -> str:
    perms = ", ".join(PERMISSION_LABELS[p] for p in opts.permissions) or "none (Internet only)"
    return (
        f"{header}\n\n"
        f"📛 Name: <b>{html.escape(opts.app_name)}</b>\n"
        f"📦 Package: <code>{opts.package_name}</code>\n"
        f"🏷 Version: <code>{opts.version_name}</code> (code {opts.version_code})\n"
        f"🧭 Orientation: {opts.orientation}\n"
        f"🎨 Theme: <code>{opts.theme_color}</code>\n"
        f"🔐 Extra permissions: {perms}\n\n"
        "Change with <code>/name</code>, <code>/package com.you.app</code>, "
        "<code>/version 1.2.0 [code]</code>, <code>/theme #0f172a</code> or the buttons below.\n"
        "Then <b>send a .zip</b> (with <code>index.html</code>) or <b>paste HTML</b> to build."
    )
