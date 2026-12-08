import html
import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from config import is_admin
from bot import menus, strings, ui
from bot.workflow import workflows
from handlers import commands as cmds
from handlers.flows import build_from_html, run_ai_generation
from services.self_healer import SelfHealer
from utils.formatters import guess_extension
from utils.session import SessionStore
from utils.ui import (
    back_menu,
    send_with_animation,
    settings_menu,
    settings_text,
)

logger = logging.getLogger(__name__)
router = Router()

SET_PROMPTS = {
    "name": ("awaiting_name", "Send the app name (max 30 characters):"),
    "package": ("awaiting_package", "Send the package name, e.g. <code>com.example.myapp</code>:"),
    "version": ("awaiting_version", "Send the version like <code>1.2.3</code> or <code>1.2.3 12</code>:"),
    "theme": ("awaiting_theme", "Send a hex color like <code>#4F46E5</code>:"),
}
SETTERS = {
    "awaiting_name": "set_name", "awaiting_package": "set_package", "awaiting_version": "set_version",
    "awaiting_theme": "set_theme", "awaiting_orientation": "set_orientation",
    "awaiting_permissions": "set_permissions",
}


async def edit_screen(callback: CallbackQuery, text: str, markup=None) -> None:
    """Navigation reuses the SAME message; falls back to a new one only if editing fails."""
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" in str(exc).lower():
            return
        try:
            await callback.message.edit_text(ui_plain(text), reply_markup=markup, parse_mode=None)
        except TelegramAPIError:
            await callback.message.answer(text, reply_markup=markup)
    except TelegramAPIError:
        await callback.message.answer(text, reply_markup=markup)


def ui_plain(text: str) -> str:
    from bot.progress import _plain
    return _plain(text)


_edit = edit_screen


@router.callback_query(F.data.in_({"main_menu", "menu:main"}))
async def cb_main_menu(callback: CallbackQuery, sessions: SessionStore) -> None:
    sessions.get(callback.from_user.id).mode = None
    await _edit(callback, cmds.welcome_text(), menus.main_menu())
    await callback.answer()


@router.callback_query(F.data.in_({"help", "menu:help"}))
async def cb_help(callback: CallbackQuery) -> None:
    await _edit(callback, cmds.help_text(), back_menu())
    await callback.answer()


@router.callback_query(F.data == "menu:codegen")
async def cb_codegen(callback: CallbackQuery, sessions: SessionStore) -> None:
    sessions.get(callback.from_user.id).mode = "awaiting_ai_prompt"
    await _edit(callback, cmds.codegen_text(), menus.codegen_menu())
    await callback.answer()


@router.callback_query(F.data == "menu:apk")
async def cb_apk(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    s.mode = "awaiting_zip_or_html"
    await _edit(callback, cmds.apk_text(s), menus.apk_menu())
    await callback.answer()


@router.callback_query(F.data == "menu:status")
async def cb_status(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await _edit(callback, ui.screen(ui.I_STAT, strings.T_STATUS, strings.D_STATUS_DENIED), menus.with_back())
        await callback.answer()
        return
    await _edit(callback, ui.step_line(1, 1, "Running diagnostics…"))
    await _edit(callback, await cmds.status_text(), menus.status_menu())
    await callback.answer()


@router.callback_query(F.data == "wf:new")
async def cb_new_request(callback: CallbackQuery, sessions: SessionStore) -> None:
    """Explicit user action: clear cached results and start fresh."""
    s = sessions.get(callback.from_user.id)
    workflows.reset(callback.from_user.id)
    s.last_code, s.last_prompt, s.mode = "", "", "awaiting_ai_prompt"
    await callback.message.answer(ui.screen(ui.I_NEW, strings.B_NEW_REQUEST, strings.ASK_PROMPT),
                                  reply_markup=menus.with_back())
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
    await _edit(callback, cmds.apk_text(s), menus.apk_menu())
    await callback.answer()


@router.callback_query(F.data == "ai_code")
async def cb_ai_code(callback: CallbackQuery, sessions: SessionStore) -> None:
    sessions.get(callback.from_user.id).mode = "awaiting_ai_prompt"
    await _edit(callback, cmds.codegen_text(), menus.codegen_menu())
    await callback.answer()


@router.callback_query(F.data == "refine")
async def cb_refine(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_code:
        await callback.answer("Nothing to refine yet.", show_alert=True)
        return
    s.mode = "awaiting_refine"
    await callback.message.answer(ui.screen(ui.I_FAST, strings.B_REFINE, strings.ASK_REFINE))
    await callback.answer()


@router.callback_query(F.data == "regen")
async def cb_regen(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_prompt:
        await callback.answer("Nothing to regenerate yet.", show_alert=True)
        return
    await callback.answer("Regenerating…")
    await run_ai_generation(callback.message, s.last_prompt, s, user_id=callback.from_user.id, force=True)


@router.callback_query(F.data == "get_file")
async def cb_get_file(callback: CallbackQuery, sessions: SessionStore) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_code:
        await callback.answer("No generated code in this session.", show_alert=True)
        return
    ext = guess_extension(s.last_code)
    name = "index.html" if ext == "html" else f"generated.{ext}"
    await callback.message.answer_document(BufferedInputFile(s.last_code.encode(), filename=name), caption="Your file")
    await callback.answer()


@router.callback_query(F.data == "build_last_code")
async def cb_build_last_code(callback: CallbackQuery, sessions: SessionStore, healer: SelfHealer) -> None:
    s = sessions.get(callback.from_user.id)
    if not s.last_code:
        await callback.answer("No generated code in this session.", show_alert=True)
        return
    await callback.answer("Starting APK build...")
    await build_from_html(callback.message, s, s.last_code, healer, callback.from_user.id)


@router.callback_query(F.data == "self_heal")
async def cb_self_heal(callback: CallbackQuery) -> None:
    if not is_admin(callback.from_user.id):
        await callback.answer("Admin only.", show_alert=True)
        return
    await callback.answer()
    await callback.message.answer(await cmds.status_text(), reply_markup=menus.status_menu())


@router.message(F.text)
async def handle_text(message: Message, sessions: SessionStore, healer: SelfHealer) -> None:
    s = sessions.get(message.from_user.id)
    mode = s.mode
    text = (message.text or "").strip()

    if text.startswith("/"):
        await message.answer(strings.UNKNOWN_COMMAND, reply_markup=back_menu())
    elif mode in SETTERS:
        err = getattr(s, SETTERS[mode])(text)
        if err:
            await message.answer(f"{ui.I_ERR} {html.escape(err, quote=False)}\nTry again, or /menu to cancel.")
        else:
            s.mode = None
            await message.answer(f"{ui.I_OK} Saved\n" + settings_text(s), reply_markup=settings_menu(s))
    elif mode == "awaiting_zip_or_html":
        low = text.lower()
        if "<html" in low or "<!doctype html" in low or "<div" in low or "<body" in low:
            s.mode = None
            s.last_code = text
            await build_from_html(message, s, text, healer, message.from_user.id)
        else:
            await send_with_animation(
                message.bot, message,
                ui.screen(ui.I_WARN, strings.T_APK, "Upload a ZIP with index.html,\nor paste full HTML."),
                reply_markup=back_menu())
    elif mode == "awaiting_ai_prompt":
        s.mode = None
        await run_ai_generation(message, text, s, user_id=message.from_user.id)
    elif mode == "awaiting_refine":
        s.mode = None
        await run_ai_generation(message, text, s, refine=True, user_id=message.from_user.id)
    else:
        await send_with_animation(message.bot, message, cmds.welcome_text(), reply_markup=menus.main_menu())
