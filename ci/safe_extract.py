#!/usr/bin/env python3
"""Safely extract a web-app zip. Standalone (used by CI and by the bot validator).

Usage: safe_extract.py <zip> <dest>
"""
import os
import shutil
import stat
import sys
import zipfile

MAX_FILES = 3000
MAX_TOTAL = 200 * 1024 * 1024
MAX_SINGLE = 100 * 1024 * 1024
IGNORED = ("__MACOSX/",)


class UnsafeZip(Exception):
    pass


def _clean(name: str) -> str:
    return name.replace("\\", "/")


def safe_members(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Validate every member; raise UnsafeZip on traversal, symlinks or zip bombs."""
    members = []
    total = 0
    for info in zf.infolist():
        name = _clean(info.filename)
        if name.startswith(IGNORED) or name.split("/")[-1] == ".DS_Store":
            continue
        if name.startswith("/") or (len(name) > 1 and name[1] == ":") or ".." in name.split("/"):
            raise UnsafeZip(f"Unsafe path in archive: {info.filename!r}")
        if "\x00" in name:
            raise UnsafeZip("Archive contains an invalid file name.")
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise UnsafeZip(f"Symbolic links are not allowed: {info.filename!r}")
        if info.is_dir():
            continue
        if info.file_size > MAX_SINGLE:
            raise UnsafeZip(f"File too large: {info.filename!r}")
        total += info.file_size
        members.append(info)
        if len(members) > MAX_FILES:
            raise UnsafeZip(f"Too many files (max {MAX_FILES}).")
        if total > MAX_TOTAL:
            raise UnsafeZip("Archive is too large when extracted (max 200 MB).")
    if not members:
        raise UnsafeZip("ZIP archive contains no files.")
    return members


def common_root(names: list[str]) -> str:
    """Single top-level folder shared by all files (e.g. 'project/'), else ''."""
    tops = {n.split("/", 1)[0] for n in names if "/" in n}
    flat = [n for n in names if "/" not in n]
    if len(tops) == 1 and not flat:
        return tops.pop() + "/"
    return ""


def find_index(names: list[str]) -> str:
    """Path of index.html: at the root (after stripping a single wrapper folder)."""
    root = common_root(names)
    stripped = [n[len(root):] for n in names]
    return "index.html" if "index.html" in stripped else ""


def extract(zip_path: str, dest: str) -> int:
    with zipfile.ZipFile(zip_path) as zf:
        members = safe_members(zf)
        names = [_clean(m.filename) for m in members]
        root = common_root(names)
        if not find_index(names):
            raise UnsafeZip("index.html not found at the root of the archive.")
        os.makedirs(dest, exist_ok=True)
        real_dest = os.path.realpath(dest)
        for info, name in zip(members, names):
            rel = name[len(root):]
            target = os.path.realpath(os.path.join(dest, rel))
            if not target.startswith(real_dest + os.sep):
                raise UnsafeZip(f"Unsafe path in archive: {info.filename!r}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
    return len(members)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    try:
        count = extract(sys.argv[1], sys.argv[2])
    except (UnsafeZip, zipfile.BadZipFile) as exc:
        print(f"::error::{exc}")
        sys.exit(1)
    print(f"Extracted {count} files to {sys.argv[2]}")
