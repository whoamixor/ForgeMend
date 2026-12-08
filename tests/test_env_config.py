import pytest

from config import load_settings, normalize_repo
from utils import env


@pytest.mark.parametrize("v", ["", "   ", "...", "…", "***", "your_bot_token", "ghp_...", "changeme", "''", '""'])
def test_placeholders_rejected(v, monkeypatch):
    monkeypatch.setenv("X_KEY", v)
    assert env.get_env("X_KEY") is None
    assert env.get_secret("X_KEY") is None


def test_valid_and_stripped(monkeypatch):
    monkeypatch.setenv("X_KEY", '  "abc123"  ')
    assert env.get_secret("X_KEY") == "abc123"


@pytest.mark.parametrize("v", ["kéy123", "ключ", "a b", "ab\tc"])
def test_secret_non_ascii_or_space_ignored(v, monkeypatch):
    monkeypatch.setenv("X_KEY", v)
    assert env.get_secret("X_KEY") is None


def test_get_int(monkeypatch):
    monkeypatch.setenv("X_N", "12abc")
    assert env.get_int("X_N", 5) == 5
    monkeypatch.setenv("X_N", " 42 ")
    assert env.get_int("X_N") == 42


def test_repo_normalize():
    assert normalize_repo("https://github.com/a/b.git") == "a/b"
    assert normalize_repo("a/b") == "a/b"
    assert normalize_repo("username") is None
    assert normalize_repo("a/b/c") is None
    assert normalize_repo(None) is None


def test_settings_missing_everything(monkeypatch):
    for k in ("BOT_TOKEN", "ADMIN_CHAT_ID", "GITHUB_TOKEN", "GITHUB_REPO", "GROQ_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings()
    assert any("BOT_TOKEN" in p for p in s.problems)
    assert s.admin_chat_id is None and s.github_repo is None


def test_settings_ok(monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    monkeypatch.setenv("ADMIN_CHAT_ID", "...")
    monkeypatch.setenv("GITHUB_REPO", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_abc")
    s = load_settings()
    assert not s.problems and s.admin_chat_id is None and s.github_repo == "owner/repo"
