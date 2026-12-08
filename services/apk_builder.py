"""GitHub Actions APK build client (upload zip, dispatch, track the run, fetch the APK)."""
import asyncio
import base64
import io
import logging
import time
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from config import normalize_repo, settings
from utils.env import auth_headers, clean_secret

logger = logging.getLogger(__name__)

MAX_TELEGRAM_FILE = 49 * 1024 * 1024


class GitHubError(RuntimeError):
    """``str(e)`` is user-safe and contains a hint on how to fix it."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def hint_for(status: int, action: str, detail: str = "") -> str:
    detail = f" GitHub said: {detail[:200]}" if detail else ""
    hints = {
        401: "GITHUB_TOKEN is invalid or expired. Create a new token and send it with /setkey GITHUB_TOKEN <token>.",
        403: "GITHUB_TOKEN lacks permission or is rate limited. Use a classic token with 'repo' + 'workflow' "
             "scopes, or a fine-grained token with Contents, Actions and Workflows write access to the repo.",
        404: "Repository or workflow not found. Check GITHUB_REPO is exactly owner/repo, that "
             "GITHUB_WORKFLOW_FILE exists on the branch, and that the token can access the repo.",
        422: "GitHub rejected the request. The workflow on the branch probably lacks workflow_dispatch or one of "
             "the inputs the bot sends (build_id, app_name, zip_path...). Paste the latest build-apk.yml into the repo.",
    }
    return f"{action} failed (HTTP {status}). {hints.get(status, 'Unexpected GitHub response.')}{detail}"


@dataclass
class BuildOptions:
    app_name: str
    package: str
    version_name: str = "1.0.0"
    version_code: int = 1
    orientation: str = "auto"
    theme_color: str = "#4F46E5"
    permissions: tuple = ()


@dataclass
class BuildResult:
    run: dict
    build_id: str
    success: bool
    failed_step: str | None = None


def new_build_id() -> str:
    return uuid.uuid4().hex[:10]


class ApkBuilderService:
    def __init__(self, token=None, repo=None, workflow_file=None, ref=None, input_branch=None) -> None:
        self.token = clean_secret(token) if token is not None else settings.github_token
        self.repo = normalize_repo(repo) if repo is not None else settings.github_repo
        self.workflow_file = workflow_file or settings.github_workflow_file
        self.ref = ref or settings.github_ref
        self.input_branch = input_branch or settings.github_input_branch
        self.base_url = f"https://api.github.com/repos/{self.repo}"

    @property
    def configured(self) -> bool:
        return bool(self.token and self.repo)

    def _ensure(self) -> None:
        if not self.configured:
            raise GitHubError("APK builds are not configured: set GITHUB_TOKEN and GITHUB_REPO (owner/repo) "
                              "with /setkey (admin) or in Railway variables.")

    def _headers(self) -> dict:
        try:
            return auth_headers(self.token, Accept="application/vnd.github+json", **{"X-GitHub-Api-Version": "2022-11-28"})
        except ValueError:
            raise GitHubError("GITHUB_TOKEN is empty or invalid. Send /setkey GITHUB_TOKEN <token> to the bot.") from None

    async def _request(self, client, method: str, path: str, action: str, ok=(200, 201, 204), **kw):
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        try:
            resp = await client.request(method, url, headers=self._headers(), **kw)
        except httpx.TimeoutException:
            raise GitHubError(f"{action} failed: GitHub did not respond in time. Try again.")
        except httpx.HTTPError as exc:
            raise GitHubError(f"{action} failed: network error ({type(exc).__name__}).")
        if resp.status_code not in ok:
            detail = ""
            try:
                detail = resp.json().get("message", "")
            except Exception:
                pass
            logger.error("GitHub %s %s -> %s %s", method, path, resp.status_code, detail)
            raise GitHubError(hint_for(resp.status_code, action, detail), resp.status_code)
        return resp

    # ---- diagnostics -------------------------------------------------
    async def diagnose(self) -> list[tuple[bool, str]]:
        """Checks for /status: [(ok, message)]."""
        if not self.configured:
            return [(False, "GITHUB_TOKEN / GITHUB_REPO not configured")]
        out: list[tuple[bool, str]] = []
        async with httpx.AsyncClient(timeout=20.0) as c:
            for label, path in (
                ("Repository " + self.repo, ""),
                ("Workflow " + self.workflow_file, f"/actions/workflows/{self.workflow_file}"),
            ):
                try:
                    r = await self._request(c, "GET", path, label)
                    if path == "":
                        perms = r.json().get("permissions") or {}
                        out.append((True, f"{label} reachable (push={perms.get('push', '?')})"))
                    else:
                        out.append((r.json().get("state") == "active", f"{label} state={r.json().get('state')}"))
                except GitHubError as exc:
                    out.append((False, str(exc)))
        return out

    # ---- upload / dispatch ----------------------------------------------
    async def _ensure_input_branch(self, client) -> None:
        try:
            await self._request(client, "GET", f"/git/ref/heads/{self.input_branch}", "Check input branch")
            return
        except GitHubError as exc:
            if exc.status != 404:
                raise
        base = await self._request(client, "GET", f"/git/ref/heads/{self.ref}", f"Read branch {self.ref}")
        sha = base.json()["object"]["sha"]
        await self._request(
            client, "POST", "/git/refs", "Create input branch",
            json={"ref": f"refs/heads/{self.input_branch}", "sha": sha},
        )

    @staticmethod
    def zip_path(build_id: str) -> str:
        return f"inputs/{build_id}.zip"

    async def upload_input_zip(self, zip_bytes: bytes, build_id: str, app_name: str) -> str:
        """Upload to a dedicated branch so the deploy branch (and Railway) is not touched."""
        self._ensure()
        path = self.zip_path(build_id)
        async with httpx.AsyncClient(timeout=120.0) as c:
            await self._ensure_input_branch(c)
            await self._request(
                c, "PUT", f"/contents/{path}", "Upload project zip",
                json={
                    "message": f"Input for build {build_id} ({app_name})",
                    "content": base64.b64encode(zip_bytes).decode(),
                    "branch": self.input_branch,
                },
            )
        return path

    async def dispatch(self, build_id: str, opts: BuildOptions) -> None:
        self._ensure()
        inputs = {
            "build_id": build_id,
            "app_name": opts.app_name,
            "zip_path": self.zip_path(build_id),
            "zip_ref": self.input_branch,
            "package_name": opts.package,
            "version_name": opts.version_name,
            "version_code": str(opts.version_code),
            "orientation": opts.orientation,
            "theme_color": opts.theme_color,
            "permissions": ",".join(sorted(opts.permissions)),
        }
        async with httpx.AsyncClient(timeout=30.0) as c:
            await self._request(
                c, "POST", f"/actions/workflows/{self.workflow_file}/dispatches", "Start workflow",
                json={"ref": self.ref, "inputs": inputs},
            )

    # ---- run tracking ------------------------------------------------------
    async def find_run(self, client, build_id: str, wait: int = 120) -> dict:
        deadline = time.monotonic() + wait
        while True:
            resp = await self._request(
                client, "GET", f"/actions/workflows/{self.workflow_file}/runs", "List workflow runs",
                params={"event": "workflow_dispatch", "per_page": 30},
            )
            for run in resp.json().get("workflow_runs", []):
                if build_id in (run.get("display_title") or "") or build_id in (run.get("name") or ""):
                    return run
            if time.monotonic() > deadline:
                raise GitHubError(
                    "The workflow was dispatched but no matching run appeared. The workflow on GitHub may be "
                    "an old version without 'run-name' using build_id; paste the latest build-apk.yml."
                )
            await asyncio.sleep(4)

    async def wait_for_build(
        self, build_id: str, timeout_seconds: int = 1500, poll_interval: int = 8,
        on_update: Callable[[str], Awaitable[None]] | None = None,
    ) -> BuildResult:
        self._ensure()
        async with httpx.AsyncClient(timeout=30.0) as c:
            run = await self.find_run(c, build_id)
            deadline = time.monotonic() + timeout_seconds
            while run.get("status") != "completed":
                if time.monotonic() > deadline:
                    raise GitHubError(f"The build did not finish within {timeout_seconds // 60} minutes. See {run.get('html_url')}")
                if on_update:
                    await on_update(run.get("status", "queued"))
                await asyncio.sleep(poll_interval)
                r = await self._request(c, "GET", f"/actions/runs/{run['id']}", "Check run status")
                run = r.json()
            ok = run.get("conclusion") == "success"
            failed = None if ok else await self._failed_step(c, run["id"])
            return BuildResult(run=run, build_id=build_id, success=ok, failed_step=failed)

    async def _failed_step(self, client, run_id: int) -> str | None:
        try:
            r = await self._request(client, "GET", f"/actions/runs/{run_id}/jobs", "Read jobs")
            for job in r.json().get("jobs", []):
                for step in job.get("steps", []):
                    if step.get("conclusion") == "failure":
                        return step.get("name")
        except GitHubError:
            pass
        return None

    # ---- results -----------------------------------------------------------
    async def fetch_apk(self, run_id: int, build_id: str) -> tuple[str, bytes] | None:
        """Download this build's artifact and return (filename, apk bytes), or None."""
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0), follow_redirects=True) as c:
            r = await self._request(c, "GET", f"/actions/runs/{run_id}/artifacts", "List artifacts")
            wanted = f"apk-{build_id}"
            art = next((a for a in r.json().get("artifacts", []) if a.get("name") == wanted and not a.get("expired")), None)
            if not art:
                return None
            if art.get("size_in_bytes", 0) > 100 * 1024 * 1024:
                return None
            dl = await self._request(c, "GET", art["archive_download_url"], "Download artifact")
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".apk"):
                    return name.split("/")[-1], zf.read(name)
        return None

    async def release_url(self, build_id: str) -> str | None:
        async with httpx.AsyncClient(timeout=20.0) as c:
            try:
                r = await self._request(c, "GET", f"/releases/tags/apk-{build_id}", "Read release")
                return r.json().get("html_url")
            except GitHubError:
                return None

    async def cleanup_input(self, build_id: str) -> None:
        """Best effort: remove the uploaded zip from the input branch."""
        path = self.zip_path(build_id)
        try:
            async with httpx.AsyncClient(timeout=30.0) as c:
                r = await self._request(c, "GET", f"/contents/{path}", "Read zip", params={"ref": self.input_branch})
                await self._request(
                    c, "DELETE", f"/contents/{path}", "Delete zip",
                    json={"message": f"Cleanup build {build_id}", "sha": r.json()["sha"], "branch": self.input_branch},
                )
        except Exception as exc:
            logger.info("cleanup of %s skipped: %s", path, exc)
