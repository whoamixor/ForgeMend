"""Shared AI-generation and APK-build flows used by commands, callbacks and uploads."""
import html
import logging

from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import settings
from services.ai_service import DEBUG_SYSTEM_PROMPT, AIError, ask, extract_code, is_complete_html
from services.apk_builder import (
    MAX_TELEGRAM_FILE,
    ApkBuilderService,
    BuildOptions,
    GitHubError,
    new_build_id,
)
from services.quality_validator import (
    validate_html_content,
    validate_zip_archive,
    wrap_html_in_zip,
)
from utils.formatters import (
    format_code_block,
    guess_extension,
    is_debug_request,
    looks_like_html,
    render_markdown,
)
from utils.progress import Progress
from utils.session import Session
from utils.ui import back_menu, build_actions_menu

logger = logging.getLogger(__name__)


async def run_ai_generation(message: Message, prompt: str, session: Session, refine: bool = False) -> None:
    """Generate code (or a Cause/Fix debugging answer) and show it with action buttons."""
    prompt = prompt.strip()
    if not prompt:
        await message.answer("Please describe what you want to generate.", reply_markup=back_menu())
        return
    if refine and session.last_code:
        full_prompt = (
            f"Here is the current code:\n```\n{session.last_code}\n```\n"
            f"Apply this change and return the complete updated code:\n{prompt}"
        )
        session.last_prompt = f"{session.last_prompt}\n(refined: {prompt})"
    else:
        full_prompt = prompt
        session.last_prompt = prompt

    debug = is_debug_request(prompt) and not refine
    progress = await Progress(
        message, "Debugging" if debug else "Generating code",
        ["Contacting AI providers", "Writing response", "Formatting"], interval=2.0,
    ).start()
    try:
        progress.step(0)
        if debug:
            result = await ask(full_prompt, DEBUG_SYSTEM_PROMPT, 2048)
        else:
            result = await ask(full_prompt)
        progress.step(2)
    except AIError as exc:
        await progress.finish(f"⚠️ <b>AI unavailable</b>\n{html.escape(str(exc))}", back_menu())
        return

    if debug:
        text = result.text
        blocks = extract_code(text)
        session.last_code = blocks if "```" in text else session.last_code
        rendered = render_markdown(text)
        footer = f"\n\n<i>via {html.escape(result.provider)}</i>"
        if len(rendered) + len(footer) <= 3900:
            await progress.finish(rendered + footer, build_actions_menu(False))
        else:
            await progress.delete()
            await message.answer_document(
                BufferedInputFile(text.encode(), filename="answer.md"),
                caption="Answer is long, attached as a file.", reply_markup=build_actions_menu(False),
            )
        return

    code = extract_code(result.text)
    if not is_complete_html(code):
        await progress.finish("⚠️ <b>The generated page was cut off</b> (no closing tags).\n<b>Fix:</b> ask for something "
                              "smaller, or tap Regenerate.", build_actions_menu(False))
        return
    session.last_code = code
    is_html = looks_like_html(code)
    ext = guess_extension(code)
    note = "Responsive, animated and mobile-ready. " if is_html else ""
    footer = f"\n\n✅ {note}<i>via {html.escape(result.provider)}</i>"
    formatted = format_code_block(code, ext)
    if len(formatted) + len(footer) > 3900:
        await progress.delete()
        await message.answer_document(
            BufferedInputFile(code.encode(), filename=f"generated.{ext}"),
            caption=f"✅ Code generated ({len(code):,} chars). {note}Via {result.provider}.",
            reply_markup=build_actions_menu(is_html),
        )
    else:
        await progress.finish(formatted + footer, build_actions_menu(is_html))


BUILD_STEPS = ["Validate project", "Upload to GitHub", "Start build", "Build APK on GitHub Actions", "Deliver APK"]


def _options(session: Session) -> BuildOptions:
    return BuildOptions(
        app_name=session.app_name, package=session.effective_package,
        version_name=session.version_name, version_code=session.version_code,
        orientation=session.orientation, theme_color=session.theme_color,
        permissions=tuple(sorted(session.permissions)),
    )


def _summary(session: Session) -> str:
    return (f"<b>{html.escape(session.app_name)}</b> · <code>{html.escape(session.effective_package)}</code> · "
            f"v{html.escape(session.version_name)} ({session.version_code})")


async def start_build(message: Message, session: Session, zip_bytes: bytes, healer) -> None:
    builder = ApkBuilderService()
    if not builder.configured:
        await message.answer(
            "⚠️ APK builds are not configured. The admin must set <code>GITHUB_TOKEN</code> and "
            "<code>GITHUB_REPO</code> (owner/repo) on Railway.", reply_markup=back_menu())
        return
    if session.building:
        await message.answer("⏳ A build for you is already running. Please wait for it to finish.")
        return

    session.building = True
    build_id = new_build_id()
    progress = await Progress(message, f"Building {session.app_name}", BUILD_STEPS, interval=2.5).start()
    try:
        progress.step(0)
        validation = validate_zip_archive(zip_bytes)
        if not validation.valid:
            errs = "\n".join(f"• {html.escape(e)}" for e in validation.errors)
            await progress.finish(f"❌ <b>Quality gate failed</b>\n<b>Cause and fix:</b>\n{errs}", back_menu())
            return
        notes = "".join(f"\nℹ️ {html.escape(w)}" for w in validation.warnings if "viewport" not in w)
        progress.step(1)
        await builder.upload_input_zip(zip_bytes, build_id, session.app_name)
        progress.step(2)
        await builder.dispatch(build_id, _options(session))
        progress.step(3, "queued")

        async def on_update(status: str) -> None:
            progress.set_detail(status.replace("_", " "))

        result = await builder.wait_for_build(build_id, settings.build_timeout_seconds, on_update=on_update)
        run_url = result.run.get("html_url", "")
        if not result.success:
            step = f"\n<b>Failed step:</b> <code>{html.escape(result.failed_step)}</code>" if result.failed_step else ""
            await progress.finish(
                f"❌ <b>Build failed</b> ({html.escape(str(result.run.get('conclusion')))})\n"
                f"<b>Cause:</b> the GitHub Actions job did not succeed.{step}\n"
                f"<b>Fix:</b> open the logs, fix the reported step, then rebuild.",
                _links([("🔎 Build logs", run_url)]),
            )
            return

        progress.step(4)
        release = await builder.release_url(build_id)
        links = _links([("📦 Release page", release), ("🔎 Workflow run", run_url)])
        apk = None
        try:
            apk = await builder.fetch_apk(int(result.run["id"]), build_id)
        except GitHubError as exc:
            logger.warning("artifact fetch failed: %s", exc)
        caption = f"✅ <b>APK ready</b>\n{_summary(session)}{notes}"
        if apk and len(apk[1]) <= MAX_TELEGRAM_FILE:
            await progress.delete()
            await message.answer_document(BufferedInputFile(apk[1], filename=apk[0]), caption=caption, reply_markup=links)
        else:
            await progress.finish(
                caption + "\n\nThe APK is too large or unavailable to send here; download it from the release page.", links)
        await builder.cleanup_input(build_id)
    except GitHubError as exc:
        logger.error("build %s failed: %s", build_id, exc)
        await progress.finish(
            f"❌ <b>Build could not run</b>\n<b>Cause / Fix:</b> {html.escape(str(exc))}", back_menu())
        await healer.report_and_heal(exc, context=f"build:{build_id}", diagnose=False)
    except Exception as exc:
        await progress.finish("❌ <b>Unexpected error during the build.</b> The admin has been notified.", back_menu())
        await healer.report_and_heal(exc, context=f"build:{build_id}")
    finally:
        session.building = False


def _links(pairs) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=t, url=u)] for t, u in pairs if u]
    rows.append([InlineKeyboardButton(text="⬅️ Main Menu", callback_data="main_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def build_from_html(message: Message, session: Session, html_code: str, healer) -> None:
    check = validate_html_content(html_code)
    if not check.valid:
        errs = "\n".join(f"• {html.escape(e)}" for e in check.errors)
        await message.answer(f"❌ <b>Quality gate failed</b>\n<b>Cause:</b>\n{errs}", reply_markup=back_menu())
        return
    await start_build(message, session, wrap_html_in_zip(html_code), healer)
