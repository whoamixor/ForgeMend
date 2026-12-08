import io
import zipfile

import pytest

from ci import configure_android as ca
from ci import safe_extract as se
from services.apk_builder import hint_for
from services.quality_validator import (
    validate_html_content,
    validate_zip_archive,
    wrap_html_in_zip,
)
from utils import formatters as f
from utils import validators as v
from utils.session import Session


def make_zip(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return b.getvalue()


def test_package_validation():
    assert v.validate_package("com.example.app") is None
    for bad in ("app", "Com.Example", "com.1abc", "com.class.x", "com..x", "com.exa-mple.x"):
        assert v.validate_package(bad), bad
    assert v.default_package("My App 2!") == "com.forgemend.myapp2"
    assert v.validate_package(v.default_package("123")) is None
    assert v.validate_package(v.default_package("ñññ")) is None


def test_session_settings():
    s = Session()
    assert s.set_version("2.1.0 7") is None and (s.version_name, s.version_code) == ("2.1.0", 7)
    assert s.set_version("2.2") is None and s.version_code == 8
    assert s.set_version("abc") and s.set_version("1.0 x") and s.set_version("1.0 0")
    assert s.set_theme("f00") is None and s.theme_color == "#FF0000"
    assert s.set_theme("zzz")
    assert s.set_permissions("camera, microphone") is None and s.permissions == {"camera", "microphone"}
    assert s.set_permissions("root")
    assert s.set_orientation("sideways")
    assert s.set_name('<b>"Hi"</b> there') is None and s.app_name == "bHi/b there".replace("/", "")
    assert s.set_name("!!!")


def test_zip_validation():
    assert validate_zip_archive(wrap_html_in_zip("<html><meta name=viewport></html>")).valid
    assert validate_zip_archive(make_zip({"app/index.html": "<div>x</div>"})).valid
    assert validate_zip_archive(make_zip({"a/b/index.html": "<div>x</div>", "a/b/app.js": "1", "a/readme.txt": "x"})).valid
    r = validate_zip_archive(make_zip({"site/home.html": "<div>x</div>", "site/a.css": ""}))
    assert r.valid and any("renamed" in w for w in r.warnings)
    r = validate_zip_archive(make_zip({"a.html": "<div>", "b.html": "<div>"}))
    assert not r.valid and "index.html" in r.errors[0]
    r = validate_zip_archive(make_zip({"p1/index.html": "<div>", "p2/index.html": "<div>"}))
    assert not r.valid and "several" in r.errors[0]
    r = validate_zip_archive(make_zip({"x.txt": "hi"}))
    assert not r.valid and "inside your project folder" in r.errors[0]
    assert not validate_zip_archive(b"notzip").valid
    assert not validate_zip_archive(b"").valid
    assert not validate_zip_archive(make_zip({"../evil.html": "x", "index.html": "<div>"})).valid
    assert not validate_html_content("  ").valid


def test_safe_extract(tmp_path):
    z = tmp_path / "a.zip"
    z.write_bytes(make_zip({"proj/index.html": "<div>", "proj/js/a.js": "1", "__MACOSX/x": "x"}))
    assert se.extract(str(z), str(tmp_path / "www")) == 2
    assert (tmp_path / "www" / "index.html").exists() and (tmp_path / "www" / "js" / "a.js").exists()
    z.write_bytes(make_zip({"only/page.html": "<div>", "only/s.css": "1", "other/x.txt": "y"}))
    assert se.extract(str(z), str(tmp_path / "w1")) == 2
    assert (tmp_path / "w1" / "index.html").read_text() == "<div>" and not (tmp_path / "w1" / "x.txt").exists()
    z.write_bytes(make_zip({"index.html": "x", "/abs.txt": "x"}))
    with pytest.raises(se.UnsafeZip):
        se.extract(str(z), str(tmp_path / "w2"))
    z.write_bytes(make_zip({"index.html": "x", "a/../../b": "x"}))
    with pytest.raises(se.UnsafeZip):
        se.extract(str(z), str(tmp_path / "w3"))


def test_configure_android(tmp_path, monkeypatch):
    for k, val in dict(APP_NAME="My App", PACKAGE_NAME="com.x.app", VERSION_NAME="1.2", VERSION_CODE="5",
                       ORIENTATION="portrait", THEME_COLOR="#112233", PERMISSIONS="camera,vibration").items():
        monkeypatch.setenv(k, val)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "www").mkdir()
    (tmp_path / "www" / "index.html").write_text("<html><body>hi</body></html>")
    (tmp_path / "www" / "icon.png").write_bytes(b"png")
    ca.phase_web(tmp_path)
    ca.phase_web(tmp_path)  # idempotent
    html = (tmp_path / "www" / "index.html").read_text()
    assert html.count(ca.OFFLINE_MARK) == 1 and (tmp_path / "www" / "offline.html").exists()
    assert (tmp_path / "assets" / "icon-only.png").exists()
    assert '"appId": "com.x.app"' in (tmp_path / "capacitor.config.json").read_text()

    app = tmp_path / "android" / "app"
    (app / "src" / "main").mkdir(parents=True)
    (app / "src" / "main" / "AndroidManifest.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<manifest xmlns:android="http://schemas.android.com/apk/res/android">'
        '<application android:label="@string/app_name"><activity android:name=".MainActivity" android:exported="true">'
        '</activity></application><uses-permission android:name="android.permission.INTERNET" /></manifest>')
    (app / "build.gradle").write_text('defaultConfig { versionCode 1\n versionName "1.0"\n}')
    ca.phase_android(tmp_path)
    ca.phase_android(tmp_path)
    man = (app / "src" / "main" / "AndroidManifest.xml").read_text()
    assert man.count("android.permission.CAMERA") == 1 and "VIBRATE" in man
    assert man.count('screenOrientation="portrait"') == 1 and "RECORD_AUDIO" not in man
    g = (app / "build.gradle").read_text()
    assert "versionCode 5" in g and 'versionName "1.2"' in g
    assert "#112233" in (app / "src" / "main" / "res" / "values" / "colors.xml").read_text()


def test_configure_rejects_bad_package(monkeypatch):
    monkeypatch.setenv("PACKAGE_NAME", "Bad Package")
    with pytest.raises(SystemExit):
        ca.read_config()


def test_hints():
    for code in (401, 403, 404, 422):
        assert f"HTTP {code}" in hint_for(code, "X")


def test_formatters():
    out = f.render_markdown("**Cause:** a <b>\n```python\nprint('<x>')\n```")
    assert "<b>Cause:</b>" in out and "&lt;b&gt;" in out and 'class="language-python"' in out and "&lt;x&gt;" in out
    assert f.is_debug_request("Traceback (most recent call last)") and not f.is_debug_request("make a todo app")
    assert f.guess_extension("<!DOCTYPE html>") == "html" and f.format_duration(125) == "2:05"


def test_patched_manifest_is_valid_xml_and_bad_xml_fails(tmp_path):
    import xml.etree.ElementTree as ET
    cfg = {"permissions": ["camera", "microphone", "location", "vibration", "notification"], "orientation": "landscape"}
    out = ca.patch_manifest(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android"><application>'
        '<activity android:name=".MainActivity"/></application></manifest>', cfg)
    root = ET.fromstring(out)
    names = [e.attrib["{http://schemas.android.com/apk/res/android}name"] for e in root.iter("uses-permission")]
    assert "android.permission.POST_NOTIFICATIONS" in names and len(names) == len(set(names))
    assert 'screenOrientation="landscape"' in out
    bad = tmp_path / "AndroidManifest.xml"
    bad.write_text("<manifest><application></manifest>")
    with pytest.raises(SystemExit):
        ca.check_xml(bad)
    assert "colorPrimaryDark" in ca.darken("#4F46E5") or ca.darken("#4F46E5") == "#3F38B7"
