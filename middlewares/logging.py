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
        kind, user_id = None, None
        if isinstance(event, Update):
            kind = event.event_type
            inner = getattr(event, kind, None) if kind else None
            user_id = getattr(getattr(inner, "from_user", None), "id", None)
        outcome = "ok"
        try:
            return await handler(event, data)
        except Exception:
            outcome = "error"
            raise
        finally:
            logger.info(json.dumps({
                "event": "telegram_update", "update_id": update_id, "type": kind, "user_id": user_id,
                "outcome": outcome, "duration_ms": round((time.perf_counter() - start) * 1000, 2),
            }))
