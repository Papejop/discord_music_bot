"""The /queue command."""

import discord

from music_bot.client import bot
from music_bot.config import MAX_QUEUE_DISPLAY
from music_bot.services.state import get_queue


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
