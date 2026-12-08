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


def resolve_entry(names: list[str]) -> tuple[str, str]:
    """Locate the web entry point. Returns (root_prefix, entry_name_relative_to_root).

    1. index.html at the root, or in a single wrapper folder, or the shallowest index.html.
    2. Otherwise a single .html file anywhere (it is renamed to index.html on extraction).
    Raises UnsafeZip with instructions when nothing usable is found.
    """
    htmls = [n for n in names if n.lower().endswith((".html", ".htm"))]
    indexes = [n for n in htmls if n.rsplit("/", 1)[-1].lower() == "index.html"]
    if indexes:
        depth = min(n.count("/") for n in indexes)
        best = sorted(n for n in indexes if n.count("/") == depth)
        if len(best) > 1:
            raise UnsafeZip(
                "Found several index.html files at the same level (" + ", ".join(best[:4]) + "). "
                "Zip only the one app folder, with its index.html at the root of the ZIP.")
        n = best[0]
        root = n.rsplit("/", 1)[0] + "/" if "/" in n else ""
        return root, n[len(root):]
    if len(htmls) == 1:
        n = htmls[0]
        root = n.rsplit("/", 1)[0] + "/" if "/" in n else ""
        return root, n[len(root):]
    if htmls:
        raise UnsafeZip("No index.html found, and the ZIP has several HTML files (" + ", ".join(htmls[:5])
                        + "). Rename your main page to index.html and put it at the ZIP root.")
    raise UnsafeZip("No HTML page found in the ZIP. Select the files inside your project folder (not the folder "
                    "itself), so that index.html is at the ZIP root, then zip and upload again.")


def extract(zip_path: str, dest: str) -> int:
    with zipfile.ZipFile(zip_path) as zf:
        members = safe_members(zf)
        names = [_clean(m.filename) for m in members]
        root, entry = resolve_entry(names)
        os.makedirs(dest, exist_ok=True)
        real_dest = os.path.realpath(dest)
        count = 0
        for info, name in zip(members, names):
            if not name.startswith(root):
                continue  # outside the app folder
            rel = name[len(root):]
            if rel == entry:
                rel = "index.html"
            target = os.path.realpath(os.path.join(dest, rel))
            if not target.startswith(real_dest + os.sep):
                raise UnsafeZip(f"Unsafe path in archive: {info.filename!r}")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    return count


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
