"""Single source of truth for AI provider models. Active IDs only."""

CHAIN = ["gemini", "groq"]

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"

GEMINI_MODELS = ["gemini-3-flash-preview", "gemini-3.1-flash-lite-preview"]
GROQ_MODELS = ["meta-llama/llama-4-scout-17b-16e-instruct", "openai/gpt-oss-120b"]

PROVIDER_SPECS = {
    "gemini": {"label": "Gemini", "url": GEMINI_URL, "models": GEMINI_MODELS, "key_env": "GEMINI_API_KEY"},
    "groq": {"label": "Groq", "url": GROQ_URL, "models": GROQ_MODELS, "key_env": "GROQ_API_KEY"},
}

ALL_MODEL_IDS = GEMINI_MODELS + GROQ_MODELS
