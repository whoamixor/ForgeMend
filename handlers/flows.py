"""Shared AI-generation and APK-build flows used by commands, callbacks and uploads."""
import contextlib
import html
import logging

from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from config import settings
from bot.providers import DEBUG_SYSTEM_PROMPT, ProviderError as AIError, ask, extract_code, system_for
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
from aiogram.exceptions import TelegramAPIError

from bot import menus, strings, ui
from bot.progress import Progress, _plain as plain_text, run_steps
from bot.ui import chunk_html
from bot.workflow import LOCKED, workflows
from utils.session import Session
from utils.ui import back_menu, build_actions_menu

logger = logging.getLogger(__name__)


async def _send_result(message: Message, text: str, markup) -> None:
    """Send the result as chunked messages; the keyboard goes on the last chunk."""
    chunks = chunk_html(text)
    for i, chunk in enumerate(chunks):
        last = i == len(chunks) - 1
        try:
            await message.answer(chunk, reply_markup=markup if last else None)
        except TelegramAPIError:
            await message.answer(plain_text(chunk), reply_markup=markup if last else None, parse_mode=None)


async def run_ai_generation(message: Message, prompt: str, session: Session, refine: bool = False,
                            user_id: int | None = None, force: bool = False) -> None:
    """Generate code (or a Cause/Fix answer): one status message, then the result."""
    prompt = prompt.strip()
    if not prompt:
        await message.answer(ui.screen(ui.I_WARN, strings.T_CODEGEN, strings.ASK_PROMPT), reply_markup=back_menu())
        return
    user_id = user_id or message.from_user.id
    if refine and session.last_code:
        full_prompt = (
            f"Here is the current code:\n```\n{session.last_code}\n```\n"
            f"Apply this change and return the complete updated code:\n{prompt}"
        )
        request = "refine:" + full_prompt
        new_last_prompt = f"{session.last_prompt}\n(refined: {prompt})"
    else:
        full_prompt, request, new_last_prompt = prompt, prompt, prompt
    debug = is_debug_request(prompt) and not refine
    progress = Progress(message)

    async def notice(text: str) -> None:
        await message.answer(f"{ui.I_WARN} {ui.escape_html(text)}")

    async def generate():
        async def validate():
            return None

        async def call():
            if debug:
                return await ask(full_prompt, DEBUG_SYSTEM_PROMPT, 2048, on_notice=notice)
            return await ask(full_prompt, system_for(full_prompt), on_notice=notice)

        _, res = await run_steps(message, [
            (strings.S_VALIDATING, validate), (strings.S_GENERATING, call), (strings.S_POLISHING, None),
        ], progress=progress)
        return res

    try:
        outcome = await workflows.run(user_id, request, generate, force=force)
    except AIError as exc:
        await progress.show(ui.screen(ui.I_ERR, "AI unavailable", ui.escape_html(str(exc))), back_menu(), force=True)
        return
    except RuntimeError as exc:
        if str(exc) != LOCKED:
            raise
        await message.answer(f"{ui.I_WAIT} {strings.BUSY}")
        return

    result = outcome.value
    session.last_prompt = new_last_prompt
    if outcome.cached:
        await message.answer(f"{ui.I_CACHE} {strings.CACHE_HIT}")

    if debug:
        text = result.text
        if "```" in text:
            session.last_code = extract_code(text)
        footer = f"\n\n<i>via {html.escape(result.provider, quote=False)}</i>"
        await _send_result(message, render_markdown(text) + footer, build_actions_menu(False))
        return

    code = extract_code(result.text)
    session.last_code = code
    is_html = looks_like_html(code)
    ext = guess_extension(code)
    footer = f"\n\n<i>via {html.escape(result.provider, quote=False)}</i>"
    formatted = format_code_block(code, ext, max_length=10**7)
    if len(formatted) + len(footer) > 3900:
        await message.answer_document(
            BufferedInputFile(code.encode(), filename=f"generated.{ext}"),
            caption=f"Code ready ({len(code):,} chars) · via {result.provider}",
            reply_markup=build_actions_menu(is_html),
        )
    else:
        await _send_result(message, formatted + footer, build_actions_menu(is_html))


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


async def start_build(message: Message, session: Session, zip_bytes: bytes, healer, user_id: int | None = None) -> None:
    builder = ApkBuilderService()
    if not builder.configured:
        await message.answer(ui.screen(
            ui.I_WARN, strings.T_APK, "Builds are not configured.\nThe admin must set GITHUB_TOKEN and GITHUB_REPO."),
            reply_markup=back_menu())
        return
    user_id = user_id or message.from_user.id
    build_id = new_build_id()
    progress = Progress(message)
    notes = ""
    outcome: dict = {}

    async def work() -> dict:
        nonlocal notes
        total = 3
        await progress.step(1, total, "Validating project…")
        validation = validate_zip_archive(zip_bytes)
        if not validation.valid:
            outcome["errors"] = validation.errors
            return outcome
        notes = "".join(f"\n{ui.escape_html(w)}" for w in validation.warnings if "viewport" not in w)
        await progress.step(2, total, "Building APK on GitHub…")
        await builder.upload_input_zip(zip_bytes, build_id, session.app_name)
        await builder.dispatch(build_id, _options(session))
        result = await builder.wait_for_build(build_id, settings.build_timeout_seconds)
        outcome["run_url"] = result.run.get("html_url", "")
        if not result.success:
            outcome["failed"] = result
            return outcome
        await progress.step(3, total, "Polishing & verifying output…")
        outcome["release"] = await builder.release_url(build_id)
        try:
            outcome["apk"] = await builder.fetch_apk(int(result.run["id"]), build_id)
        except GitHubError as exc:
            logger.warning("artifact fetch failed: %s", exc)
        await progress.done(strings.S_DONE)
        return outcome

    try:
        await workflows.run(user_id, f"build:{build_id}", work, force=True)
    except RuntimeError as exc:
        if str(exc) != LOCKED:
            raise
        await message.answer(f"{ui.I_WAIT} {strings.BUSY}")
        return
    except GitHubError as exc:
        logger.error("build %s failed: %s", build_id, exc)
        await progress.show(ui.screen(ui.I_ERR, "Build could not run", ui.escape_html(str(exc))), back_menu(), force=True)
        await healer.report_and_heal(exc, context=f"build:{build_id}", diagnose=False)
        return
    except Exception as exc:
        await progress.show(ui.screen(ui.I_ERR, "Build failed", strings.GENERIC_ERROR), back_menu(), force=True)
        await healer.report_and_heal(exc, context=f"build:{build_id}")
        return

    if "errors" in outcome:
        errs = "\n".join(ui.escape_html(e) for e in outcome["errors"])
        await progress.show(ui.screen(ui.I_ERR, "Quality gate failed", errs), back_menu(), force=True)
        return
    run_url = outcome.get("run_url", "")
    if "failed" in outcome:
        res = outcome["failed"]
        step = f"\nFailed step: <code>{html.escape(res.failed_step, quote=False)}</code>" if res.failed_step else ""
        await progress.show(
            ui.screen(ui.I_ERR, "Build failed", f"The GitHub Actions job did not succeed.{step}\nOpen the logs, fix the step, rebuild."),
            _links([("Build logs", run_url)]), force=True)
        return

    links = _links([("Release page", outcome.get("release")), ("Workflow run", run_url)])
    apk = outcome.get("apk")
    caption = f"{ui.I_OK} <b>APK ready</b>\n{_summary(session)}{notes}"
    if apk and len(apk[1]) <= MAX_TELEGRAM_FILE:
        await message.answer_document(BufferedInputFile(apk[1], filename=apk[0]), caption=caption, reply_markup=links)
    else:
        await message.answer(caption + "\nDownload it from the release page.", reply_markup=links)
    with contextlib.suppress(Exception):
        await builder.cleanup_input(build_id)


def _links(pairs) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=t, url=u)] for t, u in pairs if u]
    return menus.with_back(rows)


async def build_from_html(message: Message, session: Session, html_code: str, healer, user_id: int | None = None) -> None:
    check = validate_html_content(html_code)
    if not check.valid:
        errs = "\n".join(ui.escape_html(e) for e in check.errors)
        await message.answer(ui.screen(ui.I_ERR, "Quality gate failed", errs), reply_markup=back_menu())
        return
    await start_build(message, session, wrap_html_in_zip(html_code), healer, user_id)
