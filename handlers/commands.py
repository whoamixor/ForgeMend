import html

from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from config import settings
from handlers.session import get_session
from services import ai_service
from services.apk_builder import ApkBuilderService, BuildConfigError
from services.build_options import OptionError, validate_package, validate_version
from utils.ui import back_menu, main_menu, send_with_animation, settings_menu, settings_text

router = Router()

WELCOME_TEXT = (
    "✨ <b>Welcome to ForgeMend</b>\n\n"
    "📱 Turn HTML projects into Android APKs\n"
    "🤖 Generate and debug code with AI\n"
    "⚙️ Control name, package, version, orientation and permissions\n\n"
    "Pick an option, or just describe what you want to build 👇"
)

HELP_TEXT = (
    "ℹ️ <b>How to use ForgeMend</b>\n\n"
    "<b>Code</b>\n"
    "• Send any message, or <code>/ai &lt;prompt&gt;</code>, to generate HTML, CSS, JS or Python\n"
    "• Paste an error or say “fix …” and I'll explain the cause and give the fix\n\n"
    "<b>APK</b>\n"
    "• <code>/build [name]</code> — start a build, then send a <code>.zip</code> (with index.html) or paste HTML\n"
    "• <code>/settings</code> — view options · <code>/package com.you.app</code> · "
    "<code>/version 1.2.0 [code]</code> · <code>/theme #0f172a</code>\n"
    "• Add <code>icon.png</code> (1024px) to the zip root for a custom launcher icon\n\n"
    "<b>Admin</b>: <code>/status</code> checks AI keys and GitHub access."
)


@router.message(CommandStart())
async def cmd_start(message: Message, user_sessions: dict) -> None:
    user_sessions.pop(message.from_user.id, None)
    get_session(user_sessions, message.from_user.id)
    await send_with_animation(message.bot, message, WELCOME_TEXT, reply_markup=main_menu())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await send_with_animation(message.bot, message, HELP_TEXT, reply_markup=main_menu())


@router.message(Command("build"))
async def cmd_build(message: Message, command: CommandObject, user_sessions: dict) -> None:
    session = get_session(user_sessions, message.from_user.id)
    name = (command.args or "").strip()
    if name:
        try:
            session["options"].set_name(name)
        except OptionError as e:
            await message.answer(f"⚠️ {e}")
            return
        session["mode"] = "awaiting_zip_or_html"
        await send_with_animation(message.bot, message, settings_text(session["options"], "📦 <b>Ready to build</b>"),
                                  reply_markup=settings_menu(session["options"]))
    else:
        session["mode"] = "awaiting_app_name"
        await send_with_animation(
            message.bot, message,
            "📝 What should the app be called? (letters, digits, spaces; up to 30 characters)",
            reply_markup=back_menu())


@router.message(Command("settings"))
async def cmd_settings(message: Message, user_sessions: dict) -> None:
    opts = get_session(user_sessions, message.from_user.id)["options"]
    await message.answer(settings_text(opts), reply_markup=settings_menu(opts))


@router.message(Command("name"))
async def cmd_name(message: Message, command: CommandObject, user_sessions: dict) -> None:
    opts = get_session(user_sessions, message.from_user.id)["options"]
    try:
        opts.set_name(command.args or "")
    except OptionError as e:
        await message.answer(f"⚠️ {e}")
        return
    await message.answer(settings_text(opts), reply_markup=settings_menu(opts))


@router.message(Command("package"))
async def cmd_package(message: Message, command: CommandObject, user_sessions: dict) -> None:
    opts = get_session(user_sessions, message.from_user.id)["options"]
    try:
        opts.package_name = validate_package(command.args or "")
    except OptionError as e:
        await message.answer(f"⚠️ {e}")
        return
    await message.answer(settings_text(opts), reply_markup=settings_menu(opts))


@router.message(Command("version"))
async def cmd_version(message: Message, command: CommandObject, user_sessions: dict) -> None:
    opts = get_session(user_sessions, message.from_user.id)["options"]
    parts = (command.args or "").split()
    try:
        if not 1 <= len(parts) <= 2:
            raise OptionError("Usage: <code>/version 1.2.0 [versionCode]</code>")
        opts.version_name, opts.version_code = validate_version(parts[0], parts[1] if len(parts) > 1 else None)
    except OptionError as e:
        await message.answer(f"⚠️ {e}")
        return
    await message.answer(settings_text(opts), reply_markup=settings_menu(opts))


@router.message(Command("theme"))
async def cmd_theme(message: Message, command: CommandObject, user_sessions: dict) -> None:
    from services.build_options import COLOR_RE
    opts = get_session(user_sessions, message.from_user.id)["options"]
    color = (command.args or "").strip()
    if not COLOR_RE.fullmatch(color):
        await message.answer("⚠️ Usage: <code>/theme #0f172a</code> (6-digit hex color)")
        return
    opts.theme_color = color.lower()
    await message.answer(settings_text(opts), reply_markup=settings_menu(opts))


@router.message(Command("ai"))
async def cmd_ai(message: Message, command: CommandObject, user_sessions: dict, healer) -> None:
    prompt = (command.args or "").strip()
    if not prompt:
        get_session(user_sessions, message.from_user.id)["mode"] = "awaiting_ai_prompt"
        await send_with_animation(
            message.bot, message,
            "🤖 Describe the HTML, CSS/JS or Python you want, or paste code with its error:",
            reply_markup=back_menu())
        return
    from handlers.ai_flow import run_ai_generation
    await run_ai_generation(message, prompt, user_sessions, message.from_user.id, healer)


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    if not settings.admin_chat_id or message.from_user.id != settings.admin_chat_id:
        await message.answer("This command is for the bot admin.")
        return
    provs = ai_service.configured_providers()
    lines = ["🩺 <b>System status</b>", "", "<b>AI providers</b>"]
    lines += [f"✅ {p['name']} · {html.escape(p['models'][0])}" for p in provs] or ["❌ none configured (placeholders like <code>...</code> are ignored)"]
    lines += ["", "<b>GitHub APK builds</b>"]
    try:
        builder = ApkBuilderService()
        for ok, text in await builder.check_access():
            lines.append(f"{'✅' if ok else '❌'} {html.escape(text)}")
    except BuildConfigError as e:
        lines.append(f"❌ {e}")
    await message.answer("\n".join(lines))
