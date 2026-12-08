import asyncio
import base64
import io
import logging
import time
import zipfile
from typing import Awaitable, Callable, Optional

import httpx

from config import settings
from services.build_options import BuildOptions
from utils.env import normalize_repo

logger = logging.getLogger(__name__)
_TRANSPORT: Optional[httpx.AsyncBaseTransport] = None  # injected by tests


class BuildConfigError(RuntimeError):
    """GitHub integration is missing or mis-configured. Message is user-safe."""


class BuildFailed(RuntimeError):
    def __init__(self, message: str, run: Optional[dict] = None, failed_step: Optional[str] = None):
        super().__init__(message)
        self.run = run or {}
        self.failed_step = failed_step


def friendly_github_error(exc: Exception) -> str:
    """Translate a GitHub API failure into an actionable user message."""
    if isinstance(exc, BuildConfigError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        s = exc.response.status_code
        try:
            detail = exc.response.json().get("message", "")
        except Exception:
            detail = ""
        hints = {
            401: "GITHUB_TOKEN was rejected (expired or wrong). Create a new token and update it in Railway.",
            403: "GITHUB_TOKEN lacks permission. It needs <b>Contents: write</b> and <b>Actions: write</b> "
                 "on the repository (or classic scope <code>repo</code> + <code>workflow</code>).",
            404: "GitHub can't find the repository, workflow file or branch. Check GITHUB_REPO "
                 "(<code>owner/repo</code>), GITHUB_REF and that <code>.github/workflows/build-apk.yml</code> "
                 "exists on that branch; also confirm the token can access the repo.",
            422: "GitHub rejected the workflow dispatch. The workflow file on the branch is probably out of "
                 "date (missing inputs) or has no <code>workflow_dispatch</code> trigger.",
        }
        base = hints.get(s, f"GitHub API returned HTTP {s}.")
        return f"{base}" + (f" <i>({detail[:120]})</i>" if detail and s not in hints else "")
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return "Couldn't reach GitHub (network timeout). Try again in a moment."
    if isinstance(exc, TimeoutError):
        return "The build is taking longer than expected. Check the workflow run on GitHub."
    return "Unexpected error while talking to GitHub. The admin has been notified."


class ApkBuilderService:
    def __init__(self, github_token=None, github_repo=None, workflow_file=None, ref=None) -> None:
        self.token = github_token or settings.github_token
        raw_repo = github_repo or settings.github_repo
        self.repo, repo_err = normalize_repo(raw_repo)
        self.workflow_file = workflow_file or settings.github_workflow_file
        self.ref = ref or settings.github_ref
        if not self.token:
            raise BuildConfigError("APK builds aren't configured: <code>GITHUB_TOKEN</code> is missing or a placeholder.")
        if not self.repo:
            raise BuildConfigError(f"APK builds aren't configured: {repo_err}")
        self.base_url = f"https://api.github.com/repos/{self.repo}"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _client(self, timeout: float = 30.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=timeout, headers=self._headers(), transport=_TRANSPORT)

    async def check_access(self) -> list[tuple[bool, str]]:
        """Diagnostics for /status: repo, branch and workflow reachable."""
        results: list[tuple[bool, str]] = []
        async with self._client(20) as c:
            for label, url, params in (
                (f"repository {self.repo}", self.base_url, None),
                (f"branch {self.ref}", f"{self.base_url}/branches/{self.ref}", None),
                (f"workflow {self.workflow_file}", f"{self.base_url}/actions/workflows/{self.workflow_file}", None),
            ):
                try:
                    r = await c.get(url, params=params)
                    if r.status_code == 200:
                        results.append((True, f"{label} OK"))
                    else:
                        results.append((False, f"{label}: HTTP {r.status_code}"))
                        if label.startswith("repository"):
                            break
                except httpx.HTTPError as e:
                    results.append((False, f"{label}: {type(e).__name__}"))
                    break
        return results

    async def upload_input_zip(self, zip_bytes: bytes, build_id: str, app_name: str = "") -> str:
        """Commit the zip to builds/<build_id>.zip (unique per build, no cross-user races)."""
        path = f"builds/{build_id}.zip"
        payload = {
            "message": f"Add build input {build_id} {app_name}".strip(),
            "content": base64.b64encode(zip_bytes).decode("ascii"),
            "branch": self.ref,
        }
        async with self._client(90) as c:
            r = await c.put(f"{self.base_url}/contents/{path}", json=payload)
            r.raise_for_status()
        return path

    async def delete_input_zip(self, path: str) -> None:
        """Best-effort cleanup of builds/<id>.zip."""
        try:
            async with self._client() as c:
                g = await c.get(f"{self.base_url}/contents/{path}", params={"ref": self.ref})
                if g.status_code != 200:
                    return
                await c.request("DELETE", f"{self.base_url}/contents/{path}", json={
                    "message": f"Cleanup {path}", "sha": g.json()["sha"], "branch": self.ref})
        except Exception:
            logger.warning("Could not delete %s", path, exc_info=True)

    async def trigger_workflow(self, options: BuildOptions, build_id: str, zip_path: str) -> None:
        url = f"{self.base_url}/actions/workflows/{self.workflow_file}/dispatches"
        async with self._client() as c:
            r = await c.post(url, json={"ref": self.ref, "inputs": options.workflow_inputs(build_id, zip_path)})
            r.raise_for_status()

    async def find_run(self, build_id: str) -> Optional[dict]:
        """The workflow sets run-name to 'Build APK <build_id>', so we match exactly."""
        async with self._client() as c:
            r = await c.get(f"{self.base_url}/actions/workflows/{self.workflow_file}/runs",
                            params={"event": "workflow_dispatch", "per_page": 20})
            r.raise_for_status()
            for run in r.json().get("workflow_runs", []):
                if build_id in (run.get("display_title") or run.get("name") or ""):
                    return run
        return None

    async def get_run(self, run_id: int) -> dict:
        async with self._client() as c:
            r = await c.get(f"{self.base_url}/actions/runs/{run_id}")
            r.raise_for_status()
            return r.json()

    async def get_steps(self, run_id: int) -> list[dict]:
        async with self._client() as c:
            r = await c.get(f"{self.base_url}/actions/runs/{run_id}/jobs")
            r.raise_for_status()
            jobs = r.json().get("jobs", [])
            return jobs[0].get("steps", []) if jobs else []

    async def wait_for_run(
        self,
        build_id: str,
        on_update: Optional[Callable[[dict, list[dict]], Awaitable[None]]] = None,
        timeout_seconds: int = 1200,
        poll_interval: float = 6.0,
        discover_timeout: int = 90,
    ) -> dict:
        """Wait for this build's run to finish. Calls on_update(run, steps) each poll."""
        started = time.monotonic()
        run = None
        while run is None:
            if time.monotonic() - started > discover_timeout:
                raise TimeoutError("GitHub did not start the workflow run (is Actions enabled on the repo?).")
            await asyncio.sleep(min(poll_interval, 4))
            run = await self.find_run(build_id)
        while True:
            run = await self.get_run(int(run["id"]))
            steps: list[dict] = []
            try:
                steps = await self.get_steps(int(run["id"]))
            except httpx.HTTPError:
                pass
            if on_update:
                await on_update(run, steps)
            if run.get("status") == "completed":
                return run
            if time.monotonic() - started > timeout_seconds:
                raise TimeoutError("GitHub Actions APK build timed out.")
            await asyncio.sleep(poll_interval)

    @staticmethod
    def failed_step(steps: list[dict]) -> Optional[str]:
        for s in steps:
            if s.get("conclusion") == "failure":
                return s.get("name")
        return None

    async def download_apk(self, run_id: int, max_bytes: int = 49 * 1024 * 1024) -> Optional[tuple[str, bytes]]:
        """Fetch the APK from the run artifact. None when too large for Telegram or missing."""
        async with self._client(120) as c:
            r = await c.get(f"{self.base_url}/actions/runs/{run_id}/artifacts")
            r.raise_for_status()
            arts = [a for a in r.json().get("artifacts", []) if not a.get("expired")]
            art = next((a for a in arts if a.get("name") == "app-debug"), arts[0] if arts else None)
            if not art:
                return None
            if art.get("size_in_bytes", 0) > max_bytes + 4 * 1024 * 1024:
                return None
            # GitHub redirects to a signed URL on another host; httpx drops the auth header there.
            dl = await c.get(art["archive_download_url"], follow_redirects=True)
            dl.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(dl.content)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".apk"):
                    data = zf.read(name)
                    return (name.rsplit("/", 1)[-1], data) if len(data) <= max_bytes else None
        return None

    async def get_release_url(self, build_id: str) -> Optional[str]:
        try:
            async with self._client() as c:
                r = await c.get(f"{self.base_url}/releases/tags/apk-{build_id}")
                if r.status_code == 200:
                    return r.json().get("html_url")
        except httpx.HTTPError:
            pass
        return None
