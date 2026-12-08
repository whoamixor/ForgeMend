#!/usr/bin/env python3
"""Safely unpack the user's zip into a web root and add an offline fallback page.

Usage: prepare_web.py <input.zip> <out_dir>
Rejects path traversal / symlinks / zip bombs, locates the shallowest index.html and
makes its folder the web root (so zips that wrap everything in one folder still work).
"""
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

MAX_FILES = 3000
MAX_TOTAL = 250 * 1024 * 1024

OFFLINE_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Offline</title>
<style>
:root{color-scheme:light dark;--bg:#0f172a;--fg:#e2e8f0;--accent:#6366f1}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;
font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:radial-gradient(circle at 30% 20%,#1e293b,var(--bg));color:var(--fg)}
main{text-align:center;padding:2rem;max-width:22rem;animation:in .5s ease both}
.ring{width:84px;height:84px;margin:0 auto 1.5rem;border-radius:50%;border:4px solid rgba(255,255,255,.12);
border-top-color:var(--accent);animation:spin 1.2s linear infinite}
h1{font-size:1.4rem;margin:0 0 .5rem}p{opacity:.75;line-height:1.5;margin:0 0 1.5rem}
button{min-height:44px;padding:0 1.6rem;border:0;border-radius:999px;background:var(--accent);color:#fff;
font-size:1rem;font-weight:600;cursor:pointer;transition:transform .15s,box-shadow .15s}
button:active{transform:scale(.97)}button:focus-visible{outline:3px solid #a5b4fc;outline-offset:3px}
@keyframes spin{to{transform:rotate(360deg)}}@keyframes in{from{opacity:0;transform:translateY(12px)}}
@media(prefers-reduced-motion:reduce){*{animation:none!important}}
</style></head><body><main><div class="ring" aria-hidden="true"></div>
<h1>You're offline</h1><p>This page couldn't load. Check your connection and try again.</p>
<button onclick="location.reload()">Try again</button></main></body></html>
"""


def safe_extract(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_FILES:
            raise SystemExit(f"Zip has too many files ({len(infos)} > {MAX_FILES}).")
        if sum(i.file_size for i in infos) > MAX_TOTAL:
            raise SystemExit("Zip is too large when unpacked.")
        root = dest.resolve()
        for info in infos:
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise SystemExit(f"Symlinks are not allowed: {info.filename}")
            target = (dest / info.filename).resolve()
            if root != target and root not in target.parents:
                raise SystemExit(f"Unsafe path in zip: {info.filename}")
        zf.extractall(dest)


def find_web_root(extracted: Path) -> Path:
    candidates = [p for p in extracted.rglob("index.html") if "__MACOSX" not in p.parts]
    if not candidates:
        raise SystemExit("index.html not found in the zip.")
    return min(candidates, key=lambda p: len(p.parts)).parent


def main(zip_file: str, out_dir: str) -> None:
    out = Path(out_dir)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        safe_extract(Path(zip_file), tmp_path)
        web_root = find_web_root(tmp_path)
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(web_root, out)
    if not (out / "offline.html").exists():
        (out / "offline.html").write_text(OFFLINE_HTML, encoding="utf-8")
    print(f"Prepared web root with {sum(1 for p in out.rglob('*') if p.is_file())} files.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
