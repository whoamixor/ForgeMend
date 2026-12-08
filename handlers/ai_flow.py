import html
import logging

from aiogram.types import BufferedInputFile, Message

from handlers.session import get_session
from services.ai_service import AIUnavailableError, generate
from services.self_healer import SelfHealer
from utils.formatters import (detect_language, format_code_block, is_html,
                              markdown_to_telegram_html, split_message)
from utils.ui import StageProgress, build_actions_menu, retry_menu, safe_edit, typing

logger = logging.getLogger(__name__)

INLINE_LIMIT = 3300


async def run_ai_generation(
    message: Message, prompt: str, user_sessions: dict, user_id: int, healer: SelfHealer
) -> None:
    session = get_session(user_sessions, user_id)
    session["last_prompt"] = prompt
    status = await message.answer("⏳ Working on it…")
    progress = StageProgress(status, "🤖 Generating", ["Understand request", "Ask AI", "Format result"])
    await progress.update(0, force=True)

    async def on_attempt(provider: str, model: str) -> None:
        await progress.update(1, f"{provider} · {model}")

    try:
        async with typing(message.bot, message.chat.id):
            await progress.update(1, "Contacting providers", force=True)
            result = await generate(prompt, on_attempt=on_attempt)
    except AIUnavailableError as exc:
        if exc.attempts:
            await healer.report_and_heal(exc, context="ai_generation:" + " | ".join(exc.attempts)[:300], use_ai=False)
        await safe_edit(status, f"⚠️ {html.escape(exc.user_message)}", reply_markup=retry_menu("regen"))
        return

    await progress.update(2, force=True)
    session["last_kind"] = result.kind
    footer = f"\n\n<i>{html.escape(result.provider)} · {result.elapsed:.1f}s</i>"

    if result.kind == "explain":
        text = markdown_to_telegram_html(result.text)
        chunks = split_message(text)
        await safe_edit(status, chunks[0] + (footer if len(chunks) == 1 else ""),
                        reply_markup=build_actions_menu(False, can_download=False) if len(chunks) == 1 else None)
        for i, chunk in enumerate(chunks[1:], start=2):
            last = i == len(chunks)
            await message.answer(chunk + (footer if last else ""),
                                 reply_markup=build_actions_menu(False, can_download=False) if last else None)
        return

    code = result.text
    session["last_code"] = code
    lang, ext = detect_language(code)
    html_ok = is_html(code)
    header = f"✅ <b>{lang.upper()}</b> · {len(code.splitlines())} lines"
    if len(html.escape(code)) <= INLINE_LIMIT:
        await safe_edit(status, f"{header}\n{format_code_block(code, lang=lang)}{footer}",
                        reply_markup=build_actions_menu(html_ok))
    else:
        await status.delete()
        await message.answer_document(
            BufferedInputFile(code.encode("utf-8"), filename=f"generated.{ext}"),
            caption=f"{header}\nToo long for a chat message, so it's attached.{footer}",
            reply_markup=build_actions_menu(html_ok),
        )
