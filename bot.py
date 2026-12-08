import asyncio
import logging
import os
import sys

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import ErrorEvent
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    stream=sys.stdout,
)

from config import settings  # noqa: E402  (after logging so config warnings are visible)
from handlers import callbacks, commands, documents  # noqa: E402
from middlewares.logging import StructuredLoggingMiddleware  # noqa: E402
from middlewares.throttling import SlidingWindowRateLimitMiddleware  # noqa: E402
from services import ai_service  # noqa: E402
from services.apk_builder import ApkBuilderService, BuildConfigError  # noqa: E402
from services.self_healer import SelfHealer  # noqa: E402
from utils.status_page import render_status_page  # noqa: E402

logger = logging.getLogger("bot")


def _github_configured() -> bool:
    return bool(settings.github_token and settings.repo)


def build_web_app(mode: str) -> web.Application:
    app = web.Application()

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "mode": mode})

    async def index(_: web.Request) -> web.Response:
        page = render_status_page(mode, [p["name"] for p in ai_service.configured_providers()], _github_configured())
        return web.Response(text=page, content_type="text/html")

    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    return app


async def log_startup_diagnostics(bot: Bot) -> None:
    me = await bot.get_me()
    logger.info("Authenticated as @%s (id=%s)", me.username, me.id)

    provs = ai_service.configured_providers()
    if provs:
        logger.info("AI providers ready: %s", ", ".join(p["name"] for p in provs))
    else:
        logger.error("NO AI provider has a valid key. Set GEMINI_API_KEY and/or GROQ_API_KEY in Railway "
                     "(empty values and placeholders like '...' are ignored).")

    if not settings.admin_chat_id:
        logger.warning("ADMIN_CHAT_ID missing/invalid: admin alerts and /status are disabled.")
    try:
        builder = ApkBuilderService()
        for ok, text in await builder.check_access():
            (logger.info if ok else logger.error)("GitHub check: %s", text)
    except BuildConfigError as exc:
        logger.error("GitHub APK builds disabled: %s", exc)
    except Exception as exc:
        logger.error("GitHub check failed: %s", exc)


async def main() -> None:
    if not settings.bot_token:
        logger.critical("BOT_TOKEN is missing or a placeholder. Set it in Railway > Variables.")
        sys.exit(1)

    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    healer = SelfHealer(bot=bot, admin_chat_id=settings.admin_chat_id)
    dp["healer"] = healer
    dp["user_sessions"] = {}

    dp.update.middleware(StructuredLoggingMiddleware())
    dp.message.middleware(SlidingWindowRateLimitMiddleware(
        max_requests=settings.rate_limit_requests, window_seconds=settings.rate_limit_window_seconds))
    dp.callback_query.middleware(SlidingWindowRateLimitMiddleware(
        max_requests=settings.rate_limit_requests * 3, window_seconds=settings.rate_limit_window_seconds))

    dp.include_router(commands.router)
    dp.include_router(callbacks.router)
    dp.include_router(documents.router)

    @dp.error()
    async def global_error_handler(event: ErrorEvent) -> bool:
        await healer.report_and_heal(event.exception, context=f"update_id={event.update.update_id}", use_ai=False)
        # Tell the user something went wrong instead of leaving the chat hanging.
        try:
            msg = event.update.message or (event.update.callback_query and event.update.callback_query.message)
            if event.update.callback_query:
                await event.update.callback_query.answer("Something went wrong. Please try again.", show_alert=True)
            elif msg:
                await msg.answer("⚠️ Something went wrong on my side. Please try again; the admin has been notified.")
        except Exception:
            pass
        return True

    mode = "webhook" if settings.webhook_url else "long polling"
    app = build_web_app(mode)

    try:
        await log_startup_diagnostics(bot)
    except TelegramUnauthorizedError:
        logger.critical("Telegram rejected BOT_TOKEN (401). Create a new token with @BotFather.")
        await bot.session.close()
        sys.exit(1)
    except Exception as exc:
        logger.error("Startup diagnostics failed (continuing): %s", exc)

    if settings.webhook_url:
        endpoint = f"{settings.webhook_url.rstrip('/')}{settings.webhook_path}"
        SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=settings.webhook_secret).register(
            app, path=settings.webhook_path)
        setup_application(app, dp, bot=bot)
        await bot.set_webhook(url=endpoint, secret_token=settings.webhook_secret, drop_pending_updates=True,
                              allowed_updates=dp.resolve_used_update_types())
        logger.info("Webhook set to %s", endpoint)
    else:
        try:
            await bot.delete_webhook(drop_pending_updates=False)
        except Exception as exc:
            logger.error("Could not clear webhook (continuing; polling will retry): %s", exc)
        logger.info("Starting in long-polling mode")

    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, host=settings.host, port=settings.port).start()
    logger.info("HTTP server on %s:%s (/ and /health)", settings.host, settings.port)

    if settings.admin_chat_id:
        try:
            await bot.send_message(settings.admin_chat_id, f"🟢 <b>ForgeMend</b> is online ({mode}).")
        except Exception as exc:
            logger.warning("Could not send startup message to admin: %s", exc)

    try:
        if settings.webhook_url:
            await asyncio.Event().wait()
        else:
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(),
                                   handle_signals=True)
    finally:
        await runner.cleanup()
        if settings.webhook_url:
            try:
                await bot.delete_webhook()
            except Exception:
                pass
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
