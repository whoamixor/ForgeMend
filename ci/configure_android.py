#!/usr/bin/env python3
"""Configure a Capacitor project from workflow inputs (passed as env vars).

  configure_android.py web      # before `cap add android`: www/, assets/, capacitor.config.json
  configure_android.py android  # after `cap add android`: manifest, gradle, colors

Env: APP_NAME PACKAGE_NAME VERSION_NAME VERSION_CODE ORIENTATION THEME_COLOR PERMISSIONS
"""
import json
import os
import xml.etree.ElementTree as ET
import re
import shutil
import sys
from pathlib import Path

PERMISSION_MAP = {
    "camera": ["android.permission.CAMERA"],
    "microphone": ["android.permission.RECORD_AUDIO", "android.permission.MODIFY_AUDIO_SETTINGS"],
    "location": ["android.permission.ACCESS_FINE_LOCATION", "android.permission.ACCESS_COARSE_LOCATION"],
    "vibration": ["android.permission.VIBRATE"],
    "notification": ["android.permission.POST_NOTIFICATIONS"],
}
FEATURES = {"camera": ["android.hardware.camera"], "microphone": ["android.hardware.microphone"],
            "location": ["android.hardware.location"]}
PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
OFFLINE_MARK = "data-forgemend-offline"

OFFLINE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Offline</title>
<style>
:root{--c:%(color)s}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;
background:#0f172a;color:#e2e8f0;text-align:center;padding:24px}
.card{max-width:340px}
.dot{width:72px;height:72px;border-radius:50%%;background:var(--c);margin:0 auto 20px;
display:grid;place-items:center;font-size:34px;animation:p 2s ease-in-out infinite}
@keyframes p{50%%{transform:scale(1.08);opacity:.8}}
button{margin-top:20px;padding:12px 28px;border:0;border-radius:999px;background:var(--c);color:#fff;font-size:16px}
@media (prefers-reduced-motion:reduce){.dot{animation:none}}
</style></head><body><div class="card"><div class="dot">&#128246;</div>
<h1>You're offline</h1><p>This page needs an internet connection. Check your connection and try again.</p>
<button onclick="location.replace(new URLSearchParams(location.search).get('from')||'index.html')">Retry</button>
</div></body></html>
"""

OFFLINE_SNIPPET = (
    "<script %s>(function(){if(/offline\\.html$/.test(location.pathname))return;"
    "function chk(){if(!navigator.onLine&&document.querySelector('meta[name=requires-network]'))"
    "location.replace('offline.html?from='+encodeURIComponent(location.pathname))}"
    "window.addEventListener('offline',chk);window.addEventListener('DOMContentLoaded',chk)})();</script>"
) % OFFLINE_MARK


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def fail(msg: str) -> None:
    print(f"::error::{msg}")
    sys.exit(1)


def read_config() -> dict:
    cfg = {
        "app_name": env("APP_NAME", "MyApp"),
        "package": env("PACKAGE_NAME", "com.example.app"),
        "version_name": env("VERSION_NAME", "1.0.0"),
        "version_code": env("VERSION_CODE", "1"),
        "orientation": env("ORIENTATION", "auto").lower(),
        "color": env("THEME_COLOR", "#4F46E5"),
        "permissions": [p for p in re.split(r"[,\s]+", env("PERMISSIONS").lower()) if p and p != "none"],
    }
    if not PACKAGE_RE.match(cfg["package"]):
        fail(f"Invalid package name: {cfg['package']}")
    if not COLOR_RE.match(cfg["color"]):
        cfg["color"] = "#4F46E5"
    if not cfg["version_code"].isdigit() or int(cfg["version_code"]) < 1:
        fail(f"Invalid version code: {cfg['version_code']}")
    if not re.fullmatch(r"[0-9.]{1,20}", cfg["version_name"]):
        fail(f"Invalid version name: {cfg['version_name']}")
    if cfg["orientation"] not in ("auto", "portrait", "landscape"):
        cfg["orientation"] = "auto"
    cfg["app_name"] = re.sub(r'[<>&"\'\\\x00-\x1f]', "", cfg["app_name"])[:30] or "MyApp"
    unknown = [p for p in cfg["permissions"] if p not in PERMISSION_MAP]
    if unknown:
        print(f"::warning::Ignoring unknown permissions: {unknown}")
        cfg["permissions"] = [p for p in cfg["permissions"] if p in PERMISSION_MAP]
    return cfg


def phase_web(root: Path) -> None:
    cfg = read_config()
    www = root / "www"
    index = www / "index.html"
    if not index.is_file():
        fail("www/index.html is missing.")
    html = index.read_text(encoding="utf-8", errors="replace")
    if "viewport" not in html.lower():
        print("::warning::index.html has no viewport meta tag; layout may look wrong on phones.")
    if OFFLINE_MARK not in html:
        lower = html.lower()
        pos = lower.rfind("</body>")
        html = html[:pos] + OFFLINE_SNIPPET + html[pos:] if pos != -1 else html + OFFLINE_SNIPPET
        index.write_text(html, encoding="utf-8")
    if not (www / "offline.html").exists():
        (www / "offline.html").write_text(OFFLINE_HTML % {"color": cfg["color"]}, encoding="utf-8")

    assets = root / "assets"
    icon, splash = www / "icon.png", www / "splash.png"
    if icon.is_file():
        assets.mkdir(exist_ok=True)
        shutil.copy(icon, assets / "icon-only.png")
        shutil.copy(icon, assets / "icon-foreground.png")
        print("Custom icon.png found.")
    if splash.is_file():
        assets.mkdir(exist_ok=True)
        shutil.copy(splash, assets / "splash.png")
        shutil.copy(splash, assets / "splash-dark.png")
        print("Custom splash.png found.")

    config = {
        "appId": cfg["package"],
        "appName": cfg["app_name"],
        "webDir": "www",
        "backgroundColor": cfg["color"],
        "server": {"androidScheme": "https", "errorPath": "offline.html"},
    }
    (root / "capacitor.config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    print(f"Wrote capacitor.config.json for {cfg['package']}")


def patch_manifest(text: str, cfg: dict) -> str:
    perms, feats = [], []
    for p in cfg["permissions"]:
        perms += PERMISSION_MAP[p]
        feats += FEATURES.get(p, [])
    lines = []
    for perm in dict.fromkeys(perms):
        if f'"{perm}"' not in text:
            lines.append(f'    <uses-permission android:name="{perm}" />')
    for feat in dict.fromkeys(feats):
        if f'"{feat}"' not in text:
            lines.append(f'    <uses-feature android:name="{feat}" android:required="false" />')
    if lines:
        pos = text.rfind("</manifest>")
        if pos == -1:
            fail("AndroidManifest.xml has no </manifest>.")
        text = text[:pos] + "\n".join(lines) + "\n" + text[pos:]
    if cfg["orientation"] != "auto" and "android:screenOrientation" not in text:
        new, n = re.subn(r"<activity\b", f'<activity android:screenOrientation="{cfg["orientation"]}"', text, count=1)
        if n != 1:
            fail("Could not find <activity> in AndroidManifest.xml.")
        text = new
    return text


def patch_gradle(text: str, cfg: dict) -> str:
    text, n1 = re.subn(r"versionCode\s+\d+", f"versionCode {cfg['version_code']}", text, count=1)
    text, n2 = re.subn(r'versionName\s+"[^"]*"', f'versionName "{cfg["version_name"]}"', text, count=1)
    if n1 != 1 or n2 != 1:
        fail("Could not set versionCode/versionName in app/build.gradle.")
    return text


def darken(hex_color: str, factor: float = 0.8) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02X%02X%02X" % (int(r * factor), int(g * factor), int(b * factor))


def check_xml(path: Path) -> None:
    """Fail the build early with a clear message if a patched XML file is not well-formed."""
    try:
        ET.parse(path)
    except ET.ParseError as exc:
        fail(f"{path.name} is not valid XML after patching: {exc}")


def phase_android(root: Path) -> None:
    cfg = read_config()
    app = root / "android" / "app"
    manifest = app / "src" / "main" / "AndroidManifest.xml"
    gradle = app / "build.gradle"
    for f in (manifest, gradle):
        if not f.is_file():
            fail(f"{f} not found (did `cap add android` run?)")
    manifest.write_text(patch_manifest(manifest.read_text(encoding="utf-8"), cfg), encoding="utf-8")
    check_xml(manifest)
    gradle.write_text(patch_gradle(gradle.read_text(encoding="utf-8"), cfg), encoding="utf-8")
    colors = app / "src" / "main" / "res" / "values" / "colors.xml"
    colors.parent.mkdir(parents=True, exist_ok=True)
    colors.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
        f'    <color name="colorPrimary">{cfg["color"]}</color>\n'
        f'    <color name="colorPrimaryDark">{darken(cfg["color"])}</color>\n'
        f'    <color name="colorAccent">{cfg["color"]}</color>\n</resources>\n',
        encoding="utf-8",
    )
    check_xml(colors)
    print(f"Configured Android: {cfg['package']} v{cfg['version_name']} ({cfg['version_code']}), "
          f"orientation={cfg['orientation']}, permissions={cfg['permissions'] or 'none'}")


if __name__ == "__main__":
    phases = {"web": phase_web, "android": phase_android}
    if len(sys.argv) != 2 or sys.argv[1] not in phases:
        print(__doc__)
        sys.exit(2)
    phases[sys.argv[1]](Path.cwd())
