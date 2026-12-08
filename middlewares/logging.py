import json
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

logger = logging.getLogger("bot.audit")


class StructuredLoggingMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject, data: dict[str, Any]) -> Any:
        start = time.perf_counter()
        update_id = event.update_id if isinstance(event, Update) else None
        kind = event.event_type if isinstance(event, Update) else type(event).__name__
        try:
            return await handler(event, data)
        finally:
            logger.info(json.dumps({"event": "telegram_update", "type": kind, "update_id": update_id,
                                    "duration_ms": round((time.perf_counter() - start) * 1000, 2)}))
