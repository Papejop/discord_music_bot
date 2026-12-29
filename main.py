"""Entry point: run `python main.py` to start the bot."""

from music_bot import commands, events  # noqa: F401  (importing registers them)
from music_bot.client import bot
from music_bot.config import DISCORD_TOKEN


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is missing from the environment or .env file.")

    bot.run(DISCORD_TOKEN)
