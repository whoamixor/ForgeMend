import logging
from typing import Optional

from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from utils.env import clean_secret, normalize_repo

# Make .env values visible to os.getenv() too (ai_service reads provider keys from there).
load_dotenv()

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    bot_token: Optional[str] = Field(default=None, alias="BOT_TOKEN")
    admin_chat_id: Optional[int] = Field(default=None, alias="ADMIN_CHAT_ID")

    github_token: Optional[str] = Field(default=None, alias="GITHUB_TOKEN")
    github_repo: Optional[str] = Field(default=None, alias="GITHUB_REPO")
    github_workflow_file: str = Field(default="build-apk.yml", alias="GITHUB_WORKFLOW_FILE")
    github_ref: str = Field(default="main", alias="GITHUB_REF")

    webhook_url: Optional[str] = Field(default=None, alias="WEBHOOK_URL")
    webhook_path: str = Field(default="/webhook", alias="WEBHOOK_PATH")
    webhook_secret: Optional[str] = Field(default=None, alias="WEBHOOK_SECRET")
    host: str = Field(default="0.0.0.0", alias="HOST")
    port: int = Field(default=8080, alias="PORT")

    rate_limit_requests: int = Field(default=10, alias="RATE_LIMIT_REQUESTS")
    rate_limit_window_seconds: int = Field(default=60, alias="RATE_LIMIT_WINDOW_SECONDS")

    @field_validator("bot_token", "github_token", "webhook_secret", mode="before")
    @classmethod
    def _clean_secret(cls, v):
        return clean_secret(v)

    @field_validator("admin_chat_id", mode="before")
    @classmethod
    def _admin_id(cls, v):
        if v is None:
            return None
        try:
            return int(str(v).strip().strip("\"'"))
        except ValueError:
            logger.warning("ADMIN_CHAT_ID is not a number; admin alerts are disabled.")
            return None

    @field_validator("webhook_url", mode="before")
    @classmethod
    def _webhook_url(cls, v):
        v = (v or "").strip().strip("\"'")
        if not v:
            return None
        if not v.startswith(("http://", "https://")):
            v = "https://" + v
        return v

    @field_validator("webhook_path", mode="before")
    @classmethod
    def _webhook_path(cls, v):
        v = (v or "/webhook").strip()
        return v if v.startswith("/") else "/" + v

    @field_validator("github_workflow_file", "github_ref", mode="before")
    @classmethod
    def _non_empty(cls, v, info):
        v = (v or "").strip().strip("\"'")
        return v or ("build-apk.yml" if info.field_name == "github_workflow_file" else "main")

    @field_validator("port", mode="before")
    @classmethod
    def _port(cls, v):
        try:
            return int(str(v).strip())
        except (TypeError, ValueError):
            return 8080

    @property
    def repo(self) -> Optional[str]:
        return normalize_repo(self.github_repo)[0]

    @property
    def repo_error(self) -> Optional[str]:
        return normalize_repo(self.github_repo)[1]


settings = Settings()
