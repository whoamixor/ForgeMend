"""Single source of truth for AI provider models. Active IDs only.

Override with GEMINI_MODELS / GROQ_MODELS (comma-separated, first is tried first).
"""
import os


def _models(env: str, default: list) -> list:
    raw = (os.environ.get(env) or "").strip()
    items = [m.strip() for m in raw.split(",") if m.strip()]
    return items or list(default)


CHAIN = ["gemini", "groq"]

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

GEMINI_MODELS = _models("GEMINI_MODELS", ["gemini-3-flash-preview", "gemini-3.1-flash-lite-preview"])
GROQ_MODELS = _models("GROQ_MODELS", ["openai/gpt-oss-120b", "openai/gpt-oss-20b"])

PROVIDER_SPECS = {
    "gemini": {"label": "Gemini", "url": GEMINI_URL, "models": GEMINI_MODELS, "key_env": "GEMINI_API_KEY"},
    "groq": {"label": "Groq", "url": GROQ_URL, "models": GROQ_MODELS, "key_env": "GROQ_API_KEY"},
}

ALL_MODEL_IDS = GEMINI_MODELS + GROQ_MODELS
