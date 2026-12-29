"""Dropdown for choosing a search result."""

from typing import Optional

import discord

from music_bot.config import MAX_SEARCH_RESULTS, SELECTION_TIMEOUT
from music_bot.services.playback import connect_and_enqueue, start_next_track
from music_bot.services.youtube import get_stream_track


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
