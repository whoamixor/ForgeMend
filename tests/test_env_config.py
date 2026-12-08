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


@pytest.mark.parametrize("raw,expected", [
    ("Bearer abc12345", "abc12345"), ("bearer   abc12345\r\n", "abc12345"), ("Authorization: Bearer abc12345", "abc12345"),
    ("abc\r\n12345", "abc12345"), ("  gsk_abcdef\n", "gsk_abcdef"), ("bearerlike123", "bearerlike123"),
    ("Bearer ", None), ("Bearer", None), ("\r\n", None), ("Bearer ...", None), ("tok\u00e9n", None),
])
def test_clean_secret(raw, expected):
    assert env.clean_secret(raw) == expected


def test_auth_headers_never_illegal():
    assert env.auth_headers("Bearer  tok12345\n") == {"Authorization": "Bearer tok12345"}
    for bad in (None, "", "Bearer ", "  ", "..."):
        with pytest.raises(ValueError):
            env.auth_headers(bad)


def test_mask():
    assert env.mask_secret("gsk_abcdefghijklMBZS") == "gsk_...MBZS"
    assert env.mask_secret("short") == "*****" and env.mask_secret(None) == "(not set)"


async def test_github_builder_sanitizes_token(monkeypatch):
    from services import apk_builder as ab
    b = ab.ApkBuilderService(token="Bearer ghp_abc12345\r\n", repo="https://github.com/o/r.git")
    assert b._headers()["Authorization"] == "Bearer ghp_abc12345" and b.repo == "o/r"
    b2 = ab.ApkBuilderService(token="Bearer ", repo="o/r")
    assert not b2.configured
    with pytest.raises(ab.GitHubError, match="not configured"):
        await b2.dispatch("x", ab.BuildOptions("X", "com.a.b"))
    b2.token = "x"  # configured flag aside, header builder must not raise illegal header
    b2.token = "Bearer "
    with pytest.raises(ab.GitHubError, match="empty or invalid"):
        b2._headers()
