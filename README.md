# ForgeMend: Telegram AI code + APK builder bot

Generates/debugs code with a multi-provider AI fallback chain and builds Android APKs from HTML projects via Capacitor on GitHub Actions.

## Run
```bash
pip install -r requirements.txt
cp .env.example .env   # fill values
python bot.py          # long polling; set WEBHOOK_URL for webhook mode
pip install -r requirements-dev.txt && pytest
```
Railway: start command `python bot.py` (the Procfile has a single `web:` process). The bot serves `/` (status page) and `/health` on `$PORT`.

## AI providers
Order: Gemini, Groq, NVIDIA NIM, iFlow, Qwen, Kiro (only with `KIRO_BASE_URL`). Providers whose key is empty, whitespace or a placeholder (`...`) are skipped. 401/403 skip the provider, 404 tries the provider's next model, 429 moves on, timeouts retry once. Full reasons are logged; users see a short message. Override models with `<PREFIX>_MODEL`, endpoints with `<PREFIX>_BASE_URL`.

## APK builds
Bot uploads `builds/<id>.zip`, dispatches `.github/workflows/build-apk.yml` (run-name `Build APK <id>`), follows progress step by step, then sends the APK in chat and links the GitHub release. Options: app name, package (`com.example.app`), version name/code, orientation, theme color, permissions, optional `icon.png`/`splash.png` in the zip root, offline fallback page. Debug-signed APKs only.

**Important:** GitHub apps cannot push workflow files, so copy `ci/build-apk.yml` to `.github/workflows/build-apk.yml` yourself (the bot sends inputs the old workflow does not declare).

GitHub token needs Contents RW + Actions RW on `GITHUB_REPO` (`owner/repo`), and the workflow file must exist on `GITHUB_REF`. Run `/status` as admin to check AI keys and GitHub access.
