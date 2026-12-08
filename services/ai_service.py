"""Compatibility shim: the AI chain lives in bot.providers (Gemini -> Groq)."""
from bot.providers import (  # noqa: F401
    CODE_SYSTEM_PROMPT,
    DEBUG_SYSTEM_PROMPT,
    AIResult,
    ProviderError,
    ask,
    check_providers,
    classify_status,
    configured_providers,
    extract_code,
    generate_text,
    provider_specs,
)

AIError = ProviderError
PROVIDERS = provider_specs()
