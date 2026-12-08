"""Helpers for reading configuration safely from the environment."""
import os
import re
from typing import Optional, Tuple

_PLACEHOLDER_WORDS = {
    "", "none", "null", "nil", "undefined", "changeme", "change_me", "todo",
    "your_api_key", "your_key", "your-api-key", "api_key", "apikey", "xxx",
    "your_bot_token", "your_telegram_id", "ghp_...", "sk-...",
}

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def clean_secret(value: Optional[str]) -> Optional[str]:
    """Return a usable secret, or None for empty/placeholder/malformed values.

    Rejects: unset, whitespace, '...', quoted empties, 'your_*' templates,
    values made only of dots/stars/x, values with inner whitespace and
    non-ASCII characters (which would crash the HTTP Authorization header).
    """
    if value is None:
        return None
    v = str(value).strip().strip("\"'").strip()
    if v.lower().startswith("bearer "):
        v = v[7:].strip()
    if v.lower() in _PLACEHOLDER_WORDS:
        return None
    if v.lower().startswith("your_") or v.lower().startswith("your-"):
        return None
    if re.fullmatch(r"[.\u2026*xX_\-]+", v):
        return None
    if re.search(r"\s", v) or not v.isascii():
        return None
    if v.endswith("...") or v.endswith("\u2026"):
        return None
    return v


def env_secret(name: str) -> Optional[str]:
    return clean_secret(os.getenv(name))


def env_str(name: str, default: Optional[str] = None) -> Optional[str]:
    v = os.getenv(name)
    if v is None:
        return default
    v = v.strip().strip("\"'").strip()
    return v or default


def normalize_repo(raw: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Normalize GITHUB_REPO to 'owner/repo'. Returns (repo, error)."""
    if raw is None or not raw.strip().strip("\"'"):
        return None, "GITHUB_REPO is not set."
    v = raw.strip().strip("\"'").strip()
    v = re.sub(r"^(https?://)?(www\.)?github\.com/", "", v, flags=re.I)
    v = re.sub(r"^git@github\.com:", "", v, flags=re.I)
    v = v.rstrip("/")
    if v.lower().endswith(".git"):
        v = v[:-4]
    if not REPO_RE.fullmatch(v):
        return None, f"GITHUB_REPO must look like 'owner/repo' (got '{raw.strip()[:60]}')."
    return v, None
