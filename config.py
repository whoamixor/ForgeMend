"""Runtime configuration. Never raises on missing optional keys."""
import re
from dataclasses import dataclass, field

try:
    from dotenv import load_dotenv

    load_dotenv(override=False)
except Exception:  # .env is optional
    pass

from utils.env import get_env, get_int, get_secret

BOT_TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{20,}$")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def normalize_repo(value: str | None) -> str | None:
    """Accept ``owner/repo`` or a github.com URL; return ``owner/repo`` or None."""
    if not value:
        return None
    v = value.strip()
    v = re.sub(r"^https?://(www\.)?github\.com/", "", v)
    v = re.sub(r"^git@github\.com:", "", v)
    v = re.sub(r"\.git$", "", v).strip("/")
    return v if REPO_RE.match(v) else None


@dataclass
class Settings:
    bot_token: str | None = None
    admin_chat_id: int | None = None
    github_token: str | None = None
    github_repo: str | None = None
    github_repo_raw: str | None = None
    github_workflow_file: str = "build-apk.yml"
    github_ref: str = "main"
    github_input_branch: str = "apk-inputs"
    webhook_url: str | None = None
    webhook_path: str = "/webhook"
    webhook_secret: str | None = None
    host: str = "0.0.0.0"
    port: int = 8080
    rate_limit_requests: int = 10
    rate_limit_window_seconds: int = 60
    build_timeout_seconds: int = 1500
    problems: list = field(default_factory=list)  # fatal
    warnings: list = field(default_factory=list)


def load_settings() -> Settings:
    s = Settings()
    s.bot_token = get_secret("BOT_TOKEN")
    s.admin_chat_id = get_int("ADMIN_CHAT_ID")
    s.github_token = get_secret("GITHUB_TOKEN")
    s.github_repo_raw = get_env("GITHUB_REPO")
    s.github_repo = normalize_repo(s.github_repo_raw)
    s.github_workflow_file = get_env("GITHUB_WORKFLOW_FILE", "build-apk.yml")
    s.github_ref = get_env("GITHUB_REF_NAME") or get_env("GITHUB_REF", "main")
    s.github_ref = s.github_ref.removeprefix("refs/heads/")
    s.github_input_branch = get_env("GITHUB_INPUT_BRANCH", "apk-inputs")
    s.webhook_url = get_env("WEBHOOK_URL")
    s.webhook_path = get_env("WEBHOOK_PATH", "/webhook")
    if not s.webhook_path.startswith("/"):
        s.webhook_path = "/" + s.webhook_path
    s.webhook_secret = get_env("WEBHOOK_SECRET")
    s.host = get_env("HOST", "0.0.0.0")
    s.port = get_int("PORT", 8080)
    s.rate_limit_requests = get_int("RATE_LIMIT_REQUESTS", 10)
    s.rate_limit_window_seconds = get_int("RATE_LIMIT_WINDOW_SECONDS", 60)
    s.build_timeout_seconds = get_int("BUILD_TIMEOUT_SECONDS", 1500)

    if not s.bot_token:
        s.problems.append("BOT_TOKEN is missing or empty (get one from @BotFather).")
    elif not BOT_TOKEN_RE.match(s.bot_token):
        s.problems.append("BOT_TOKEN does not look like a Telegram bot token (expected 123456:ABC...).")
    if s.admin_chat_id is None:
        s.warnings.append("ADMIN_CHAT_ID not set: /status and admin alerts are disabled.")
    if not s.github_token or not s.github_repo:
        s.warnings.append("GITHUB_TOKEN / GITHUB_REPO not set or invalid (need owner/repo): APK builds are disabled.")
    elif s.github_repo != s.github_repo_raw:
        s.warnings.append(f"GITHUB_REPO normalized to {s.github_repo}.")
    return s


settings = load_settings()


def reload_settings() -> Settings:
    """Re-read the environment into the shared ``settings`` object (in place)."""
    fresh = load_settings()
    settings.__dict__.update(fresh.__dict__)
    return settings


def is_admin(user_id: int | None) -> bool:
    return settings.admin_chat_id is not None and user_id == settings.admin_chat_id
