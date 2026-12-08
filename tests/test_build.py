import asyncio

_real_sleep = asyncio.sleep


async def _nosleep(*_a):
    await _real_sleep(0)

import io
import json
import re
import zipfile
from pathlib import Path

import httpx
import pytest
import yaml

import scripts.configure_android as ca
import scripts.prepare_web as pw
from services import apk_builder
from services.apk_builder import ApkBuilderService, BuildConfigError, friendly_github_error
from services.build_options import BuildOptions, OptionError, default_package, validate_package, validate_version
from services.quality_validator import validate_zip_archive, wrap_html_in_zip
from utils.formatters import markdown_to_telegram_html, split_message
from utils.ui import StageProgress, progress_bar

ROOT = Path(__file__).resolve().parent.parent


def test_package_validation():
    assert validate_package("com.example.app") == "com.example.app"
    for bad in ("app", "com.1abc", "com.example.class", "com..x", "com.exa mple"):
        with pytest.raises(OptionError):
            validate_package(bad)
    assert default_package("My Cool App!") == "com.forgemend.mycoolapp"
    assert default_package("123") == "com.forgemend.app123"


def test_version_and_options():
    assert validate_version("1.2.3") == ("1.2.3", 10203)
    with pytest.raises(OptionError):
        validate_version("v1")
    with pytest.raises(OptionError):
        validate_version("1.0", 0)
    o = BuildOptions(app_name="Smart Calc")
    o.set_name("Other")
    assert o.package_name == "com.forgemend.other"
    o.package_name = "com.me.x"
    o.set_name("Third")
    assert o.package_name == "com.me.x"
    with pytest.raises(OptionError):
        BuildOptions(app_name="bad;name")
    with pytest.raises(OptionError):
        BuildOptions(app_name="x", orientation="sideways")
    inputs = BuildOptions(app_name="A", permissions=["CAMERA", "BOGUS"]).workflow_inputs("abc123def0", "builds/abc123def0.zip")
    assert inputs["permissions"] == "CAMERA" and len(inputs) == 9


def test_manifest_and_gradle_patch():
    manifest = ('<manifest>\n<application>\n<activity android:name=".MainActivity" android:screenOrientation="user">'
                '</activity></application>\n<uses-permission android:name="android.permission.INTERNET" />\n</manifest>')
    out = ca.patch_manifest(manifest, ["CAMERA", "VIBRATE"], "landscape")
    assert out.count("android.permission.INTERNET") == 1
    assert "android.permission.CAMERA" in out and "android.hardware.camera" in out
    assert out.count("screenOrientation") == 1 and 'screenOrientation="landscape"' in out
    assert "screenOrientation" not in ca.patch_manifest(manifest, [], "auto")
    g = ca.patch_gradle('versionCode 1\n versionName "1.0"\n', "2.1.0", "20100")
    assert "versionCode 20100" in g and 'versionName "2.1.0"' in g
    with pytest.raises(SystemExit):
        ca.patch_gradle("nothing", "1", "1")


def test_input_validation_blocks_injection():
    env = dict(APP_NAME='x"; rm -rf /', PACKAGE_NAME="com.a.b")
    with pytest.raises(SystemExit):
        ca.read_inputs(env)
    good = dict(APP_NAME="My App", PACKAGE_NAME="com.a.b", VERSION_NAME="1.0.0", VERSION_CODE="1",
                ORIENTATION="auto", THEME_COLOR="#112233", PERMISSIONS="CAMERA")
    d = ca.read_inputs(good)
    assert ca.capacitor_config(d)["server"]["errorPath"] == "offline.html"


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, c in files.items():
            z.writestr(n, c)
    return buf.getvalue()


def test_prepare_web_flatten_and_offline(tmp_path):
    z = tmp_path / "in.zip"
    z.write_bytes(_zip({"proj/index.html": "<html></html>", "proj/app.js": "1", "__MACOSX/x": "1"}))
    out = tmp_path / "www"
    pw.main(str(z), str(out))
    assert (out / "index.html").exists() and (out / "offline.html").exists() and (out / "app.js").exists()


def test_prepare_web_rejects_traversal(tmp_path):
    z = tmp_path / "bad.zip"
    z.write_bytes(_zip({"../evil.txt": "x", "index.html": "<html>"}))
    with pytest.raises(SystemExit):
        pw.main(str(z), str(tmp_path / "www"))


def test_zip_validation():
    assert validate_zip_archive(wrap_html_in_zip("<html><meta name='viewport'></html>")).valid
    assert not validate_zip_archive(b"").valid
    assert not validate_zip_archive(b"notzip").valid
    assert not validate_zip_archive(_zip({"readme.txt": "x"})).valid
    assert not validate_zip_archive(_zip({"../index.html": "<html>"})).valid


def test_workflow_yaml():
    wf = yaml.safe_load((ROOT / "ci/build-apk.yml").read_text())
    on = wf.get("on") or wf[True]
    inputs = on["workflow_dispatch"]["inputs"]
    sample = BuildOptions(app_name="A").workflow_inputs("abc123def0", "builds/abc123def0.zip")
    assert set(sample) == set(inputs), "bot sends exactly the inputs the workflow declares"
    assert len(inputs) <= 25
    assert wf["permissions"]["contents"] == "write"
    text = (ROOT / "ci/build-apk.yml").read_text()
    # no user input is interpolated inside run: scripts
    for block in re.findall(r"run: \|?\n?(.*?)(?=\n      - |\Z)", text, re.S):
        assert "${{ inputs" not in block
    steps = [s.get("name") for s in wf["jobs"]["build"]["steps"]]
    assert "Build APK" in steps and "Upload APK artifact" in steps
    assert wf["run-name"].endswith("${{ inputs.build_id }}")


def test_formatters_and_progress():
    out = markdown_to_telegram_html("**Cause:** `<x>`\n- one\n```py\nif a<b: pass\n```")
    assert "<b>Cause:</b>" in out and "<code>&lt;x&gt;</code>" in out and "&lt;b:" in out and "• one" in out
    assert all(len(c) <= 4000 for c in split_message("para\n\n" * 3000))
    assert progress_bar(5, 10).startswith("▰▰▰▰▰▱▱▱▱▱ 50%")

    class M: ...
    sp = StageProgress(M(), "T", ["a", "b", "c"])
    sp.index = 1
    txt = sp.render()
    assert "✅ a" in txt and "▫️ c" in txt and "33%" in txt
    assert "❌ b" in sp.render(failed=True)


# --- GitHub service ---------------------------------------------------------
def _service(monkeypatch, handler):
    monkeypatch.setattr(apk_builder, "_TRANSPORT", httpx.MockTransport(handler))
    return ApkBuilderService(github_token="tok", github_repo="https://github.com/o/r.git", ref="main")


def test_builder_config_errors():
    with pytest.raises(BuildConfigError):
        ApkBuilderService(github_token=None, github_repo="o/r")
    with pytest.raises(BuildConfigError) as e:
        ApkBuilderService(github_token="t", github_repo="notarepo")
    assert "owner/repo" in str(e.value)


def test_builder_flow(monkeypatch):
    apk = _zip({"app-debug.apk": b"APK" * 10})
    seen = {}

    def handler(req: httpx.Request):
        p = req.url.path
        if req.method == "PUT":
            seen["put"] = json.loads(req.content)
            return httpx.Response(201, json={})
        if p.endswith("/dispatches"):
            seen["dispatch"] = json.loads(req.content)
            return httpx.Response(204)
        if p.endswith("/workflows/build-apk.yml/runs"):
            return httpx.Response(200, json={"workflow_runs": [
                {"id": 1, "display_title": "Build APK other"}, {"id": 2, "display_title": "Build APK abc123def0"}]})
        if p == "/repos/o/r/actions/runs/2":
            return httpx.Response(200, json={"id": 2, "status": "completed", "conclusion": "success", "html_url": "u"})
        if p.endswith("/runs/2/jobs"):
            return httpx.Response(200, json={"jobs": [{"steps": [{"name": "Build APK", "conclusion": "failure"}]}]})
        if p.endswith("/runs/2/artifacts"):
            return httpx.Response(200, json={"artifacts": [{"name": "app-debug", "size_in_bytes": 100,
                                                            "archive_download_url": "https://api.github.com/dl"}]})
        if p == "/dl":
            return httpx.Response(200, content=apk)
        return httpx.Response(404, json={"message": "Not Found"})

    async def go():
        b = _service(monkeypatch, handler)
        monkeypatch.setattr(apk_builder.asyncio, "sleep", _nosleep)
        path = await b.upload_input_zip(b"zip", "abc123def0", "A")
        assert path == "builds/abc123def0.zip" and seen["put"]["branch"] == "main"
        await b.trigger_workflow(BuildOptions(app_name="A"), "abc123def0", path)
        assert seen["dispatch"]["inputs"]["build_id"] == "abc123def0"
        updates = []

        async def upd(run, steps):
            updates.append(run["status"])

        run = await b.wait_for_run("abc123def0", on_update=upd)
        assert run["conclusion"] == "success" and updates == ["completed"]  # matched the right run, not run 1
        assert b.failed_step(await b.get_steps(2)) == "Build APK"
        name, data = await b.download_apk(2)
        assert name == "app-debug.apk" and data.startswith(b"APK")
        assert await b.get_release_url("abc123def0") is None

    asyncio.run(go())


def test_friendly_errors():
    def err(code):
        req = httpx.Request("GET", "https://x")
        return httpx.HTTPStatusError("e", request=req, response=httpx.Response(code, json={"message": "m"}, request=req))
    assert "GITHUB_TOKEN was rejected" in friendly_github_error(err(401))
    assert "Contents: write" in friendly_github_error(err(403))
    assert "GITHUB_REPO" in friendly_github_error(err(404))
    assert "workflow" in friendly_github_error(err(422))
    assert "network" in friendly_github_error(httpx.ConnectTimeout("t"))
    assert "longer than expected" in friendly_github_error(TimeoutError())
