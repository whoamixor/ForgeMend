import html
import logging

from aiogram import F, Router
from aiogram.types import Message

from handlers.flows import start_build
from services.quality_validator import MAX_UPLOAD
from services.self_healer import SelfHealer
from utils.session import SessionStore
from utils.ui import back_menu

logger = logging.getLogger(__name__)
router = Router()


@router.message(F.document)
async def handle_document_upload(message: Message, sessions: SessionStore, healer: SelfHealer) -> None:
    doc = message.document
    if not doc or not (doc.file_name or "").lower().endswith(".zip"):
        await message.answer(
            "Please upload a <code>.zip</code> archive with <code>index.html</code> in its root.",
            reply_markup=back_menu())
        return
    if doc.file_size and doc.file_size > MAX_UPLOAD:
        await message.answer("❌ The ZIP is larger than 20 MB, which is Telegram's limit for bots. "
                             "Remove large assets and try again.", reply_markup=back_menu())
        return

    s = sessions.get(message.from_user.id)
    s.mode = None
    try:
        file_info = await message.bot.get_file(doc.file_id)
        downloaded = await message.bot.download_file(file_info.file_path)
        zip_bytes = downloaded.read() if downloaded else b""
    except Exception as exc:
        logger.error("zip download failed: %s", exc)
        await message.answer(f"❌ Could not download the file from Telegram: {html.escape(str(exc)[:150])}",
                             reply_markup=back_menu())
        return
    await start_build(message, s, zip_bytes, healer)
