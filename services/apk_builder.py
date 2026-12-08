import asyncio
import base64
import logging
from typing import Optional
import httpx
from config import settings

logger = logging.getLogger(__name__)


class ApkBuilderService:
    def __init__(
        self,
        github_token: Optional[str] = None,
        github_repo: Optional[str] = None,
        workflow_file: Optional[str] = None,
        ref: Optional[str] = None,
    ) -> None:
        self.token = github_token or settings.github_token
        self.repo = github_repo or settings.github_repo
        self.workflow_file = workflow_file or settings.github_workflow_file
        self.ref = ref or settings.github_ref
        self.base_url = f"https://api.github.com/repos/{self.repo}"

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    async def upload_input_zip(self, zip_bytes: bytes, app_name: str) -> None:
        path = "input.zip"
        encoded = base64.b64encode(zip_bytes).decode("utf-8")
        async with httpx.AsyncClient(timeout=60.0) as client:
            sha: Optional[str] = None
            get_resp = await client.get(
                f"{self.base_url}/contents/{path}",
                headers=self._headers(),
                params={"ref": self.ref},
            )
            if get_resp.status_code == 200:
                sha = get_resp.json().get("sha")

            payload: dict[str, object] = {
                "message": f"Upload input.zip for {app_name}",
                "content": encoded,
                "branch": self.ref,
            }
            if sha:
                payload["sha"] = sha

            put_resp = await client.put(
                f"{self.base_url}/contents/{path}",
                headers=self._headers(),
                json=payload,
            )
            put_resp.raise_for_status()

    async def trigger_workflow(self, app_name: str) -> None:
        async with httpx.AsyncClient(timeout=30.0) as client:
            url = f"{self.base_url}/actions/workflows/{self.workflow_file}/dispatches"
            resp = await client.post(
                url,
                headers=self._headers(),
                json={"ref": self.ref, "inputs": {"app_name": app_name}},
            )
            resp.raise_for_status()

    async def wait_for_latest_run(self, timeout_seconds: int = 360, poll_interval: int = 10) -> dict:
        await asyncio.sleep(5)
        elapsed = 0
        async with httpx.AsyncClient(timeout=30.0) as client:
            while elapsed < timeout_seconds:
                runs_resp = await client.get(
                    f"{self.base_url}/actions/workflows/{self.workflow_file}/runs",
                    headers=self._headers(),
                    params={"per_page": 1},
                )
                runs_resp.raise_for_status()
                runs = runs_resp.json().get("workflow_runs", [])
                if runs:
                    run = runs[0]
                    if run.get("status") == "completed":
                        return run
                await asyncio.sleep(poll_interval)
                elapsed += poll_interval
        raise TimeoutError("GitHub Actions APK build timed out.")

    async def get_artifact_download_url(self, run_id: int, artifact_name: str = "app-debug") -> Optional[str]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{self.base_url}/actions/runs/{run_id}/artifacts",
                headers=self._headers(),
            )
            resp.raise_for_status()
            artifacts = resp.json().get("artifacts", [])
            for art in artifacts:
                if art.get("name") == artifact_name and not art.get("expired"):
                    return art.get("archive_download_url")
            return artifacts[0].get("archive_download_url") if artifacts else None
