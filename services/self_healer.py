import asyncio
import html
import logging
import time
import traceback
from typing import Optional

from aiogram import Bot

logger = logging.getLogger(__name__)

_ALERT_COOLDOWN = 60.0


class SelfHealer:
    """Logs errors in full, alerts the admin (de-duplicated) and optionally asks the AI for a diagnosis."""

    def __init__(self, bot: Bot, admin_chat_id: Optional[int]):
        self.bot = bot
        self.admin_chat_id = admin_chat_id
        self._recent: dict[str, float] = {}

    async def report_and_heal(self, exception: BaseException, context: str = "", use_ai: bool = True) -> str:
        tb = "".join(traceback.format_exception(type(exception), exception, exception.__traceback__))
        logger.error("[SelfHealer] %s: %s\n%s", context, exception, tb)

        if not self.admin_chat_id:
            return "logged"
        key = f"{type(exception).__name__}:{str(exception)[:80]}"
        now = time.monotonic()
        if now - self._recent.get(key, 0) < _ALERT_COOLDOWN:
            return "suppressed"
        self._recent[key] = now
        if len(self._recent) > 200:
            self._recent = {k: v for k, v in self._recent.items() if now - v < _ALERT_COOLDOWN}

        try:
            await self.bot.send_message(
                self.admin_chat_id,
                f"🚨 <b>{html.escape(type(exception).__name__)}</b>\n"
                f"Context: <code>{html.escape(context)}</code>\n"
                f"Detail: {html.escape(str(exception)[:400])}",
            )
        except Exception as exc:
            logger.warning("Could not alert admin: %s", exc)

        if use_ai:
            asyncio.create_task(self._suggest(exception, tb))
        return "reported"

    async def _suggest(self, exception: BaseException, tb: str) -> None:
        # Imported lazily; never let a failing AI call raise into the caller.
        try:
            from services.ai_service import generate
            from utils.formatters import markdown_to_telegram_html
            res = await asyncio.wait_for(
                generate(f"Diagnose this error and suggest a fix:\n{exception}\n{tb[-1200:]}", kind="explain"),
                timeout=90,
            )
            await self.bot.send_message(
                self.admin_chat_id, f"💡 <b>AI suggestion</b> ({res.provider})\n"
                                    f"{markdown_to_telegram_html(res.text)[:3500]}")
        except Exception as exc:
            logger.info("AI diagnosis skipped: %s", exc)
