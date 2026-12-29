"""Per-server queues, loop settings and playback locks."""

import asyncio
from collections import deque


# One queue and playback state per Discord server.
song_queues: dict[int, deque[dict]] = {}
loop_enabled: dict[int, bool] = {}
playback_locks: dict[int, asyncio.Lock] = {}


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
