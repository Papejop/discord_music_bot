"""Settings and constants."""

import os

from dotenv import load_dotenv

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
