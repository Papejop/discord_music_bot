"""Reaction prompt for adding the rest of a playlist."""

import asyncio
from urllib.parse import parse_qs, urlparse

import discord

from music_bot.client import bot
from music_bot.config import PLAYLIST_EMOJI, PLAYLIST_REACTION_TIMEOUT
from music_bot.services.playback import connect_to_user_channel, start_next_track
from music_bot.services.state import get_playback_lock, get_queue


async def offer_playlist(
    interaction: discord.Interaction,
    playlist: list[dict],
    first_track: dict,
    top: bool,
) -> None:
    """Queue the rest of the playlist if the requester reacts in time."""
    first_id = parse_qs(urlparse(first_track["webpage_url"]).query).get("v", [""])[0]
    rest = [track for track in playlist if track["id"] != first_id]
    if not rest:
        return

    message = await interaction.channel.send(
        f"{interaction.user.mention} react with {PLAYLIST_EMOJI} within "
        f"{PLAYLIST_REACTION_TIMEOUT} seconds to add {len(rest)} more song(s) "
        "from this playlist."
    )
    await message.add_reaction(PLAYLIST_EMOJI)

    def is_wanted(payload: discord.RawReactionActionEvent) -> bool:
        return (
            payload.message_id == message.id
            and payload.user_id == interaction.user.id
            and str(payload.emoji) == PLAYLIST_EMOJI
        )

    try:
        await bot.wait_for(
            "raw_reaction_add",
            check=is_wanted,
            timeout=PLAYLIST_REACTION_TIMEOUT,
        )
    except asyncio.TimeoutError:
        await message.delete()
        return

    async with get_playback_lock(interaction.guild_id):
        voice_client = await connect_to_user_channel(interaction)
        if voice_client is None:
            return

        queue = get_queue(interaction.guild_id)
        if top:
            # Keep playlist order: go right after the first song if it is waiting.
            items = list(queue)
            position = next(
                (i + 1 for i, item in enumerate(items) if item is first_track), 0
            )
            items[position:position] = rest
            queue.clear()
            queue.extend(items)
        else:
            queue.extend(rest)

    await message.edit(content=f"Added {len(rest)} song(s) from the playlist.")
    await start_next_track(voice_client, interaction.guild_id, interaction.channel)
