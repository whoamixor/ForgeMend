import html
import time

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from bot import menus, strings, ui
from config import is_admin, settings
from handlers.flows import run_ai_generation
from services import config_store
from services.ai_service import PROVIDERS, check_providers
from services.apk_builder import ApkBuilderService
from utils.formatters import format_duration
from utils.session import SessionStore
from utils.ui import (
    back_menu,
    send_with_animation,
    settings_menu,
    settings_text,
)

router = Router()
STARTED = time.monotonic()

def welcome_text() -> str:
    return (f"🚀 <b>{strings.APP_NAME}</b> — {strings.TAGLINE}\n{ui.SEP}\n{strings.PICK_ACTION}")


def help_text() -> str:
    return ui.screen(ui.I_HELP, strings.T_HELP, strings.D_HELP)


def codegen_text() -> str:
    return ui.screen(ui.I_FAST, strings.T_CODEGEN, strings.D_CODEGEN)


def apk_text(s) -> str:
    name = ui.escape_html(s.app_name)
    return ui.screen(ui.I_PKG, strings.T_APK, f"<code>{name}</code> · <code>{ui.escape_html(s.effective_package)}</code>\n"
                     + strings.D_APK)


WELCOME_TEXT = welcome_text()
HELP_TEXT = help_text()


def _setting_reply(session, err, ok_msg: str) -> str:
    return f"{ui.I_ERR} {html.escape(err, quote=False)}" if err else f"{ui.I_OK} {ok_msg}"


@router.message(CommandStart())
async def cmd_start(message: Message, sessions: SessionStore) -> None:
    sessions.reset(message.from_user.id)
    await send_with_animation(message.bot, message, welcome_text(), reply_markup=menus.main_menu())


@router.message(Command("menu"))
async def cmd_menu(message: Message, sessions: SessionStore) -> None:
    sessions.get(message.from_user.id).mode = None
    await send_with_animation(message.bot, message, welcome_text(), reply_markup=menus.main_menu())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await send_with_animation(message.bot, message, help_text(), reply_markup=back_menu())


@router.message(Command("settings"))
async def cmd_settings(message: Message, sessions: SessionStore) -> None:
    s = sessions.get(message.from_user.id)
    await message.answer(settings_text(s), reply_markup=settings_menu(s))


@router.message(Command("build"))
async def cmd_build(message: Message, command: CommandObject, sessions: SessionStore) -> None:
    s = sessions.get(message.from_user.id)
    if command.args and command.args.strip():
        err = s.set_name(command.args)
        if err:
            await message.answer(f"{ui.I_ERR} {html.escape(err, quote=False)}")
            return
    s.mode = "awaiting_zip_or_html"
    await send_with_animation(message.bot, message, apk_text(s), reply_markup=menus.apk_menu())


@router.message(Command("ai"))
async def cmd_ai(message: Message, command: CommandObject, sessions: SessionStore) -> None:
    s = sessions.get(message.from_user.id)
    if not command.args or not command.args.strip():
        s.mode = "awaiting_ai_prompt"
        await send_with_animation(message.bot, message,
                                  ui.screen(ui.I_FAST, strings.T_CODEGEN, strings.ASK_PROMPT),
                                  reply_markup=menus.codegen_menu())
        return
    s.mode = None
    await run_ai_generation(message, command.args, s, user_id=message.from_user.id)


def _simple_setter(name: str, method: str, label: str, usage: str):
    @router.message(Command(name))
    async def handler(message: Message, command: CommandObject, sessions: SessionStore) -> None:
        s = sessions.get(message.from_user.id)
        if not command.args or not command.args.strip():
            s.mode = f"awaiting_{name}"
            await message.answer(usage)
            return
        s.mode = None
        err = getattr(s, method)(command.args)
        await message.answer(_setting_reply(s, err, label(s)), reply_markup=back_menu())
    handler.__name__ = f"cmd_{name}"
    return handler


_simple_setter("name", "set_name", lambda s: f"App name: <code>{html.escape(s.app_name)}</code>",
               "Send the app name (max 30 characters):")
_simple_setter("package", "set_package", lambda s: f"Package: <code>{html.escape(s.package)}</code>",
               "Send the package name, e.g. <code>com.example.myapp</code>:")
_simple_setter("version", "set_version",
               lambda s: f"Version: <code>{html.escape(s.version_name)}</code> (code {s.version_code})",
               "Send the version like <code>1.2.3</code> or <code>1.2.3 12</code> (name and code):")
_simple_setter("theme", "set_theme", lambda s: f"Theme color: <code>{s.theme_color}</code>",
               "Send a hex color like <code>#4F46E5</code>:")
_simple_setter("orientation", "set_orientation", lambda s: f"Orientation: <code>{s.orientation}</code>",
               "Send: auto, portrait or landscape:")
_simple_setter("permissions", "set_permissions",
               lambda s: "Permissions: <code>" + (html.escape(", ".join(sorted(s.permissions))) or "none") + "</code>",
               "Send permissions separated by commas: camera, microphone, location, vibration, notification (or none):")


async def status_text() -> str:
    def mark(ok): return ui.I_OK if ok else ui.I_ERR

    lines = [f"Uptime: <code>{format_duration(time.monotonic() - STARTED)}</code>",
             f"{mark(settings.bot_token)} BOT_TOKEN · {mark(settings.github_token)} GITHUB_TOKEN"]
    checks = {c["name"]: c for c in await check_providers()}
    for p in PROVIDERS:
        c = checks.get(p["name"])
        name = html.escape(p["name"], quote=False)
        if c is None:
            lines.append(f"{ui.I_WARN} {name}: no key ({p['key_env']})")
        elif c["status"] == "ok":
            lines.append(f"{ui.I_OK} {name}: working ({c['ms']} ms)")
        elif c["status"] == "limited":
            lines.append(f"{ui.I_WARN} {name}: {html.escape(c['detail'], quote=False)}")
        else:
            lines.append(f"{ui.I_ERR} {name}: {html.escape(c['detail'], quote=False)}")
    for ok, text in await ApkBuilderService().diagnose():
        lines.append(f"{mark(ok)} {html.escape(text, quote=False)}")
    lines.append(f"{ui.I_OK if config_store.is_durable() else ui.I_WARN} Config store: "
                 f"{'durable' if config_store.is_durable() else 'ephemeral (resets on redeploy)'}")
    for w in settings.warnings:
        lines.append(f"{ui.I_WARN} {html.escape(w, quote=False)}")
    return ui.screen(ui.I_STAT, strings.T_STATUS, "\n".join(lines))


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    if not is_admin(message.from_user.id):
        await message.answer(ui.screen(ui.I_ERR, strings.T_STATUS, "This command is for the bot admin only."),
                             reply_markup=back_menu())
        return
    wait = await message.answer(ui.step_line(1, 1, "Running diagnostics…"))
    for chunk in ui.chunk_html(await status_text())[:1]:
        await wait.edit_text(chunk, reply_markup=menus.status_menu())
