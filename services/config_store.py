"""Runtime key/config overrides set by the admin from Telegram.

Values are validated, applied to ``os.environ`` immediately and, when the filesystem allows,
saved to a 0600 JSON file so they survive restarts. Railway containers have an ephemeral
filesystem unless a volume is attached, so persistence is only reported as real when the
file lives on a mounted volume.
"""
import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from config import normalize_repo, reload_settings
from utils.env import clean_secret, clean_value, mask_secret

logger = logging.getLogger(__name__)

SECRET_KEYS = (
    "GEMINI_API_KEY", "GROQ_API_KEY", "GITHUB_TOKEN",
)
PLAIN_KEYS = ("GITHUB_REPO", "ADMIN_CHAT_ID", "GITHUB_WORKFLOW_FILE", "GITHUB_REF", "GEMINI_MODELS", "GROQ_MODELS")
MANAGED_KEYS = SECRET_KEYS + PLAIN_KEYS


class ConfigError(ValueError):
    """Message is safe to show to the admin (never contains the value)."""


@dataclass
class SaveResult:
    key: str
    shown: str  # masked for secrets, plain for non-secrets
    persisted: bool
    note: str


def store_path() -> Path:
    explicit = clean_value(os.environ.get("CONFIG_STORE_PATH"))
    if explicit:
        return Path(explicit)
    volume = clean_value(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH"))
    return Path(volume) / "forgemend_config.json" if volume else Path("data") / "forgemend_config.json"


def is_durable() -> bool:
    """True only when the store sits on a Railway volume (or an explicit path the admin chose)."""
    return bool(clean_value(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")) or clean_value(os.environ.get("CONFIG_STORE_PATH")))


def _read() -> dict:
    try:
        data = json.loads(store_path().read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if k in MANAGED_KEYS and isinstance(v, str)} if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("Could not read config store: %s", type(exc).__name__)
        return {}


def _write(data: dict) -> bool:
    path = store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cfg-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except OSError as exc:
        logger.warning("Could not persist config (%s); change is runtime-only", type(exc).__name__)
        return False


def validate(key: str, raw: str) -> str:
    """Return the cleaned value or raise ConfigError."""
    key = key.upper()
    if key not in MANAGED_KEYS:
        raise ConfigError(f"Unknown key. Allowed: {', '.join(MANAGED_KEYS)}.")
    if key in SECRET_KEYS:
        value = clean_secret(raw)
        if not value:
            raise ConfigError("That value is empty, a placeholder, or contains spaces/non-ASCII characters.")
        if len(value) < 8:
            raise ConfigError("That looks too short to be a real key.")
        return value
    value = clean_value(raw)
    if not value:
        raise ConfigError("That value is empty or a placeholder.")
    if key == "GITHUB_REPO":
        repo = normalize_repo(value)
        if not repo:
            raise ConfigError("GITHUB_REPO must look like owner/repo (e.g. whoamixor/ForgeMend).")
        return repo
    if key == "ADMIN_CHAT_ID":
        if not value.lstrip("-").isdigit():
            raise ConfigError("ADMIN_CHAT_ID must be a numeric Telegram id (send /myid to see yours).")
        return value
    if key in ("GEMINI_MODELS", "GROQ_MODELS") and not all(re.fullmatch(r"[\w./:-]+", m.strip()) for m in value.split(",")):
        raise ConfigError("Models must be comma separated model IDs, e.g. gemini-3.8-flash,gemini-3.5-flash-lite.")
    if key == "GITHUB_WORKFLOW_FILE" and not value.endswith((".yml", ".yaml")):
        raise ConfigError("GITHUB_WORKFLOW_FILE must end in .yml or .yaml.")
    return value


def set_key(key: str, raw: str) -> SaveResult:
    key = key.upper()
    value = validate(key, raw)
    os.environ[key] = value
    data = _read()
    data[key] = value
    persisted = _write(data)
    reload_settings()
    shown = mask_secret(value) if key in SECRET_KEYS else value
    return SaveResult(key, shown, persisted and is_durable(), persistence_note(persisted))


def delete_key(key: str) -> bool:
    """Remove the runtime override. The Railway-provided value (if any) is not restored until restart."""
    key = key.upper()
    if key not in MANAGED_KEYS:
        raise ConfigError(f"Unknown key. Allowed: {', '.join(MANAGED_KEYS)}.")
    data = _read()
    had = key in data or key in os.environ
    data.pop(key, None)
    os.environ.pop(key, None)
    _write(data)
    reload_settings()
    return had


def persistence_note(persisted: bool) -> str:
    if persisted and is_durable():
        return "Saved on the attached volume; it survives restarts and redeploys."
    if persisted:
        return ("Saved to the container disk only. Railway's filesystem is ephemeral, so this resets on the "
                "next redeploy unless you attach a volume (it is picked up through RAILWAY_VOLUME_MOUNT_PATH) "
                "or also set the variable in Railway.")
    return "Applied to the running bot only (the disk is not writable). It resets on restart; set it in Railway to keep it."


def load_into_environ() -> list[str]:
    """Apply persisted overrides at startup. Returns the applied key names."""
    applied = []
    for key, value in _read().items():
        try:
            os.environ[key] = validate(key, value)
            applied.append(key)
        except ConfigError:
            logger.warning("Ignoring invalid stored value for %s", key)
    if applied:
        reload_settings()
    return applied


def describe() -> list[tuple[str, str, str]]:
    """[(key, source, shown)] for /keys: source is runtime, env or unset."""
    stored = _read()
    rows = []
    for key in MANAGED_KEYS:
        raw = os.environ.get(key)
        val = clean_secret(raw) if key in SECRET_KEYS else clean_value(raw)
        if not val:
            rows.append((key, "unset", "(not set)"))
            continue
        shown = mask_secret(val) if key in SECRET_KEYS else val
        rows.append((key, "runtime" if key in stored else "env", shown))
    return rows


def parse_set_args(args: Optional[str]) -> tuple[str, str]:
    parts = (args or "").split(None, 1)
    if len(parts) != 2:
        raise ConfigError("Usage: /setkey NAME value")
    return parts[0].upper(), parts[1]
