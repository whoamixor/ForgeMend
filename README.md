# ForgeMend

Telegram bot that generates responsive web UIs with a multi-provider AI fallback chain and builds Android APKs
(Capacitor) through GitHub Actions. Runs as a single process: `web: python bot.py` (Railway).

## Layout

```text
bot.py                    entry point: logging, config check, health server (/health), polling or webhook
config.py                 settings from env (never crashes on missing optional keys)
handlers/                 commands.py, admin.py (keys), callbacks.py, documents.py, flows.py (AI + build flows)
services/                 ai_service.py, apk_builder.py, config_store.py, quality_validator.py, self_healer.py
middlewares/              throttling.py, logging.py
utils/                    env.py (sanitizing), validators.py, session.py, formatters.py, progress.py, ui.py
ci/                       build-apk.yml (source of truth), configure_android.py, safe_extract.py
.github/workflows/        main.yml (CI), build-apk.yml (must equal ci/build-apk.yml)
tests/                    pytest suite
```

## Configuration

Required: `BOT_TOKEN`. Recommended: `ADMIN_CHAT_ID`, `GITHUB_TOKEN`, `GITHUB_REPO` (owner/repo), and at least one AI key
(`GEMINI_API_KEY` primary, `GROQ_API_KEY` fallback). Models: Gemini `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-4-hydrogen`;
Groq `openai/gpt-oss-120b`, `openai/gpt-oss-20b`. Override with `GEMINI_MODELS` / `GROQ_MODELS` (comma separated) if IDs change.
Keys are sanitized: whitespace, newlines and a pasted `Bearer ` prefix are removed; placeholders such as `...` count as unset.

### Admin commands (private chat with `ADMIN_CHAT_ID` only)

| Command | Effect |
|---|---|
| `/keys` (`/config`) | list managed keys, masked, with buttons to set each |
| `/setkey NAME value` | validate, apply immediately and save; your message is deleted and only a masked value is echoed |
| `/delkey NAME` | remove a runtime override |
| `/status` | live provider checks, GitHub repo/workflow check, config store state |
| `/myid` | anyone: shows their Telegram id (to fill `ADMIN_CHAT_ID`) |

Runtime changes are saved to `$RAILWAY_VOLUME_MOUNT_PATH/forgemend_config.json` (or `CONFIG_STORE_PATH`, default `./data/`).
Without a volume Railway's disk is ephemeral and the change is lost on redeploy; set the variable in Railway as well.
`BOT_TOKEN` is not changeable from chat. Stored secrets are plaintext on the volume (file mode 600).

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
```
