#!/usr/bin/env python3
"""Configure the Capacitor project from validated environment inputs.

  configure_android.py capacitor   -> writes capacitor.config.json (before `cap add android`)
  configure_android.py android     -> patches manifest / gradle (after `cap add android`)

Inputs are read from env vars (never interpolated into shell): APP_NAME, PACKAGE_NAME,
VERSION_NAME, VERSION_CODE, ORIENTATION, THEME_COLOR, PERMISSIONS (comma separated).
"""
import json
import os
import re
import sys
from pathlib import Path

PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
VERSION_RE = re.compile(r"^\d{1,4}(\.\d{1,4}){0,3}$")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-]{0,29}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
ORIENT = {"auto": "unspecified", "portrait": "portrait", "landscape": "landscape"}
PERMS = {
    "CAMERA": "android.permission.CAMERA",
    "RECORD_AUDIO": "android.permission.RECORD_AUDIO",
    "ACCESS_FINE_LOCATION": "android.permission.ACCESS_FINE_LOCATION",
    "VIBRATE": "android.permission.VIBRATE",
    "POST_NOTIFICATIONS": "android.permission.POST_NOTIFICATIONS",
}


def read_inputs(env=os.environ) -> dict:
    d = {
        "app_name": env.get("APP_NAME", "").strip(),
        "package": env.get("PACKAGE_NAME", "").strip(),
        "version_name": env.get("VERSION_NAME", "1.0.0").strip(),
        "version_code": env.get("VERSION_CODE", "1").strip(),
        "orientation": env.get("ORIENTATION", "auto").strip(),
        "theme": env.get("THEME_COLOR", "#0f172a").strip(),
        "permissions": [p for p in env.get("PERMISSIONS", "").split(",") if p.strip()],
    }
    errors = []
    if not NAME_RE.fullmatch(d["app_name"]):
        errors.append("invalid app_name")
    if not PACKAGE_RE.fullmatch(d["package"]):
        errors.append("invalid package_name")
    if not VERSION_RE.fullmatch(d["version_name"]):
        errors.append("invalid version_name")
    if not d["version_code"].isdigit() or not 1 <= int(d["version_code"]) <= 2_100_000_000:
        errors.append("invalid version_code")
    if d["orientation"] not in ORIENT:
        errors.append("invalid orientation")
    if not COLOR_RE.fullmatch(d["theme"]):
        errors.append("invalid theme_color")
    unknown = [p for p in d["permissions"] if p not in PERMS]
    if unknown:
        errors.append(f"unknown permissions: {','.join(unknown)}")
    if errors:
        raise SystemExit("Input validation failed: " + "; ".join(errors))
    return d


def capacitor_config(d: dict) -> dict:
    return {
        "appId": d["package"],
        "appName": d["app_name"],
        "webDir": "www",
        "backgroundColor": d["theme"],
        "server": {"androidScheme": "https", "errorPath": "offline.html"},
        "android": {"allowMixedContent": False, "backgroundColor": d["theme"]},
    }


def patch_manifest(text: str, permissions: list, orientation: str) -> str:
    wanted = ["android.permission.INTERNET", "android.permission.ACCESS_NETWORK_STATE"]
    wanted += [PERMS[p] for p in permissions]
    lines = []
    for perm in wanted:
        if f'android:name="{perm}"' not in text:
            lines.append(f'    <uses-permission android:name="{perm}" />')
    if "CAMERA" in permissions and "android.hardware.camera" not in text:
        lines.append('    <uses-feature android:name="android.hardware.camera" android:required="false" />')
    if lines:
        block = "\n".join(lines) + "\n"
        idx = text.rfind("</manifest>")
        text = text[:idx] + block + text[idx:]
    value = ORIENT[orientation]
    text = re.sub(r'\s+android:screenOrientation="[^"]*"', "", text)
    if value != "unspecified":
        text = re.sub(r"<activity\b", f'<activity android:screenOrientation="{value}"', text, count=1)
    return text


def patch_gradle(text: str, version_name: str, version_code: str) -> str:
    text, n1 = re.subn(r"versionCode\s+\d+", f"versionCode {version_code}", text)
    text, n2 = re.subn(r'versionName\s+"[^"]*"', f'versionName "{version_name}"', text)
    if n1 != 1 or n2 != 1:
        raise SystemExit("Could not find versionCode/versionName in build.gradle")
    return text


def main(cmd: str) -> None:
    d = read_inputs()
    if cmd == "capacitor":
        Path("capacitor.config.json").write_text(json.dumps(capacitor_config(d), indent=2))
        print("Wrote capacitor.config.json")
    elif cmd == "android":
        manifest = Path("android/app/src/main/AndroidManifest.xml")
        manifest.write_text(patch_manifest(manifest.read_text(), d["permissions"], d["orientation"]))
        gradle = Path("android/app/build.gradle")
        gradle.write_text(patch_gradle(gradle.read_text(), d["version_name"], d["version_code"]))
        print("Patched manifest and build.gradle")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
