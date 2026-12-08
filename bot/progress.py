"""One editable status message that walks through steps."""
import asyncio
import contextlib
import logging
import re
import time
from typing import Any, Awaitable, Callable, Sequence

from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramRetryAfter
from aiogram.types import Message

from bot import strings, ui

logger = logging.getLogger(__name__)
MIN_EDIT_INTERVAL = 1.0
_TAGS = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)


def _plain(text: str) -> str:
    import html
    return html.unescape(_TAGS.sub("", text))


class Progress:
    def __init__(self, message: Message, min_interval: float = MIN_EDIT_INTERVAL) -> None:
        self.origin = message
        self.min_interval = min_interval
        self.msg: Message | None = None
        self._last_edit = 0.0
        self._last_text = ""

    async def _typing(self) -> None:
        with contextlib.suppress(Exception):
            await self.origin.bot.send_chat_action(chat_id=self.origin.chat.id, action=ChatAction.TYPING)

    async def _fresh(self, text: str, markup=None) -> None:
        """Send a NEW message; plain text if HTML is rejected. Never raises."""
        for kwargs in ({}, {"parse_mode": None}):
            try:
                body = text if not kwargs else _plain(text)
                self.msg = await self.origin.answer(body, reply_markup=markup, **kwargs)
                return
            except TelegramAPIError as exc:
                logger.warning("send failed: %s", exc)
            except Exception as exc:
                logger.warning("send failed: %s", exc)
                return

    async def show(self, text: str, markup=None, force: bool = False) -> None:
        """Create or edit the status message, throttled to one edit per interval."""
        if self.msg is not None and text == self._last_text:
            return
        if self.msg is not None:
            wait = self.min_interval - (time.monotonic() - self._last_edit)
            if wait > 0:
                await asyncio.sleep(wait)
        self._last_text = text
        if self.msg is None:
            await self._fresh(text, markup)
            self._last_edit = time.monotonic()
            return
        try:
            await self.msg.edit_text(text, reply_markup=markup, parse_mode="HTML")
        except TelegramRetryAfter as exc:
            await asyncio.sleep(min(exc.retry_after, 5))
            await self._fresh(text, markup)
        except TelegramBadRequest as exc:
            if "not modified" in str(exc).lower():
                pass  # silent skip
            elif "parse" in str(exc).lower() or "entities" in str(exc).lower():
                try:
                    await self.msg.edit_text(_plain(text), reply_markup=markup, parse_mode=None)
                except TelegramAPIError:
                    await self._fresh(text, markup)
            else:
                await self._fresh(text, markup)
        except TelegramAPIError:
            await self._fresh(text, markup)
        self._last_edit = time.monotonic()

    async def step(self, index: int, total: int, label: str) -> None:
        await self._typing()
        await self.show(ui.step_line(index, total, label))

    async def done(self, label: str = strings.S_DONE, markup=None) -> None:
        await self.show(ui.done_line(label), markup)

    async def fail(self, text: str, markup=None) -> None:
        await self.show(f"{ui.I_ERR} {ui.escape_html(text)}", markup, force=True)

    async def delete(self) -> None:
        if self.msg:
            with contextlib.suppress(Exception):
                await self.msg.delete()


async def run_steps(message: Message, steps: Sequence[tuple[str, Callable[[], Awaitable[Any]] | None]],
                    progress: Progress | None = None, final_label: str = strings.S_DONE) -> tuple[Progress, Any]:
    """Run labelled steps in order on ONE status message; returns (progress, last result).

    The caller sends the result afterwards. On failure the exception propagates after the
    status shows a failed state, so the caller decides the final text.
    """
    progress = progress or Progress(message)
    total = len(steps)
    result: Any = None
    for i, (label, action) in enumerate(steps, start=1):
        await progress.step(i, total, label)
        if action is not None:
            result = await action()
    await progress.done(final_label)
    return progress, result
