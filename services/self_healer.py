import html
import logging
import time
import traceback

from aiogram import Bot

logger = logging.getLogger(__name__)


class SelfHealer:
    """Logs errors, alerts the admin (rate limited) and attaches an AI diagnosis."""

    def __init__(self, bot: Bot, admin_chat_id, min_interval: float = 30.0) -> None:
        self.bot = bot
        self.admin_chat_id = admin_chat_id
        self.min_interval = min_interval
        self._last_alert = 0.0
        self._in_report = False

    async def report_and_heal(self, exception: BaseException, context: str = "", diagnose: bool = True) -> None:
        tb = "".join(traceback.format_exception(type(exception), exception, exception.__traceback__))
        logger.error("[SelfHealer] %s: %s\n%s", context, exception, tb)
        now = time.monotonic()
        if not self.admin_chat_id or self._in_report or now - self._last_alert < self.min_interval:
            return
        self._in_report, self._last_alert = True, now
        try:
            await self.bot.send_message(
                self.admin_chat_id,
                f"🚨 <b>Error</b>\n<b>Context:</b> <code>{html.escape(context)}</code>\n"
                f"<b>Detail:</b> <code>{html.escape(str(exception)[:400])}</code>",
            )
            if diagnose:
                from services.ai_service import generate_text
                from utils.formatters import render_markdown

                text = await generate_text(f"Error in a Telegram bot:\n{exception}\n\n{tb[-1500:]}")
                await self.bot.send_message(self.admin_chat_id, "💡 <b>AI diagnosis</b>\n" + render_markdown(text)[:3500])
        except Exception as exc:
            logger.warning("SelfHealer could not alert admin: %s", exc)
        finally:
            self._in_report = False
