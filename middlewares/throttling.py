import time
from collections import defaultdict, deque
from typing import Any, Awaitable, Callable, Deque, Dict
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject


class SlidingWindowRateLimitMiddleware(BaseMiddleware):
    def __init__(self, max_requests: int = 10, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[int, Deque[float]] = defaultdict(deque)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = None
        if isinstance(event, (Message, CallbackQuery)):
            user = event.from_user

        if user is not None:
            now = time.monotonic()
            q = self._hits[user.id]
            while q and now - q[0] > self.window_seconds:
                q.popleft()

            if len(q) >= self.max_requests:
                msg = "Too many requests. Please wait a moment."
                if isinstance(event, Message):
                    await event.answer(msg)
                elif isinstance(event, CallbackQuery):
                    await event.answer(msg, show_alert=True)
                return None

            q.append(now)
            if len(self._hits) > 5000:  # drop idle users to bound memory
                for uid in [u for u, d in self._hits.items() if not d or now - d[-1] > self.window_seconds]:
                    self._hits.pop(uid, None)

        return await handler(event, data)
