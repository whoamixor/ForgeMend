import asyncio
import contextlib
import html
import logging
import time

from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import Message

from utils.formatters import format_duration

logger = logging.getLogger(__name__)
FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


class Progress:
    """Live status message: spinner, step checklist, elapsed time."""

    def __init__(self, message: Message, title: str, steps: list[str], interval: float = 2.0) -> None:
        self._origin = message
        self.title = title
        self.steps = steps
        self.interval = interval
        self.current = 0
        self.detail = ""
        self.msg: Message | None = None
        self._start = time.monotonic()
        self._task: asyncio.Task | None = None
        self._last = ""
        self._frame = 0

    def render(self, spinner: bool = True) -> str:
        lines = [f"<b>{html.escape(self.title)}</b>", ""]
        for i, step in enumerate(self.steps):
            if i < self.current:
                lines.append(f"✅ {html.escape(step)}")
            elif i == self.current:
                mark = FRAMES[self._frame % len(FRAMES)] if spinner else "▶️"
                lines.append(f"{mark} <b>{html.escape(step)}</b>" + (f" — {html.escape(self.detail)}" if self.detail else ""))
            else:
                lines.append(f"▫️ {html.escape(step)}")
        lines += ["", f"⏱ {format_duration(time.monotonic() - self._start)}"]
        return "\n".join(lines)

    async def _edit(self, text: str, markup=None) -> None:
        if not self.msg or text == self._last:
            return
        try:
            await self.msg.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
            self._last = text
        except TelegramRetryAfter as exc:
            await asyncio.sleep(min(exc.retry_after, 10))
        except TelegramBadRequest as exc:
            if "not modified" not in str(exc):
                logger.warning("progress edit failed: %s", exc)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            self._frame += 1
            await self._edit(self.render())

    async def start(self) -> "Progress":
        self.msg = await self._origin.answer(self.render())
        self._last = self.render()
        self._task = asyncio.create_task(self._loop())
        return self

    def step(self, index: int, detail: str = "") -> None:
        self.current, self.detail = index, detail

    def set_detail(self, detail: str) -> None:
        self.detail = detail

    async def _halt(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    async def finish(self, text: str, markup=None) -> None:
        await self._halt()
        self._last = ""
        await self._edit(text, markup)

    async def delete(self) -> None:
        await self._halt()
        if self.msg:
            with contextlib.suppress(Exception):
                await self.msg.delete()
