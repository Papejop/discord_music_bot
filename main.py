import asyncio
import os
from collections import deque
from typing import Optional
from urllib.parse import parse_qs, urlparse

import discord
import yt_dlp
from discord.ext import commands
from dotenv import load_dotenv


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")

YTDLP_SEARCH_OPTIONS = {
    "quiet": True,
    "no_warnings": True,
    "extract_flat": True,
    "skip_download": True,
    "noplaylist": True,
}

YTDLP_STREAM_OPTIONS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": True,
    "noplaylist": True,
}

YTDLP_PLAYLIST_OPTIONS = {
    "quiet": True,
    "no_warnings": True,
    "extract_flat": "in_playlist",
    "skip_download": True,
    "noplaylist": False,
    "playlistend": 50,  # maximum songs taken from one playlist
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}

MAX_SEARCH_RESULTS = 5
MAX_QUEUE_DISPLAY = 10
SELECTION_TIMEOUT = 30
PLAYLIST_EMOJI = "📜"
PLAYLIST_REACTION_TIMEOUT = 10

# One queue and playback state per Discord server.
song_queues: dict[int, deque[dict]] = {}
loop_enabled: dict[int, bool] = {}
playback_locks: dict[int, asyncio.Lock] = {}


# ---------------------------------------------------------------------------
# Discord bot setup
# ---------------------------------------------------------------------------

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


# ---------------------------------------------------------------------------
# YouTube / yt-dlp helpers
# ---------------------------------------------------------------------------

def extract_info(query: str, options: dict) -> dict:
    """Run yt-dlp extraction. This function runs in a worker thread."""
    with yt_dlp.YoutubeDL(options) as ydl:
        return ydl.extract_info(query, download=False)


async def extract_info_async(query: str, options: dict) -> dict:
    """Run blocking yt-dlp work without blocking the Discord event loop."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, extract_info, query, options)


async def search_tracks(query: str) -> list[dict]:
    """Return up to five YouTube search results."""
    results = await extract_info_async(
        f"ytsearch{MAX_SEARCH_RESULTS}:{query}",
        YTDLP_SEARCH_OPTIONS,
    )
    return results.get("entries") or []


async def get_stream_track(url: str) -> dict:
    """Resolve a YouTube URL or selected search result to an audio stream."""
    info = await extract_info_async(url, YTDLP_STREAM_OPTIONS)
    if not info or not info.get("url"):
        raise RuntimeError("Could not retrieve an audio stream for that track.")

    return {
        "url": info["url"],
        "title": info.get("title") or "Untitled",
        "webpage_url": info.get("webpage_url") or url,
    }


# ---------------------------------------------------------------------------
# Queue and playback helpers
# ---------------------------------------------------------------------------

def get_queue(guild_id: int) -> deque:
    return song_queues.setdefault(guild_id, deque())


def get_playback_lock(guild_id: int) -> asyncio.Lock:
    return playback_locks.setdefault(guild_id, asyncio.Lock())


def add_to_queue(guild_id: int, track: dict, top: bool = False) -> None:
    """Add a track to the end of the queue, or to the front if top is True."""
    queue = get_queue(guild_id)
    if top:
        queue.appendleft(track)
    else:
        queue.append(track)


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

        if not voice_client.is_connected():
            return

        audio_source = discord.FFmpegOpusAudio(
            track["url"],
            executable="ffmpeg",
            **FFMPEG_OPTIONS,
        )

        def after_playback(error: Optional[Exception]) -> None:
            if error:
                print(f"Playback error for {track['title']}: {error}")

            elif loop_enabled.get(guild_id, False):
                queue.appendleft(track)

            future = asyncio.run_coroutine_threadsafe(
                start_next_track(voice_client, guild_id, text_channel),
                bot.loop,
            )

            def report_transition_error(done_future):
                try:
                    done_future.result()
                except Exception as exc:
                    print(f"Could not start the next track: {exc}")

            future.add_done_callback(report_transition_error)

        try:
            voice_client.play(audio_source, after=after_playback)
        except Exception:
            audio_source.cleanup()
            queue.appendleft(track)
            raise

    try:
        await text_channel.send(f"Now playing: **{track['title']}**")
    except discord.DiscordException as exc:
        print(f"Could not announce the track: {exc}")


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


# ---------------------------------------------------------------------------
# Playlists
# ---------------------------------------------------------------------------

async def get_playlist_tracks(url: str) -> list[dict]:
    """List a playlist's videos without resolving their audio streams yet."""
    info = await extract_info_async(url, YTDLP_PLAYLIST_OPTIONS)
    tracks = []

    for entry in info.get("entries") or []:
        title = entry.get("title") if entry else None
        if not title or title in ("[Deleted video]", "[Private video]"):
            continue

        tracks.append({
            "url": None,  # filled in just before playback
            "title": title,
            "webpage_url": f"https://www.youtube.com/watch?v={entry['id']}",
            "id": entry["id"],
        })

    return tracks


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


# ---------------------------------------------------------------------------
# Song selection dropdown
# ---------------------------------------------------------------------------

class TrackSelect(discord.ui.Select):
    def __init__(
        self,
        tracks: list[dict],
        top: bool = False,
    ):
        options = []

        for index, track in enumerate(tracks[:MAX_SEARCH_RESULTS]):
            title = (track.get("title") or "Untitled")[:100]
            uploader = (track.get("uploader") or "Unknown uploader")[:100]

            options.append(
                discord.SelectOption(
                    label=title,
                    description=uploader,
                    value=str(index),
                )
            )

        super().__init__(
            placeholder="Select a track",
            min_values=1,
            max_values=1,
            options=options,
        )

        self.tracks = tracks
        self.top = top

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)

        try:
            selected_track = self.tracks[int(self.values[0])]
            video_id = selected_track.get("id")
            webpage_url = selected_track.get("url")

            if video_id:
                webpage_url = f"https://www.youtube.com/watch?v={video_id}"

            if not webpage_url:
                raise RuntimeError("The selected result does not have a usable URL.")

            track = await get_stream_track(webpage_url)

            guild_id = interaction.guild_id
            if guild_id is None:
                raise RuntimeError("This command must be used in a server.")

            voice_client = await connect_and_enqueue(interaction, track, self.top)
            if voice_client is None:
                return

            if self.view and self.view.message:
                self.view.stop()  # stops the timeout from overwriting the message
                await self.view.message.edit(
                    content=f"Selected: **{track['title']}**",
                    view=None,
                )

            if voice_client.is_playing() or voice_client.is_paused():
                label = "Playing next" if self.top else "Added to queue"
                await interaction.followup.send(
                    f"{label}: **{track['title']}**",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    f"Starting: **{track['title']}**",
                    ephemeral=True,
                )
                await start_next_track(
                    voice_client,
                    guild_id,
                    interaction.channel,
                )

        except Exception as exc:
            await interaction.followup.send(
                f"Could not add that track: {exc}",
                ephemeral=True,
            )


class TrackSelectView(discord.ui.View):
    def __init__(
        self,
        tracks: list[dict],
        top: bool = False,
    ):
        super().__init__(timeout=SELECTION_TIMEOUT)
        self.add_item(TrackSelect(tracks, top))
        self.message: Optional[discord.Message] = None

    async def on_timeout(self) -> None:
        for item in self.children:
            item.disabled = True

        if self.message:
            try:
                await self.message.edit(
                    content="Track selection expired. Run the command again.",
                    view=self,
                )
            except (discord.NotFound, discord.Forbidden):
                pass


# ---------------------------------------------------------------------------
# Slash commands
# ---------------------------------------------------------------------------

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


@bot.tree.command(name="skip", description="Skip the current track.")
async def skip(interaction: discord.Interaction) -> None:
    await interaction.response.defer(ephemeral=True)

    voice_client = interaction.guild.voice_client if interaction.guild else None

    if voice_client is None or not (
        voice_client.is_playing() or voice_client.is_paused()
    ):
        await interaction.followup.send(
            "Nothing is currently playing.",
            ephemeral=True,
        )
        return

    # Turn looping off so the skipped track is not replayed.
    loop_enabled[interaction.guild_id] = False
    voice_client.stop()
    await interaction.followup.send("Skipped the current track.", ephemeral=True)


@bot.tree.command(name="queue", description="Show the upcoming tracks.")
async def queue_command(interaction: discord.Interaction) -> None:
    guild_id = interaction.guild_id
    if guild_id is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return

    queue = get_queue(guild_id)
    if not queue:
        await interaction.response.send_message(
            "The queue is empty.",
            ephemeral=True,
        )
        return

    embed = discord.Embed(
        title="Music Queue",
        color=discord.Color.blue(),
    )

    entries = [
        f"**{index}.** {track['title']}"
        for index, track in enumerate(list(queue)[:MAX_QUEUE_DISPLAY], start=1)
    ]

    embed.description = "\n".join(entries)

    if len(queue) > MAX_QUEUE_DISPLAY:
        embed.set_footer(
            text=f"{len(queue) - MAX_QUEUE_DISPLAY} more track(s) in the queue."
        )

    await interaction.response.send_message(embed=embed, ephemeral=True)


@bot.tree.command(name="loop", description="Toggle looping of the current track.")
async def loop_command(interaction: discord.Interaction) -> None:
    guild_id = interaction.guild_id
    if guild_id is None:
        await interaction.response.send_message(
            "This command can only be used in a server.",
            ephemeral=True,
        )
        return

    voice_client = interaction.guild.voice_client if interaction.guild else None
    if voice_client is None or not (
        voice_client.is_playing() or voice_client.is_paused()
    ):
        await interaction.response.send_message(
            "There is no track currently playing.",
            ephemeral=True,
        )
        return

    enabled = not loop_enabled.get(guild_id, False)
    loop_enabled[guild_id] = enabled

    status = "enabled" if enabled else "disabled"
    await interaction.response.send_message(
        f"Track looping {status}.",
        ephemeral=True,
    )


# ---------------------------------------------------------------------------
# Bot lifecycle
# ---------------------------------------------------------------------------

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


if __name__ == "__main__":
    if not DISCORD_TOKEN:
        raise RuntimeError("DISCORD_TOKEN is missing from the environment or .env file.")

    bot.run(DISCORD_TOKEN)
