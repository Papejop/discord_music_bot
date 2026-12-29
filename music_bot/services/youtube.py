"""YouTube lookups through yt-dlp."""

import asyncio

import yt_dlp

from music_bot.config import (
    MAX_SEARCH_RESULTS,
    YTDLP_PLAYLIST_OPTIONS,
    YTDLP_SEARCH_OPTIONS,
    YTDLP_STREAM_OPTIONS,
)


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
