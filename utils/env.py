"""Safe environment variable access.

Treats empty values, whitespace, placeholders such as ``...`` and values that
cannot be used in an HTTP header (non-ASCII) as *unset* instead of crashing.
"""
import logging
import os
import re

logger = logging.getLogger(__name__)

_PLACEHOLDER_WORDS = {
    "changeme", "change_me", "none", "null", "undefined", "todo", "tbd", "xxx", "xxxx",
    "your_key", "your_token", "your_api_key", "your_bot_token", "your_telegram_id",
    "username/telegram-app-builder-bot",
}
_warned: set[str] = set()


def _warn_once(name: str, reason: str) -> None:
    if name not in _warned:
        _warned.add(name)
        logger.warning("Ignoring env var %s: %s", name, reason)


def clean_value(raw: object) -> str | None:
    """Return a cleaned string, or None when the value is empty/placeholder."""
    if raw is None:
        return None
    try:
        value = str(raw)
    except Exception:  # pragma: no cover - extremely defensive
        return None
    value = value.replace("\x00", "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    if not value:
        return None
    if re.fullmatch(r"[\s.\u2026*_\-?]+", value):  # "...", "…", "***", "---"
        return None
    low = value.lower()
    if low in _PLACEHOLDER_WORDS or low.startswith("your_") or low.endswith("..."):
        return None
    return value


def get_env(name: str, default: str | None = None) -> str | None:
    """Plain (non-secret) setting; empty/placeholder values fall back to default."""
    try:
        raw = os.environ.get(name)
    except Exception:  # pragma: no cover
        return default
    value = clean_value(raw)
    if value is None:
        if raw not in (None, ""):
            _warn_once(name, "empty or placeholder value")
        return default
    return value


def get_secret(name: str) -> str | None:
    """API key / token: must be printable ASCII without whitespace."""
    value = get_env(name)
    if value is None:
        return None
    if not value.isascii() or not value.isprintable() or re.search(r"\s", value):
        _warn_once(name, "contains non-ASCII, whitespace or control characters")
        return None
    return value


def get_int(name: str, default: int | None = None) -> int | None:
    value = get_env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        _warn_once(name, "not an integer")
        return default
