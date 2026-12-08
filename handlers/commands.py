import html
import time

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from config import is_admin, settings
from handlers.flows import run_ai_generation
from services import config_store
from services.ai_service import PROVIDERS, check_providers
from services.apk_builder import ApkBuilderService
from utils.formatters import format_duration
from utils.session import SessionStore
from utils.ui import (
    back_menu,
    main_menu,
    send_with_animation,
    settings_menu,
    settings_text,
)

router = Router()
STARTED = time.monotonic()

WELCOME_TEXT = (
    "✨ <b>Welcome to ForgeMend</b> ✨\n\n"
    "• Turn an HTML project (or a ZIP) into an Android APK\n"
    "• Generate responsive, animated web UIs with AI\n"
    "• Paste an error and get a <b>Cause</b> and <b>Fix</b>\n\n"
    "Pick an option below 👇"
)

HELP_TEXT = (
    "ℹ️ <b>Commands</b>\n\n"
    "/start — main menu\n"
    "/ai &lt;prompt&gt; — generate code, or paste an error to debug it\n"
    "/build [name] — build an APK from a ZIP or pasted HTML\n"
    "/settings — show app settings\n"
    "/name · /package · /version · /theme · /orientation · /permissions\n"
    "/status — diagnostics (admin only)\n"
    "/keys · /setkey NAME value · /delkey NAME — manage keys (admin only)\n"
    "/myid — show your Telegram id\n\n"
    "ZIP rules: <code>index.html</code> in the root; optional <code>icon.png</code> and "
    "<code>splash.png</code> in the root; max 20 MB."
)


def _setting_reply(session, err, ok_msg: str) -> str:
    return f"❌ {html.escape(err)}" if err else f"✅ {ok_msg}"


@router.message(CommandStart())
async def cmd_start(message: Message, sessions: SessionStore) -> None:
    sessions.reset(message.from_user.id)
    await send_with_animation(message.bot, message, WELCOME_TEXT,
                              reply_markup=main_menu(is_admin(message.from_user.id)))


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await send_with_animation(message.bot, message, HELP_TEXT, reply_markup=back_menu())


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
            await message.answer(f"❌ {html.escape(err)}")
            return
    s.mode = "awaiting_zip_or_html"
    await send_with_animation(
        message.bot, message,
        f"📦 Building <code>{html.escape(s.app_name)}</code> (<code>{html.escape(s.effective_package)}</code>).\n"
        "Upload a <code>.zip</code> with <code>index.html</code> in its root, or paste HTML. "
        "Change options first with /settings.",
        reply_markup=back_menu(),
    )


@router.message(Command("ai"))
async def cmd_ai(message: Message, command: CommandObject, sessions: SessionStore) -> None:
    s = sessions.get(message.from_user.id)
    if not command.args or not command.args.strip():
        s.mode = "awaiting_ai_prompt"
        await send_with_animation(message.bot, message,
                                  "🤖 Describe the web page or code to generate — or paste an error to debug:")
        return
    s.mode = None
    await run_ai_generation(message, command.args, s)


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
               "✏️ Send the app name (max 30 characters):")
_simple_setter("package", "set_package", lambda s: f"Package: <code>{html.escape(s.package)}</code>",
               "📦 Send the package name, e.g. <code>com.example.myapp</code>:")
_simple_setter("version", "set_version",
               lambda s: f"Version: <code>{html.escape(s.version_name)}</code> (code {s.version_code})",
               "🔢 Send the version like <code>1.2.3</code> or <code>1.2.3 12</code> (name and code):")
_simple_setter("theme", "set_theme", lambda s: f"Theme color: <code>{s.theme_color}</code>",
               "🎨 Send a hex color like <code>#4F46E5</code>:")
_simple_setter("orientation", "set_orientation", lambda s: f"Orientation: <code>{s.orientation}</code>",
               "📐 Send: auto, portrait or landscape:")
_simple_setter("permissions", "set_permissions",
               lambda s: "Permissions: <code>" + (html.escape(", ".join(sorted(s.permissions))) or "none") + "</code>",
               "🔐 Send permissions separated by commas: camera, microphone, location, vibration, notification (or none):")


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    if not is_admin(message.from_user.id):
        await message.answer("⛔ This command is for the bot admin only.")
        return
    wait = await message.answer("🩺 Running diagnostics...")

    def mark(ok): return "✅" if ok else "❌"
    lines = ["🩺 <b>Status</b>", f"Uptime: <code>{format_duration(time.monotonic() - STARTED)}</code>",
             f"Mode: <code>{'webhook' if settings.webhook_url else 'long polling'}</code>", "",
             "<b>Config</b>",
             f"{mark(settings.bot_token)} BOT_TOKEN",
             f"{mark(settings.admin_chat_id is not None)} ADMIN_CHAT_ID",
             f"{mark(settings.github_token)} GITHUB_TOKEN",
             f"{mark(settings.github_repo)} GITHUB_REPO <code>{html.escape(settings.github_repo or settings.github_repo_raw or 'unset')}</code>",
             "", "<b>AI providers</b>"]
    checks = {c["name"]: c for c in await check_providers()}
    for p in PROVIDERS:
        c = checks.get(p["name"])
        if c is None:
            lines.append(f"⬜ {html.escape(p['name'])}: no key ({p['key_env']})")
        elif c["status"] == "ok":
            lines.append(f"✅ {html.escape(p['name'])}: working ({c['ms']} ms)")
        elif c["status"] == "limited":
            lines.append(f"🟡 {html.escape(p['name'])}: {html.escape(c['detail'])}")
        else:
            lines.append(f"❌ {html.escape(p['name'])}: {html.escape(c['detail'])}")
    if not checks:
        lines.append("⚠️ No AI key configured. Use /setkey GROQ_API_KEY &lt;key&gt;.")
    lines += ["", "<b>GitHub</b>"]
    for ok, text in await ApkBuilderService().diagnose():
        lines.append(f"{mark(ok)} {html.escape(text)}")
    lines += ["", "<b>Config store</b>",
              f"{'✅ durable (volume)' if config_store.is_durable() else '⚠️ ephemeral (resets on redeploy)'}: "
              f"<code>{html.escape(str(config_store.store_path()))}</code>"]
    for w in settings.warnings:
        lines.append(f"⚠️ {html.escape(w)}")
    await wait.edit_text("\n".join(lines), reply_markup=back_menu())
