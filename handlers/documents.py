import html
from aiogram import F, Router
from aiogram.types import Message

from services.apk_builder import ApkBuilderService
from services.quality_validator import validate_zip_archive
from services.self_healer import SelfHealer
from utils.ui import back_menu

router = Router()


@router.message(F.document)
async def handle_document_upload(
    message: Message, user_sessions: dict, healer: SelfHealer
) -> None:
    doc = message.document
    if not doc or not (doc.file_name or "").lower().endswith(".zip"):
        await message.answer(
            "Please upload a <code>.zip</code> archive containing an <code>index.html</code> entry point.",
            reply_markup=back_menu(),
        )
        return

    session = user_sessions.setdefault(
        message.from_user.id, {"mode": None, "app_name": "MyProApp", "last_code": ""}
    )
    app_name = session.get("app_name", "MyProApp")

    status = await message.answer("📥 Downloading and validating ZIP archive...")
    file_info = await message.bot.get_file(doc.file_id)
    downloaded = await message.bot.download_file(file_info.file_path)
    zip_bytes = downloaded.read() if downloaded else b""

    validation = validate_zip_archive(zip_bytes)
    if not validation.valid:
        errors_html = "\n".join(f"• {html.escape(err)}" for err in validation.errors)
        await status.edit_text(
            f"❌ <b>ZIP Validation Failed</b>\n{errors_html}",
            reply_markup=back_menu(),
        )
        return

    builder = ApkBuilderService()
    try:
        await builder.upload_input_zip(zip_bytes, app_name)
        await builder.trigger_workflow(app_name=app_name)
    except Exception as exc:
        await healer.report_and_heal(exc, context=f"doc_upload_zip:{app_name}")
        raise

    await status.edit_text(
        f"🚀 Build triggered for <b>{html.escape(app_name)}</b>. Waiting for GitHub Actions..."
    )
    run = await builder.wait_for_latest_run()
    conclusion = run.get("conclusion")
    run_id = run.get("id")
    html_url = run.get("html_url", "")

    if conclusion == "success" and run_id:
        artifact_url = await builder.get_artifact_download_url(int(run_id))
        extra = (
            f"\n📦 Artifact API URL: <code>{html.escape(artifact_url)}</code>"
            if artifact_url
            else ""
        )
        await status.edit_text(
            f"✅ <b>APK Build Succeeded</b> for <b>{html.escape(app_name)}</b>!\n"
            f"🔗 Run: <a href='{html.escape(html_url)}'>View Workflow Run</a>{extra}",
            reply_markup=back_menu(),
        )
    else:
        await status.edit_text(
            f"❌ Build ended with status <code>{html.escape(str(conclusion))}</code>.\n"
            f"<a href='{html.escape(html_url)}'>View Logs</a>",
            reply_markup=back_menu(),
        )
