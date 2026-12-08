import logging

from aiogram import F, Router
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from handlers.ai_flow import run_ai_generation
from handlers.build_flow import run_build
from handlers.commands import HELP_TEXT, WELCOME_TEXT
from handlers.session import get_session
from services.build_options import ORIENTATIONS, PERMISSIONS, OptionError
from services.quality_validator import validate_html_content, wrap_html_in_zip
from services.self_healer import SelfHealer
from utils.formatters import detect_language, is_html
from utils.ui import (back_menu, build_actions_menu, main_menu, safe_edit, send_with_animation,
                      settings_menu, settings_text)

logger = logging.getLogger(__name__)
router = Router()


async def build_from_html(message: Message, session: dict, html_code: str, healer: SelfHealer) -> None:
    validation = validate_html_content(html_code)
    if not validation.valid:
        err = "\n".join(f"• {e}" for e in validation.errors)
        await message.answer(f"❌ <b>Quality gate failed</b>\n{err}", reply_markup=back_menu())
        return
    if validation.warnings:
        await message.answer("⚠️ " + "\n⚠️ ".join(validation.warnings) + "\n<i>Building anyway.</i>")
    zip_bytes = wrap_html_in_zip(html_code)
    session["last_zip"] = zip_bytes
    await run_build(message, session["options"], zip_bytes, healer)


@router.callback_query(F.data == "main_menu")
async def cb_main_menu(callback: CallbackQuery, user_sessions: dict) -> None:
    get_session(user_sessions, callback.from_user.id)["mode"] = None
    await safe_edit(callback.message, WELCOME_TEXT, reply_markup=main_menu())
    await callback.answer()


@router.callback_query(F.data == "help")
async def cb_help(callback: CallbackQuery) -> None:
    await safe_edit(callback.message, HELP_TEXT, reply_markup=back_menu())
    await callback.answer()


@router.callback_query(F.data == "build_apk")
async def cb_build_apk(callback: CallbackQuery, user_sessions: dict) -> None:
    get_session(user_sessions, callback.from_user.id)["mode"] = "awaiting_app_name"
    await safe_edit(
        callback.message,
        "📱 <b>New APK build</b>\n\nWhat should the app be called? "
        "<i>(letters, digits, spaces; up to 30 characters)</i>",
        reply_markup=back_menu())
    await callback.answer()


@router.callback_query(F.data == "settings")
async def cb_settings(callback: CallbackQuery, user_sessions: dict) -> None:
    opts = get_session(user_sessions, callback.from_user.id)["options"]
    await safe_edit(callback.message, settings_text(opts), reply_markup=settings_menu(opts))
    await callback.answer()


@router.callback_query(F.data.startswith("orient:"))
async def cb_orient(callback: CallbackQuery, user_sessions: dict) -> None:
    value = callback.data.split(":", 1)[1]
    if value not in ORIENTATIONS:
        await callback.answer("Unknown orientation", show_alert=True)
        return
    opts = get_session(user_sessions, callback.from_user.id)["options"]
    opts.orientation = value
    await safe_edit(callback.message, settings_text(opts), reply_markup=settings_menu(opts))
    await callback.answer(f"Orientation: {value}")


@router.callback_query(F.data.startswith("perm:"))
async def cb_perm(callback: CallbackQuery, user_sessions: dict) -> None:
    perm = callback.data.split(":", 1)[1]
    if perm not in PERMISSIONS:
        await callback.answer("Unknown permission", show_alert=True)
        return
    opts = get_session(user_sessions, callback.from_user.id)["options"]
    if perm in opts.permissions:
        opts.permissions.remove(perm)
    else:
        opts.permissions.append(perm)
    await safe_edit(callback.message, settings_text(opts), reply_markup=settings_menu(opts))
    await callback.answer()


@router.callback_query(F.data == "ai_code")
async def cb_ai_code(callback: CallbackQuery, user_sessions: dict) -> None:
    get_session(user_sessions, callback.from_user.id)["mode"] = "awaiting_ai_prompt"
    await safe_edit(
        callback.message,
        "🤖 <b>Generate or debug code</b>\n\nDescribe what you want, e.g.\n"
        "• <i>a landing page for a coffee shop with a dark theme</i>\n"
        "• <i>a Python script that renames files by date</i>\n"
        "• paste an error and ask me to fix it",
        reply_markup=back_menu())
    await callback.answer()


@router.callback_query(F.data == "regen")
async def cb_regen(callback: CallbackQuery, user_sessions: dict, healer: SelfHealer) -> None:
    session = get_session(user_sessions, callback.from_user.id)
    if not session["last_prompt"]:
        await callback.answer("Nothing to regenerate yet.", show_alert=True)
        return
    await callback.answer("Regenerating…")
    await run_ai_generation(callback.message, session["last_prompt"], user_sessions, callback.from_user.id, healer)


@router.callback_query(F.data == "refine")
async def cb_refine(callback: CallbackQuery, user_sessions: dict) -> None:
    session = get_session(user_sessions, callback.from_user.id)
    session["mode"] = "awaiting_refine"
    await callback.message.answer("✏️ What should I change? (e.g. <i>make the header sticky and use a green accent</i>)",
                                  reply_markup=back_menu())
    await callback.answer()


@router.callback_query(F.data == "download_code")
async def cb_download(callback: CallbackQuery, user_sessions: dict) -> None:
    code = get_session(user_sessions, callback.from_user.id)["last_code"]
    if not code:
        await callback.answer("No generated code in this session.", show_alert=True)
        return
    _, ext = detect_language(code)
    await callback.message.answer_document(BufferedInputFile(code.encode(), filename=f"generated.{ext}"))
    await callback.answer()


@router.callback_query(F.data == "build_last_code")
async def cb_build_last_code(callback: CallbackQuery, user_sessions: dict, healer: SelfHealer) -> None:
    session = get_session(user_sessions, callback.from_user.id)
    code, zip_bytes = session["last_code"], session.get("last_zip")
    if not code and not zip_bytes:
        await callback.answer("Nothing to build yet. Generate or paste HTML first.", show_alert=True)
        return
    await callback.answer("Starting APK build…")
    if zip_bytes and not code:
        await run_build(callback.message, session["options"], zip_bytes, healer)
    else:
        await build_from_html(callback.message, session, code, healer)


@router.message(F.text)
async def handle_text_modes(message: Message, user_sessions: dict, healer: SelfHealer) -> None:
    session = get_session(user_sessions, message.from_user.id)
    mode = session.get("mode")
    text = (message.text or "").strip()
    opts = session["options"]

    if mode == "awaiting_app_name":
        try:
            opts.set_name(text)
        except OptionError as e:
            await message.answer(f"⚠️ {e}\nTry another name:")
            return
        session["mode"] = "awaiting_zip_or_html"
        await send_with_animation(message.bot, message, settings_text(opts, "✅ <b>Name saved</b>"),
                                  reply_markup=settings_menu(opts))
    elif mode in ("awaiting_zip_or_html", "awaiting_zip"):
        if is_html(text):
            session["mode"], session["last_code"] = None, text
            await build_from_html(message, session, text, healer)
        else:
            await send_with_animation(
                message.bot, message,
                "I need either a <code>.zip</code> with <code>index.html</code> or pasted HTML markup.",
                reply_markup=back_menu())
    elif mode == "awaiting_refine" and session["last_code"]:
        session["mode"] = None
        prompt = (f"Current code:\n```\n{session['last_code']}\n```\n\nApply this change and return the full updated "
                  f"code:\n{text}")
        session["last_prompt"] = prompt
        await run_ai_generation(message, prompt, user_sessions, message.from_user.id, healer)
    elif mode in ("awaiting_ai_prompt", "awaiting_refine"):
        session["mode"] = None
        await run_ai_generation(message, text, user_sessions, message.from_user.id, healer)
    elif len(text) >= 8 and not text.startswith("/"):
        # No active flow: treat free text as an AI request instead of a dead-end menu.
        if is_html(text):
            session["last_code"] = text
            await message.answer("That looks like HTML. Build it into an APK?",
                                 reply_markup=build_actions_menu(True))
        else:
            await run_ai_generation(message, text, user_sessions, message.from_user.id, healer)
    else:
        await send_with_animation(message.bot, message, "Choose an action from the menu below:",
                                  reply_markup=main_menu())
