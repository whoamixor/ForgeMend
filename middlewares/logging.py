import json
import logging
import time
from typing import Any, Awaitable, Callable, Dict
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Update

logger = logging.getLogger("bot.audit")


class StructuredLoggingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        start = time.perf_counter()
        update_id = event.update_id if isinstance(event, Update) else None
        try:
            return await handler(event, data)
        finally:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            payload = {
                "event": "telegram_update",
                "update_id": update_id,
                "duration_ms": duration_ms,
            }
            logger.info(json.dumps(payload))
