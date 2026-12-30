"""Voice connections and track playback."""

import asyncio
from typing import Optional

import discord

from music_bot.client import bot
from music_bot.config import FFMPEG_OPTIONS
from music_bot.services.state import (
    add_to_queue,
    get_playback_lock,
    get_queue,
    loop_enabled,
)
from music_bot.services.youtube import get_stream_track


class TrackAudio(discord.FFmpegOpusAudio):
    """FFmpeg audio that counts packets, so silent failures can be detected."""

    packets_read = 0

    def read(self) -> bytes:
        data = super().read()
        if data:
            self.packets_read += 1
        return data


async def send_message(text_channel, content: str) -> None:
    """Send a status message without letting a failure interrupt playback."""
    try:
        await text_channel.send(content)
    except discord.DiscordException as exc:
        print(f"Could not send a message: {exc}")


async def start_next_track(
    voice_client: discord.VoiceClient,
    guild_id: int,
    text_channel,
) -> None:
    """Start the next queued track if the voice client is idle."""
    async with get_playback_lock(guild_id):
        if not voice_client.is_connected():
            return

        if voice_client.is_playing() or voice_client.is_paused():
            return

        queue = get_queue(guild_id)

        while True:
            if not queue:
                loop_enabled[guild_id] = False
                await voice_client.disconnect()
                return

            track = queue.popleft()

            # Stream links expire, so fetch a fresh one right before playing.
            try:
                track = await get_stream_track(track["webpage_url"])
                break
            except Exception as exc:
                print(f"Could not load {track['title']}: {exc}")
                if track["url"]:
                    break  # try the older link
                await send_message(
                    text_channel,
                    f"Could not load **{track['title']}**, skipping it.",
                )

        if not voice_client.is_connected():
            return

        audio_source = TrackAudio(
            track["url"],
            executable="ffmpeg",
            **FFMPEG_OPTIONS,
        )

        async def advance(failed: bool) -> None:
            """Report the finished track if it failed, then start the next one."""
            if failed:
                await send_message(
                    text_channel,
                    f"Could not play **{track['title']}**.",
                )

            try:
                await start_next_track(voice_client, guild_id, text_channel)
            except Exception as exc:
                print(f"Could not start the next track: {exc}")
                await send_message(text_channel, "Could not start the next track.")

        def after_playback(error: Optional[Exception]) -> None:
            # FFmpeg failures such as a 403 do not set error: the audio is just empty.
            failed = error is not None or audio_source.packets_read == 0

            if failed:
                reason = error or "FFmpeg produced no audio"
                print(f"Playback error for {track['title']}: {reason}")
            elif loop_enabled.get(guild_id, False):
                queue.appendleft(track)

            asyncio.run_coroutine_threadsafe(advance(failed), bot.loop)

        try:
            voice_client.play(audio_source, after=after_playback)
        except Exception:
            audio_source.cleanup()
            queue.appendleft(track)
            raise

    await send_message(text_channel, f"Now playing: **{track['title']}**")


async def connect_to_user_channel(
    interaction: discord.Interaction,
) -> Optional[discord.VoiceClient]:
    """Connect to the user's voice channel or move the existing connection."""
    if interaction.guild is None:
        await interaction.followup.send(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return None

    if not interaction.user.voice or not interaction.user.voice.channel:
        await interaction.followup.send(
            "Join a voice channel before using this command.",
            ephemeral=True,
        )
        return None

    voice_channel = interaction.user.voice.channel
    voice_client = interaction.guild.voice_client

    try:
        if voice_client is None:
            voice_client = await voice_channel.connect()
        elif voice_client.channel != voice_channel:
            await voice_client.move_to(voice_channel)
    except (discord.DiscordException, asyncio.TimeoutError) as exc:
        await interaction.followup.send(
            f"Could not connect to the voice channel: {exc}",
            ephemeral=True,
        )
        return None

    return voice_client


async def connect_and_enqueue(
    interaction: discord.Interaction,
    track: dict,
    top: bool,
) -> Optional[discord.VoiceClient]:
    """Reconnect if needed and queue the track, without racing a disconnect."""
    async with get_playback_lock(interaction.guild_id):
        voice_client = await connect_to_user_channel(interaction)
        if voice_client is not None:
            add_to_queue(interaction.guild_id, track, top)
        return voice_client
