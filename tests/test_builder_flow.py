import io
import json
import zipfile

import httpx
import pytest

from services import apk_builder as ab


def make(handler, monkeypatch):
    real = httpx.AsyncClient
    monkeypatch.setattr(ab.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return ab.ApkBuilderService(token="t", repo="o/r", workflow_file="build-apk.yml", ref="main", input_branch="apk-inputs")


async def test_full_flow(monkeypatch):
    seen = {}
    apk_zip = io.BytesIO()
    with zipfile.ZipFile(apk_zip, "w") as z:
        z.writestr("app-1.0.apk", b"APK")

    def handler(req):
        p = req.url.path
        if p.endswith("/git/ref/heads/apk-inputs"):
            return httpx.Response(404, json={"message": "Not Found"})
        if p.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc"}})
        if p.endswith("/git/refs"):
            return httpx.Response(201, json={})
        if req.method == "PUT" and "/contents/inputs/" in p:
            return httpx.Response(201, json={})
        if p.endswith("/dispatches"):
            seen["inputs"] = json.loads(req.content)["inputs"]
            return httpx.Response(204)
        if p.endswith("/workflows/build-apk.yml/runs"):
            bid = seen["inputs"]["build_id"]
            return httpx.Response(200, json={"workflow_runs": [
                {"id": 1, "display_title": "Build APK other", "status": "completed"},
                {"id": 2, "display_title": f"Build APK {bid} (X)", "status": "completed", "conclusion": "success", "html_url": "u"}]})
        if p.endswith("/runs/2/artifacts"):
            bid = seen["inputs"]["build_id"]
            return httpx.Response(200, json={"artifacts": [
                {"name": "apk-wrong", "archive_download_url": "https://x/no"},
                {"name": f"apk-{bid}", "archive_download_url": "https://api.github.com/dl", "size_in_bytes": 3}]})
        if p == "/dl":
            return httpx.Response(200, content=apk_zip.getvalue())
        return httpx.Response(500)

    b = make(handler, monkeypatch)
    bid = ab.new_build_id()
    await b.upload_input_zip(b"zip", bid, "X")
    await b.dispatch(bid, ab.BuildOptions("X", "com.a.b", permissions=("camera", "vibration")))
    assert seen["inputs"]["permissions"] == "camera,vibration" and seen["inputs"]["zip_path"] == f"inputs/{bid}.zip"
    res = await b.wait_for_build(bid, poll_interval=0)
    assert res.success and res.run["id"] == 2
    assert await b.fetch_apk(2, bid) == ("app-1.0.apk", b"APK")


@pytest.mark.parametrize("code", [401, 403, 404, 422])
async def test_dispatch_errors_have_hints(code, monkeypatch):
    b = make(lambda r: httpx.Response(code, json={"message": "nope"}), monkeypatch)
    with pytest.raises(ab.GitHubError) as e:
        await b.dispatch("abc", ab.BuildOptions("X", "com.a.b"))
    assert f"HTTP {code}" in str(e.value) and e.value.status == code


async def test_not_configured():
    b = ab.ApkBuilderService(token="", repo="")
    b.token = b.repo = None
    with pytest.raises(ab.GitHubError, match="not configured"):
        await b.dispatch("x", ab.BuildOptions("X", "com.a.b"))


async def test_missing_run(monkeypatch):
    b = make(lambda r: httpx.Response(200, json={"workflow_runs": []}), monkeypatch)
    async def fast(*a): return None
    monkeypatch.setattr(ab.asyncio, "sleep", fast)
    async with httpx.AsyncClient() as c:
        with pytest.raises(ab.GitHubError, match="no matching run"):
            await b.find_run(c, "zzz", wait=0)
