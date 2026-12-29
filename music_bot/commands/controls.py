"""The /skip and /loop commands."""

import discord

from music_bot.client import bot
from music_bot.services.state import loop_enabled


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
