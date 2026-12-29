"""The /play and /playtop commands."""

from urllib.parse import parse_qs, urlparse

import discord

from music_bot.client import bot
from music_bot.services.playback import (
    connect_and_enqueue,
    connect_to_user_channel,
    start_next_track,
)
from music_bot.services.youtube import (
    get_playlist_tracks,
    get_stream_track,
    search_tracks,
)
from music_bot.ui.playlist_offer import offer_playlist
from music_bot.ui.track_select import TrackSelectView


async def handle_play(
    interaction: discord.Interaction,
    song_query: str,
    top: bool = False,
) -> None:
    """Shared logic for /play and /playtop."""
    await interaction.response.defer()

    # Join right away so the user gets quick feedback.
    if await connect_to_user_channel(interaction) is None:
        return

    try:
        if song_query.startswith(("https://", "http://")):
            url_parts = urlparse(song_query)
            playlist = []
            first_url = song_query

            if "list" in parse_qs(url_parts.query):
                try:
                    playlist = await get_playlist_tracks(song_query)
                except Exception as exc:
                    print(f"Could not read the playlist: {exc}")

                # A pure playlist link has no single video, so use the first one.
                if url_parts.path == "/playlist" and playlist:
                    first_url = playlist[0]["webpage_url"]

            track = await get_stream_track(first_url)
            guild_id = interaction.guild_id
            if guild_id is None:
                raise RuntimeError("This command must be used in a server.")

            voice_client = await connect_and_enqueue(interaction, track, top)
            if voice_client is None:
                return

            if voice_client.is_playing() or voice_client.is_paused():
                label = "Playing next" if top else "Added to queue"
                await interaction.followup.send(f"{label}: **{track['title']}**")
            else:
                await interaction.followup.send(f"Starting: **{track['title']}**")
                await start_next_track(
                    voice_client,
                    guild_id,
                    interaction.channel,
                )

            if playlist:
                try:
                    await offer_playlist(interaction, playlist, track, top)
                except discord.DiscordException as exc:
                    print(f"Could not offer the playlist: {exc}")
            return

        tracks = await search_tracks(song_query)
        if not tracks:
            await interaction.followup.send("No search results found.")
            return

        view = TrackSelectView(tracks, top)
        message = await interaction.followup.send(
            "Select a track:",
            view=view,
            wait=True,
        )
        view.message = message

    except Exception as exc:
        await interaction.followup.send(f"Could not play that track: {exc}")


@bot.tree.command(name="play", description="Search for and play a track.")
async def play(interaction: discord.Interaction, song_query: str) -> None:
    await handle_play(interaction, song_query)


@bot.tree.command(name="playtop", description="Play a track next.")
async def playtop(interaction: discord.Interaction, song_query: str) -> None:
    await handle_play(interaction, song_query, top=True)
