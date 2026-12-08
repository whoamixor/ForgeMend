import logging

from aiogram import F, Router
from aiogram.types import Message

from handlers.build_flow import run_build
from handlers.session import get_session
from services.quality_validator import validate_zip_archive
from services.self_healer import SelfHealer
from utils.ui import back_menu, retry_menu

import html

logger = logging.getLogger(__name__)
router = Router()

MAX_ZIP_BYTES = 19 * 1024 * 1024  # Telegram bots can download files up to 20 MB


@router.message(F.document)
async def handle_document_upload(message: Message, user_sessions: dict, healer: SelfHealer) -> None:
    doc = message.document
    if not doc or not (doc.file_name or "").lower().endswith(".zip"):
        await message.answer(
            "Please upload a <code>.zip</code> archive containing an <code>index.html</code> entry point.",
            reply_markup=back_menu())
        return
    if (doc.file_size or 0) > MAX_ZIP_BYTES:
        await message.answer("That zip is over 19 MB, which is the most Telegram lets me download. "
                             "Compress images or remove unused files and try again.", reply_markup=back_menu())
        return

    session = get_session(user_sessions, message.from_user.id)
    options = session["options"]
    status = await message.answer("📥 Downloading and checking your ZIP…")
    try:
        file_info = await message.bot.get_file(doc.file_id)
        downloaded = await message.bot.download_file(file_info.file_path)
        zip_bytes = downloaded.read() if downloaded else b""
    except Exception as exc:
        logger.warning("ZIP download failed: %s", exc)
        await status.edit_text("⚠️ I couldn't download that file from Telegram. Please send it again.",
                               reply_markup=retry_menu())
        return

    validation = validate_zip_archive(zip_bytes)
    if not validation.valid:
        errors_html = "\n".join(f"• {html.escape(err)}" for err in validation.errors)
        await status.edit_text(f"❌ <b>ZIP validation failed</b>\n{errors_html}", reply_markup=back_menu())
        return

    await status.delete()
    session["mode"] = None
    session["last_zip"] = zip_bytes
    if validation.warnings:
        await message.answer("⚠️ " + "\n⚠️ ".join(html.escape(w) for w in validation.warnings))
    await run_build(message, options, zip_bytes, healer)
