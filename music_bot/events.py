"""Bot startup and event handlers. Importing this module registers them."""

import discord

from music_bot.client import bot
from music_bot.services.state import get_queue, loop_enabled


async def setup_hook() -> None:
    """Sync slash commands once at startup."""
    try:
        synced = await bot.tree.sync()
        print(f"Synced {len(synced)} slash command(s).")
    except discord.DiscordException as exc:
        print(f"Could not synchronize slash commands: {exc}")


bot.setup_hook = setup_hook


@bot.event
async def on_ready() -> None:
    print(f"Logged in as {bot.user}.")


@bot.event
async def on_voice_state_update(member, before, after) -> None:
    """Forget the queue and loop setting when the bot leaves voice."""
    if bot.user is None or member.id != bot.user.id or after.channel is not None:
        return

    # Skip if the bot has already reconnected.
    if member.guild.voice_client and member.guild.voice_client.is_connected():
        return

    get_queue(member.guild.id).clear()
    loop_enabled[member.guild.id] = False
