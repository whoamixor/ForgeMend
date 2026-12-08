import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import is_admin
from handlers.commands import HELP_TEXT, WELCOME_TEXT
from handlers.flows import build_from_html, run_ai_generation
from services.self_healer import SelfHealer
from utils.formatters import guess_extension
from utils.session import SessionStore
from utils.ui import (
    back_menu,
    main_menu,
    send_with_animation,
    settings_menu,
    settings_text,
)

logger = logging.getLogger(__name__)
router = Router()

SET_PROMPTS = {
    "name": ("awaiting_name", "✏️ Send the app name (max 30 characters):"),
    "package": ("awaiting_package", "📦 Send the package name, e.g. <code>com.example.myapp</code>:"),
    "version": ("awaiting_version", "🔢 Send the version like <code>1.2.3</code> or <code>1.2.3 12</code>:"),
    "theme": ("awaiting_theme", "🎨 Send a hex color like <code>#4F46E5</code>:"),
}
SETTERS = {
    "awaiting_name": "set_name", "awaiting_package": "set_package", "awaiting_version": "set_version",
    "awaiting_theme": "set_theme", "awaiting_orientation": "set_orientation",
    "awaiting_permissions": "set_permissions",
}


async def _edit(callback: CallbackQuery, text: str, markup=None) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            await callback.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "main_menu")
async def cb_main_menu(callback: CallbackQuery, sessions: SessionStore) -> None:
    sessions.get(callback.from_user.id).mode = None
    await _edit(callback, WELCOME_TEXT, main_menu(is_admin(callback.from_user.id)))
    await callback.answer()


@router.callback_query(F.data == "help")
async def cb_help(callback: CallbackQuery) -> None:
    await _edit(callback, HELP_TEXT, back_menu())
    await callback.answer()


@router.callback_query(F.data == "settings")
async def cb_settings(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    await _edit(callback, settings_text(s), settings_menu(s))
    await callback.answer()


@router.callback_query(F.data.startswith("set:"))
async def cb_set(callback: CallbackQuery, sessions: SessionStore) -> None:
    field = callback.data.split(":", 1)[1]
    if field not in SET_PROMPTS:
        await callback.answer()
        return
    mode, prompt = SET_PROMPTS[field]
    sessions.get(callback.from_user.id).mode = mode
    await callback.message.answer(prompt)
    await callback.answer()


@router.callback_query(F.data.startswith("orient:"))
async def cb_orient(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    s.set_orientation(callback.data.split(":", 1)[1])
    await _edit(callback, settings_text(s), settings_menu(s))
    await callback.answer(f"Orientation: {s.orientation}")


@router.callback_query(F.data.startswith("perm:"))
async def cb_perm(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    perm = callback.data.split(":", 1)[1]
    s.permissions ^= {perm} if perm in ("camera", "microphone", "location", "vibration", "notification") else set()
    await _edit(callback, settings_text(s), settings_menu(s))
    await callback.answer()


@router.callback_query(F.data == "build_apk")
async def cb_build_apk(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    s.mode = "awaiting_zip_or_html"
    await _edit(
        callback,
        f"📱 Building <code>{html.escape(s.app_name)}</code> (<code>{html.escape(s.effective_package)}</code>).\n"
        "Upload a <code>.zip</code> with <code>index.html</code> in its root, or paste HTML.\n"
        "Change name, package, version, theme, orientation and permissions in ⚙️ App Settings first.",
        back_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "ai_code")
async def cb_ai_code(callback: CallbackQuery, sessions: SessionStore) -> None:
    sessions.get(callback.from_user.id).mode = "awaiting_ai_prompt"
    await _edit(callback, "🤖 Describe the web page or code to generate — or paste an error to debug:", back_menu())
    await callback.answer()


@router.callback_query(F.data == "refine")
async def cb_refine(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_code:
        await callback.answer("Nothing to refine yet.", show_alert=True)
        return
    s.mode = "awaiting_refine"
    await callback.message.answer("✏️ What should I change? (e.g. “make the header sticky and add a dark theme”)")
    await callback.answer()


@router.callback_query(F.data == "regen")
async def cb_regen(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_prompt:
        await callback.answer("Nothing to regenerate yet.", show_alert=True)
        return
    await callback.answer("Regenerating...")
    await run_ai_generation(callback.message, s.last_prompt, s)


@router.callback_query(F.data == "get_file")
async def cb_get_file(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_code:
        await callback.answer("No generated code in this session.", show_alert=True)
        return
    ext = guess_extension(s.last_code)
    name = "index.html" if ext == "html" else f"generated.{ext}"
    await callback.message.answer_document(BufferedInputFile(s.last_code.encode(), filename=name), caption="📄 Your file")
    await callback.answer()


@router.callback_query(F.data == "build_last_code")
async def cb_build_last_code(callback: CallbackQuery, sessions: SessionStore, healer: SelfHealer) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_code:
        await callback.answer("No generated code in this session.", show_alert=True)
        return
    await callback.answer("Starting APK build...")
    await build_from_html(callback.message, s, s.last_code, healer)


@router.callback_query(F.data == "self_heal")
async def cb_self_heal(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Admin only.", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer("Run /status for full diagnostics.", reply_markup=back_menu())


@router.message(F.text)
async def handle_text(message: Message, sessions: SessionStore, healer: SelfHealer) -> None:
    s = sessions.get(message.from_user.id)
    mode = s.mode
    text = (message.text or "").strip()

    if text.startswith("/"):
        await message.answer("Unknown command. Try /help.", reply_markup=back_menu())
    elif mode in SETTERS:
        err = getattr(s, SETTERS[mode])(text)
        if err:
            await message.answer(f"❌ {html.escape(err)}\nTry again, or /start to cancel.")
        else:
            s.mode = None
            await message.answer("✅ Saved.\n\n" + settings_text(s), reply_markup=settings_menu(s))
    elif mode == "awaiting_zip_or_html":
        low = text.lower()
        if "<html" in low or "<!doctype html" in low or "<div" in low or "<body" in low:
            s.mode = None
            s.last_code = text
            await build_from_html(message, s, text, healer)
        else:
            await send_with_animation(
                message.bot, message,
                "Please upload a <code>.zip</code> with <code>index.html</code> or paste full HTML markup.",
                reply_markup=back_menu())
    elif mode == "awaiting_ai_prompt":
        s.mode = None
        await run_ai_generation(message, text, s)
    elif mode == "awaiting_refine":
        s.mode = None
        await run_ai_generation(message, text, s, refine=True)
    else:
        await send_with_animation(message.bot, message, "Choose an action:",
                                  reply_markup=main_menu(is_admin(message.from_user.id)))
