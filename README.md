# Telegram App Builder Bot

Production-grade Telegram bot architecture for generating code with multi-provider AI fallback and building Android APKs via Capacitor and GitHub Actions.

## Architecture Overview

```text
telegram-app-builder-bot/
├── bot.py                    # Entry point (webhook + polling fallback)
├── config.py                 # Pydantic settings
├── requirements.txt
├── Procfile
├── .env.example
├── services/
│   ├── ai_service.py         # Multi-provider fallback (OmniRoute-style)
│   ├── apk_builder.py        # GitHub Actions trigger + artifact fetch
│   ├── self_healer.py        # Error recovery & admin alerts
│   └── quality_validator.py  # Pre-build HTML/JS/CSS validation
├── handlers/
│   ├── commands.py           # /start, /help, /build, /ai
│   ├── callbacks.py          # Inline menu callbacks
│   └── documents.py          # ZIP upload handling
├── middlewares/
│   ├── throttling.py         # Rate limiting (SlidingWindow)
│   └── logging.py            # Structured JSON logs
├── utils/
│   ├── ui.py                 # Professional keyboards & animations
│   └── formatters.py         # Markdown/HTML safe formatting
└── .github/
    └── workflows/
        └── build-apk.yml     # Capacitor build + quality gate
```
