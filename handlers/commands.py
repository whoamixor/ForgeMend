from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

from utils.ui import main_menu, send_with_animation

router = Router()

WELCOME_TEXT = (
    "✨ Welcome to App Builder Bot ✨\n\n"
    "I can help you:\n"
    "• Convert HTML projects into Android APK\n"
    "• Generate production-ready code with AI\n"
    "• Diagnose and fix issues automatically\n\n"
    "Choose an option below to get started 👇"
)

HELP_TEXT = (
    "ℹ️ <b>How to Use App Builder Bot</b>\n\n"
    "• <code>/start</code> — Open the main menu\n"
    "• <code>/build &lt;AppName&gt;</code> — Start an APK build flow\n"
    "• <code>/ai &lt;prompt&gt;</code> — Generate code with multi-provider AI\n"
    "• Send a <code>.zip</code> file containing <code>index.html</code> to package an app"
)


@router.message(CommandStart())
async def cmd_start(message: Message, user_sessions: dict) -> None:
    user_sessions[message.from_user.id] = {
        "mode": None,
        "app_name": "MyProApp",
        "last_code": "",
    }
    await send_with_animation(message.bot, message, WELCOME_TEXT, reply_markup=main_menu())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await send_with_animation(message.bot, message, HELP_TEXT, reply_markup=main_menu())


@router.message(Command("build"))
async def cmd_build(message: Message, user_sessions: dict) -> None:
    parts = (message.text or "").split(maxsplit=1)
    session = user_sessions.setdefault(
        message.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
    )
    if len(parts) > 1 and parts[1].strip():
        clean_name = "".join(ch for ch in parts[1].strip() if ch.isalnum()) or "MyProApp"
        session["app_name"] = clean_name
        session["mode"] = "awaiting_zip"
        await send_with_animation(
            message.bot,
            message,
            f"📦 App name set to <code>{clean_name}</code>. Please upload a <code>.zip</code> archive with <code>index.html</code>.",
        )
    else:
        session["mode"] = "awaiting_app_name"
        await send_with_animation(
            message.bot,
            message,
            "📝 Enter your desired app name (alphanumeric, e.g., <code>SmartCalc</code>):",
        )


@router.message(Command("ai"))
async def cmd_ai(message: Message, user_sessions: dict) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        session = user_sessions.setdefault(
            message.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
        )
        session["mode"] = "awaiting_ai_prompt"
        await send_with_animation(
            message.bot,
            message,
            "🤖 Describe the HTML, CSS/JS, or Python code you want to generate:",
        )
        return

    from handlers.callbacks import run_ai_generation

    await run_ai_generation(message, parts[1].strip(), user_sessions)
