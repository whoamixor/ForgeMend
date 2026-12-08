import asyncio
import logging
from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

from config import settings
from handlers import callbacks, commands, documents
from middlewares.logging import StructuredLoggingMiddleware
from middlewares.throttling import SlidingWindowRateLimitMiddleware
from services.self_healer import SelfHealer


async def health_handler(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def on_startup(bot: Bot, healer: SelfHealer) -> None:
    if settings.webhook_url:
        webhook_endpoint = f"{settings.webhook_url.rstrip('/')}{settings.webhook_path}"
        await bot.set_webhook(
            url=webhook_endpoint,
            secret_token=settings.webhook_secret,
            drop_pending_updates=True,
        )
        logging.info("Webhook set to %s", webhook_endpoint)
    else:
        await bot.delete_webhook(drop_pending_updates=False)
        logging.info("Starting in long-polling mode")

    try:
        await bot.send_message(settings.admin_chat_id, "🟢 <b>App Builder Bot</b> is online.")
    except Exception as exc:
        logging.warning("Could not send startup message to admin: %s", exc)


async def on_shutdown(bot: Bot) -> None:
    if settings.webhook_url:
        await bot.delete_webhook()
    await bot.session.close()


async def main() -> None:
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    healer = SelfHealer(bot=bot, admin_chat_id=settings.admin_chat_id)

    dp["healer"] = healer
    dp["user_sessions"] = {}

    dp.update.middleware(StructuredLoggingMiddleware())
    dp.message.middleware(
        SlidingWindowRateLimitMiddleware(
            max_requests=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )
    )
    dp.callback_query.middleware(
        SlidingWindowRateLimitMiddleware(
            max_requests=settings.rate_limit_requests * 2,
            window_seconds=settings.rate_limit_window_seconds,
        )
    )

    dp.include_router(commands.router)
    dp.include_router(callbacks.router)
    dp.include_router(documents.router)

    @dp.error()
    async def global_error_handler(event: ErrorEvent) -> bool:
        context = f"update_id={event.update.update_id}"
        await healer.report_and_heal(event.exception, context=context)
        return True

    if settings.webhook_url:
        app = web.Application()
        app.router.add_get("/health", health_handler)
        webhook_requests_handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            secret_token=settings.webhook_secret,
        )
        webhook_requests_handler.register(app, path=settings.webhook_path)
        setup_application(app, dp, bot=bot)

        async def _startup(_: web.Application) -> None:
            await on_startup(bot, healer)

        async def _shutdown(_: web.Application) -> None:
            await on_shutdown(bot)

        app.on_startup.append(_startup)
        app.on_shutdown.append(_shutdown)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, host=settings.host, port=settings.port)
        await site.start()
        logging.info("Webhook server running on %s:%s", settings.host, settings.port)
        try:
            while True:
                await asyncio.sleep(3600)
        finally:
            await runner.cleanup()
    else:
        await on_startup(bot, healer)
        try:
            await dp.start_polling(bot)
        finally:
            await on_shutdown(bot)


if __name__ == "__main__":
    asyncio.run(main())
