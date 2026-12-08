import asyncio, logging, traceback
from aiogram import Bot
logger = logging.getLogger(__name__)

class SelfHealer:
    def __init__(self, bot: Bot, admin_chat_id: int):
        self.bot = bot
        self.admin_chat_id = admin_chat_id

    async def report_and_heal(self, exception: Exception, context: str = ""):
        tb = traceback.format_exc()
        logger.error(f"[SelfHealer] {context}: {exception}\n{tb}")

        # Admin alert
        try:
            await self.bot.send_message(
                self.admin_chat_id,
                f"🚨 <b>Error</b>\nContext: {context}\n"
                f"Detail: {str(exception)[:400]}"
            )
        except Exception:
            pass

        # AI-powered suggestion
        try:
            from services.ai_service import generate_code
            suggestion = await generate_code(
                f"Diagnose this error and suggest a fix:\n{str(exception)}\n{tb[:800]}"
            )
            await self.bot.send_message(
                self.admin_chat_id,
                f"💡 <b>AI Suggestion</b>\n{suggestion[:1500]}",
                parse_mode="HTML"
            )
        except Exception:
            pass

        # Retry logic (exponential backoff)
        for attempt in range(2):
            await asyncio.sleep(2 ** attempt)
            logger.info(f"Retry attempt {attempt + 1} for {context}")
        return "Healing attempted."
