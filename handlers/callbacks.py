import asyncio
import html
from aiogram import F, Router
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from handlers.commands import HELP_TEXT, WELCOME_TEXT
from services.ai_service import generate_code
from services.apk_builder import ApkBuilderService
from services.quality_validator import validate_html_content, wrap_html_in_zip
from services.self_healer import SelfHealer
from utils.formatters import format_code_block
from utils.ui import back_menu, build_actions_menu, main_menu, send_with_animation

router = Router()


async def run_ai_generation(message: Message, prompt: str, user_sessions: dict) -> None:
    await message.bot.send_chat_action(chat_id=message.chat.id, action="typing")
    await asyncio.sleep(0.3)
    status = await message.answer("⚡ Generating code via AI fallback chain...")

    code = await generate_code(prompt)
    session = user_sessions.setdefault(
        message.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
    )
    session["last_code"] = code

    is_html = "<html" in code.lower() or "<!doctype html" in code.lower()
    formatted = format_code_block(code)

    if len(formatted) > 3900:
        ext = "html" if is_html else "py"
        doc = BufferedInputFile(code.encode("utf-8"), filename=f"generated.{ext}")
        await status.delete()
        await message.answer_document(
            doc,
            caption="✅ Code generated.",
            reply_markup=build_actions_menu(show_build=is_html),
        )
    else:
        await status.edit_text(formatted, reply_markup=build_actions_menu(show_build=is_html))


async def trigger_html_build(
    message: Message,
    app_name: str,
    html_code: str,
    healer: SelfHealer,
) -> None:
    validation = validate_html_content(html_code)
    if not validation.valid:
        err_text = "\n".join(f"• {html.escape(e)}" for e in validation.errors)
        await message.answer(f"❌ <b>Quality Gate Failed</b>\n{err_text}", reply_markup=back_menu())
        return

    status = await message.answer(
        f"⚙️ Preparing <code>{html.escape(app_name)}</code> APK build..."
    )
    zip_bytes = wrap_html_in_zip(html_code)
    builder = ApkBuilderService()

    try:
        await builder.upload_input_zip(zip_bytes, app_name)
        await builder.trigger_workflow(app_name=app_name)
    except Exception as exc:
        await healer.report_and_heal(exc, context=f"trigger_html_build:{app_name}")
        raise

    await status.edit_text(
        f"🚀 Workflow dispatched for <b>{html.escape(app_name)}</b>.\n"
        "Waiting for GitHub Actions build to complete..."
    )

    run = await builder.wait_for_latest_run()
    conclusion = run.get("conclusion")
    run_id = run.get("id")
    html_url = run.get("html_url", "")

    if conclusion == "success" and run_id:
        artifact_url = await builder.get_artifact_download_url(int(run_id))
        link_line = (
            f"\n📦 Artifact API URL: <code>{html.escape(artifact_url)}</code>"
            if artifact_url
            else ""
        )
        await status.edit_text(
            f"✅ <b>APK Build Succeeded</b> for <b>{html.escape(app_name)}</b>!\n"
            f"🔗 Run: <a href='{html.escape(html_url)}'>View Workflow Run</a>{link_line}",
            reply_markup=back_menu(),
        )
    else:
        await status.edit_text(
            f"❌ APK build finished with status: <code>{html.escape(str(conclusion))}</code>.\n"
            f"<a href='{html.escape(html_url)}'>Inspect Build Logs</a>",
            reply_markup=back_menu(),
        )


@router.callback_query(F.data == "main_menu")
async def cb_main_menu(callback: CallbackQuery) -> None:
    await callback.message.edit_text(WELCOME_TEXT, reply_markup=main_menu())
    await callback.answer()


@router.callback_query(F.data == "help")
async def cb_help(callback: CallbackQuery) -> None:
    await callback.message.edit_text(HELP_TEXT, reply_markup=back_menu())
    await callback.answer()


@router.callback_query(F.data == "build_apk")
async def cb_build_apk(callback: CallbackQuery, user_sessions: dict) -> None:
    session = user_sessions.setdefault(
        callback.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
    )
    session["mode"] = "awaiting_app_name"
    await callback.message.edit_text(
        "📱 Enter the app name (e.g., <code>MyWebApp</code>), then upload a <code>.zip</code> file or paste HTML:",
        reply_markup=back_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "ai_code")
async def cb_ai_code(callback: CallbackQuery, user_sessions: dict) -> None:
    session = user_sessions.setdefault(
        callback.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
    )
    session["mode"] = "awaiting_ai_prompt"
    await callback.message.edit_text(
        "🤖 Send a prompt describing the code you want to generate:",
        reply_markup=back_menu(),
    )
    await callback.answer()


@router.callback_query(F.data == "build_last_code")
async def cb_build_last_code(
    callback: CallbackQuery, user_sessions: dict, healer: SelfHealer
) -> None:
    session = user_sessions.get(callback.from_user.id, {})
    code = session.get("last_code", "")
    app_name = session.get("app_name", "MyProApp")
    if not code:
        await callback.answer("No generated code found in session.", show_alert=True)
        return
    await callback.answer("Starting APK build...")
    await trigger_html_build(callback.message, app_name, code, healer)


@router.callback_query(F.data == "self_heal")
async def cb_self_heal(callback: CallbackQuery, healer: SelfHealer) -> None:
    await callback.answer("Running self-heal diagnostic...")
    await healer.report_and_heal(
        RuntimeError("Manual self-heal diagnostic check triggered."),
        context=f"user_id={callback.from_user.id}",
    )
    await callback.message.edit_text(
        "🩺 Diagnostic report sent to admin and logged.",
        reply_markup=back_menu(),
    )


@router.message(F.text)
async def handle_text_modes(
    message: Message, user_sessions: dict, healer: SelfHealer
) -> None:
    session = user_sessions.setdefault(
        message.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
    )
    mode = session.get("mode")
    text = (message.text or "").strip()

    if mode == "awaiting_app_name":
        clean_name = "".join(ch for ch in text if ch.isalnum()) or "MyProApp"
        session["app_name"] = clean_name
        session["mode"] = "awaiting_zip_or_html"
        await send_with_animation(
            message.bot,
            message,
            f"✅ App name set to <code>{html.escape(clean_name)}</code>.\n"
            "Now upload a <code>.zip</code> project containing <code>index.html</code> or paste HTML code.",
            reply_markup=back_menu(),
        )
    elif mode == "awaiting_zip_or_html":
        if "<html" in text.lower() or "<!doctype html" in text.lower() or "<div" in text.lower():
            session["mode"] = None
            session["last_code"] = text
            await trigger_html_build(message, session["app_name"], text, healer)
        else:
            await send_with_animation(
                message.bot,
                message,
                "Please upload a <code>.zip</code> file with <code>index.html</code> or send valid HTML markup.",
                reply_markup=back_menu(),
            )
    elif mode == "awaiting_ai_prompt":
        session["mode"] = None
        await run_ai_generation(message, text, user_sessions)
    else:
        await send_with_animation(
            message.bot,
            message,
            "Choose an action from the menu below:",
            reply_markup=main_menu(),
        )
