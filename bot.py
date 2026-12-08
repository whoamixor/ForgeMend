"""Railway entry point (`web: python bot.py`). The application lives in the bot/ package."""
import asyncio
import sys

from bot.app import main

if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        pass
