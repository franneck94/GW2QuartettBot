"""What all games need to talk to Discord."""

from __future__ import annotations

from io import BytesIO
import logging
from typing import Any

import discord
from discord import app_commands

from quartett.game import RuleError


log = logging.getLogger(__name__)

COLOR = discord.Color.gold()
PERMISSIONS = discord.Permissions(
    view_channel=True,
    send_messages=True,
    send_messages_in_threads=True,
    embed_links=True,
    attach_files=True,
    read_message_history=True,
)


def picture_file(content: bytes, name: str) -> discord.File:
    return discord.File(BytesIO(content), name)


def check_permissions(interaction: discord.Interaction) -> None:
    unused = (
        "send_messages"
        if isinstance(interaction.channel, discord.Thread)
        else "send_messages_in_threads"
    )
    missing = [
        name.replace("_", " ")
        for name, is_needed in PERMISSIONS
        if is_needed
        and not getattr(interaction.app_permissions, name)
        and name != unused
    ]
    if missing:
        raise RuleError(f"I need these permissions here: {', '.join(missing)}.")


async def tell(interaction: discord.Interaction, text: str) -> None:
    """A message that only this user can see."""
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


async def report_error(
    interaction: discord.Interaction, error: Exception
) -> None:
    if isinstance(error, app_commands.CommandInvokeError):
        error = error.original
    if isinstance(error, RuleError):
        text = str(error)
    else:
        log.error("An interaction failed", exc_info=error)
        text = "That did not work. The `table` command shows the game again."
    try:
        await tell(interaction, text)
    except discord.HTTPException:
        log.warning("The user could not be told about the error")


class SafeView(discord.ui.View):
    async def on_error(
        self,
        interaction: discord.Interaction,
        error: Exception,
        item: discord.ui.Item[Any],
    ) -> None:
        del item
        await report_error(interaction, error)
