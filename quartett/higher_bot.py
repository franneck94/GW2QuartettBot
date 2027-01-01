"""Higher or Lower in Discord."""

from __future__ import annotations

import asyncio
from pathlib import Path

import discord
from discord import app_commands

from quartett import pictures
from quartett.deck import CATEGORIES
from quartett.deck import Card
from quartett.deck import find_decks
from quartett.game import RuleError
from quartett.higher import HigherLower
from quartett.ui import COLOR
from quartett.ui import ChannelSession
from quartett.ui import SafeView
from quartett.ui import check_permissions
from quartett.ui import open_thread
from quartett.ui import picture_file
from quartett.ui import remove_buttons
from quartett.ui import tell


# by the name in the command
STATS = {
    "Total kills": "kills",
    "Overall rank": "overall rank",
    **{f"{category} rank": f"{category} rank" for category in CATEGORIES},
}


def describe(card: Card, stat: str) -> str:
    value = card.trait(stat)
    if stat == "kills":
        value = f"{int(value):,}"
    name = discord.utils.escape_markdown(card.name)
    return f"**{card.code}** {name}: {stat} **{value}**"


class Session(ChannelSession):
    def __init__(
        self, channel: discord.abc.Messageable, game: HigherLower, host: int
    ) -> None:
        super().__init__(channel)
        self.game = game
        self.host = host


class HigherGames:
    """All running games, one per channel."""

    def __init__(self, cards_path: Path) -> None:
        self.cards_path = cards_path
        self.sessions: dict[int, Session] = {}

    def session_of(self, interaction: discord.Interaction) -> Session:
        session = self.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError(
                "There is no game in this channel. Start one with "
                "`/higher start`."
            )
        return session

    def end(self, session: Session) -> None:
        session.is_closed = True
        self.sessions.pop(session.channel.id, None)

    async def post_table(self, session: Session, event: str) -> None:
        game = session.game
        event += f"\n\nStreak: **{game.streak}**"
        options: dict[str, object] = {}
        if game.is_over:
            self.end(session)
            event += "\n🏁 The game is over."
        else:
            event += f"\nHas the next card a higher or lower {game.stat}?"
            options["view"] = HigherView(self)
        card = await asyncio.to_thread(pictures.draw_card, game.card)
        embed = discord.Embed(
            title="Higher or Lower", description=event, color=COLOR
        )
        embed.set_image(url="attachment://card.jpg")
        message = await session.channel.send(
            embed=embed,
            files=[picture_file(card, "card.jpg")],
            **options,
        )
        await remove_buttons(session)
        if not game.is_over:
            session.message_id = message.id


class HigherView(SafeView):
    """Without a state, so that old buttons still answer after a restart."""

    def __init__(self, games: HigherGames) -> None:
        super().__init__(timeout=None)
        self.games = games

    @discord.ui.button(
        label="Higher",
        style=discord.ButtonStyle.success,
        custom_id="higher:higher",
    )
    async def higher(
        self, interaction: discord.Interaction, _: discord.ui.Button[HigherView]
    ) -> None:
        await self._guess(interaction, True)

    @discord.ui.button(
        label="Lower",
        style=discord.ButtonStyle.danger,
        custom_id="higher:lower",
    )
    async def lower(
        self, interaction: discord.Interaction, _: discord.ui.Button[HigherView]
    ) -> None:
        await self._guess(interaction, False)

    async def _guess(
        self, interaction: discord.Interaction, is_higher: bool
    ) -> None:
        session = self.games.session_of(interaction)
        await interaction.response.defer()
        async with session.lock:
            # two clicks at once must not guess a card that nobody has seen
            clicked = interaction.message and interaction.message.id
            if session.is_closed or clicked != session.message_id:
                await tell(interaction, "This card was guessed already.")
                return
            is_right = session.game.guess(is_higher)
            who = discord.utils.escape_markdown(interaction.user.display_name)
            guess = "higher" if is_higher else "lower"
            result = "✅ Right!" if is_right else "❌ Wrong."
            await self.games.post_table(
                session,
                f"**{who}** said {guess}. {result}\n"
                f"{describe(session.game.card, session.game.stat)}",
            )


@app_commands.guild_only()
class HigherCommands(app_commands.Group):
    def __init__(self, games: HigherGames) -> None:
        super().__init__(
            name="higher", description="Higher or lower than the last card?"
        )
        self.games = games

    @app_commands.command(description="Starts a game in this channel")
    @app_commands.describe(value="What to compare, total kills if left empty")
    @app_commands.choices(
        value=[app_commands.Choice(name=n, value=v) for n, v in STATS.items()]
    )
    async def start(
        self, interaction: discord.Interaction, value: str = "kills"
    ) -> None:
        channel = interaction.channel
        if channel is None or channel.id in self.games.sessions:
            raise RuleError("There is already a game in this channel.")
        check_permissions(interaction)
        decks = find_decks(self.games.cards_path)
        if not decks:
            raise RuleError("There are no cards. Check `CARDS_DIR` of the bot.")
        cards = [c for quartet in decks[0].quartets.values() for c in quartet]
        game = HigherLower(cards, value)
        channel = await open_thread(
            interaction, f"Higher or Lower: {interaction.user.display_name}"
        )
        session = Session(channel, game, interaction.user.id)
        self.games.sessions[channel.id] = session
        try:
            await interaction.response.send_message(
                f"A game of Higher or Lower starts in {channel.mention}."
            )
            async with session.lock:
                await self.games.post_table(
                    session, describe(game.card, game.stat)
                )
        except discord.HTTPException:
            self.games.end(session)
            raise

    @app_commands.command(description="Shows the game again")
    async def table(self, interaction: discord.Interaction) -> None:
        session = self.games.session_of(interaction)
        await interaction.response.defer(ephemeral=True)
        async with session.lock:
            if not session.is_closed:
                game = session.game
                await self.games.post_table(
                    session, describe(game.card, game.stat)
                )
        await tell(interaction, "Here it is.")

    @app_commands.command(description="Ends the game")
    async def stop(self, interaction: discord.Interaction) -> None:
        session = self.games.session_of(interaction)
        if (
            interaction.user.id != session.host
            and not interaction.permissions.manage_messages
        ):
            raise RuleError("Only whoever started the game can do this.")
        self.games.end(session)
        await interaction.response.send_message("The game was stopped.")
        async with session.lock:
            await remove_buttons(session)
