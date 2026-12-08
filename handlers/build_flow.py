"""APK build orchestration shared by paste-HTML, ZIP upload and 'build last code'."""
import html
import logging
import time

from aiogram.types import BufferedInputFile, Message

from services.apk_builder import ApkBuilderService, BuildConfigError, friendly_github_error
from services.build_options import BuildOptions, new_build_id
from services.self_healer import SelfHealer
from utils.ui import StageProgress, back_menu, fmt_elapsed, retry_menu, safe_edit

logger = logging.getLogger(__name__)

STAGES = ["Validate project", "Upload source", "Start cloud build", "Compile Android app", "Collect APK"]

# Map GitHub workflow step names to a stage index and troubleshooting advice.
_STEP_STAGE = {"Validate inputs": 2, "Prepare web files": 3, "Quality gate (HTML)": 3}
_ADVICE = {
    "Validate inputs": "The build inputs were rejected. Check the app name, package and version.",
    "Prepare web files": "The zip couldn't be unpacked. Make sure it has <code>index.html</code>, no symlinks, and is under 250 MB.",
    "Create Capacitor project": "Dependency install failed. This is usually temporary on GitHub's side; try again.",
    "Configure Android (manifest, version, orientation)": "Android configuration failed; the package name or version may be invalid.",
    "Build APK": "Gradle failed. Open the logs below and look for the first <code>error:</code> line "
                 "(often a bad icon file or an unsupported package name).",
}


async def run_build(message: Message, options: BuildOptions, zip_bytes: bytes, healer: SelfHealer) -> None:
    status = await message.answer("⏳ Starting build…")
    progress = StageProgress(
        status, f"🔨 Building {html.escape(options.app_name)}", STAGES, subtitle=options.summary())
    await progress.update(0, "Checking files", force=True)

    try:
        builder = ApkBuilderService()
    except BuildConfigError as exc:
        await safe_edit(status, f"⚠️ <b>Can't build yet</b>\n{exc}\n\nThe admin must set GITHUB_TOKEN and GITHUB_REPO.",
                        reply_markup=back_menu())
        return

    build_id = new_build_id()
    zip_path = None
    try:
        await progress.update(1, "Uploading project to GitHub", force=True)
        zip_path = await builder.upload_input_zip(zip_bytes, build_id, options.app_name)
        await progress.update(2, "Dispatching workflow", force=True)
        await builder.trigger_workflow(options, build_id, zip_path)
        await progress.update(2, "Waiting for a runner", force=True)

        async def on_update(run: dict, steps: list[dict]) -> None:
            current = next((s for s in steps if s.get("status") == "in_progress"), None)
            if current:
                name = current.get("name", "")
                idx = _STEP_STAGE.get(name, 3 if name not in ("Name the APK", "Upload APK artifact", "Publish release") else 4)
                await progress.update(idx, name)
            elif run.get("status") == "queued":
                await progress.update(2, "Queued on GitHub…")
            else:
                await progress.update(None, None)

        run = await builder.wait_for_run(build_id, on_update=on_update)
        run_url = run.get("html_url", "")
        conclusion = run.get("conclusion")

        if conclusion != "success":
            steps = []
            try:
                steps = await builder.get_steps(int(run["id"]))
            except Exception:
                pass
            failed = builder.failed_step(steps)
            advice = _ADVICE.get(failed or "", "Open the logs for details.")
            where = f" at step <b>{html.escape(failed)}</b>" if failed else f" ({html.escape(str(conclusion))})"
            await safe_edit(
                status,
                f"❌ <b>Build failed</b>{where} after {fmt_elapsed(time.monotonic() - progress.started)}\n\n"
                f"💡 {advice}\n\n<a href='{html.escape(run_url)}'>Open build logs</a>",
                reply_markup=retry_menu("build_last_code"),
                disable_web_page_preview=True,
            )
            return

        await progress.update(4, "Downloading APK", force=True)
        apk = None
        try:
            apk = await builder.download_apk(int(run["id"]))
        except Exception:
            logger.warning("APK download failed", exc_info=True)
        release_url = await builder.get_release_url(build_id)

        links = [f"🔗 <a href='{html.escape(run_url)}'>Build run</a>"]
        if release_url:
            links.append(f"📦 <a href='{html.escape(release_url)}'>Release download</a>")
        caption = (
            f"✅ <b>{html.escape(options.app_name)}</b> is ready\n{options.summary()}\n\n"
            "Install: open the file on Android and allow “install unknown apps” when asked.\n"
            + "  ·  ".join(links)
        )
        if apk:
            await progress.finish(f"✅ <b>Build complete</b> in {fmt_elapsed(time.monotonic() - progress.started)}",
                                  reply_markup=back_menu())
            await message.answer_document(BufferedInputFile(apk[1], filename=apk[0]), caption=caption)
        else:
            note = ("The APK was too large to send here, so use the download link."
                    if release_url else "I couldn't fetch the APK file automatically; open the build run and download the <b>app-debug</b> artifact.")
            await progress.finish(f"✅ <b>Build complete</b>\n{options.summary()}\n\n{note}\n" + "  ·  ".join(links),
                                  reply_markup=back_menu())
    except Exception as exc:
        logger.error("Build %s failed: %s", build_id, exc, exc_info=True)
        await healer.report_and_heal(exc, context=f"apk_build:{options.app_name}:{build_id}", use_ai=False)
        await safe_edit(
            status,
            f"❌ <b>Build couldn't complete</b>\n{friendly_github_error(exc)}",
            reply_markup=retry_menu("build_last_code"),
        )
    finally:
        if zip_path:
            await builder.delete_input_zip(zip_path)
