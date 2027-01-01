"""Draft Duel in Discord."""

from __future__ import annotations

import asyncio
from pathlib import Path

import discord
from discord import app_commands

from quartett import pictures
from quartett.deck import CATEGORIES
from quartett.deck import find_decks
from quartett.draft import TEAM_SIZE
from quartett.draft import Draft
from quartett.game import RuleError
from quartett.ui import COLOR
from quartett.ui import ChannelSession
from quartett.ui import SafeView
from quartett.ui import check_permissions
from quartett.ui import open_thread
from quartett.ui import picture_file
from quartett.ui import remove_buttons
from quartett.ui import tell


class Session(ChannelSession):
    def __init__(
        self,
        channel: discord.abc.Messageable,
        game: Draft,
        names: dict[int, str],
    ) -> None:
        super().__init__(channel)
        self.game = game
        self.names = names

    def name(self, player: int) -> str:
        return f"**{discord.utils.escape_markdown(self.names[player])}**"


def describe_result(session: Session) -> str:
    game = session.game
    first, second = game.players
    text = f"\n\n{session.name(first)} : {session.name(second)}"
    for category in CATEGORIES:
        a, b = game.totals(category)
        mark = "◀" if a > b else "▶" if b > a else "="
        text += f"\n{category}: {a} {mark} {b}"
    if game.winner is None:
        return text + "\n\n🤝 It's a draw."
    return text + f"\n\n🏆 {session.name(game.winner)} wins!"


class DraftGames:
    """All running duels, one per channel."""

    def __init__(self, cards_path: Path) -> None:
        self.cards_path = cards_path
        self.sessions: dict[int, Session] = {}

    def session_of(self, interaction: discord.Interaction) -> Session:
        session = self.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError(
                "There is no duel in this channel. Start one with "
                "`/draft start`."
            )
        if interaction.user.id not in session.names:
            raise RuleError("You are not in this duel.")
        return session

    def end(self, session: Session) -> None:
        session.is_closed = True
        self.sessions.pop(session.channel.id, None)

    async def post_table(self, session: Session, event: str) -> None:
        game = session.game
        for player in game.players:
            team = ", ".join(c.code for c in game.teams[player]) or "-"
            event += f"\n{session.name(player)}: {team}"
        options: dict[str, object] = {}
        if game.is_finished:
            self.end(session)
            event += describe_result(session)
            # one row per team, in the order of the names
            cards = [c for p in game.players for c in game.teams[p]]
            board = await asyncio.to_thread(
                pictures.draw_board, cards, (), TEAM_SIZE
            )
        else:
            event += f"\n\nIt's the turn of {session.name(game.current)}."
            options["view"] = DraftView(self, session)
            options["content"] = f"<@{game.current}>"
            options["allowed_mentions"] = discord.AllowedMentions(
                users=[discord.Object(game.current)]
            )
            taken = [c for c in game.pool if c not in game.open_cards]
            board = await asyncio.to_thread(
                pictures.draw_board, game.pool, taken
            )
        embed = discord.Embed(
            title="Draft Duel", description=event, color=COLOR
        )
        embed.set_image(url="attachment://board.jpg")
        message = await session.channel.send(
            embed=embed,
            files=[picture_file(board, "board.jpg")],
            **options,
        )
        await remove_buttons(session)
        if not game.is_finished:
            session.message_id = message.id


class DraftView(SafeView):
    """The list of open cards. Without a session only to answer old lists."""

    def __init__(
        self, games: DraftGames, session: Session | None = None
    ) -> None:
        super().__init__(timeout=None)
        self.games = games
        cards = session.game.open_cards if session else []
        self.select: discord.ui.Select[DraftView] = discord.ui.Select(
            placeholder="Draft a card",
            custom_id="draft:pick",
            options=[
                discord.SelectOption(
                    label=f"{c.code} {c.name}"[:100], value=c.code
                )
                for c in cards
            ]
            or [discord.SelectOption(label="-")],
        )
        self.select.callback = self._pick  # type: ignore[method-assign]
        self.add_item(self.select)

    async def _pick(self, interaction: discord.Interaction) -> None:
        session = self.games.session_of(interaction)
        await interaction.response.defer()
        async with session.lock:
            if session.is_closed:
                return
            try:
                card = session.game.pick(
                    interaction.user.id, self.select.values[0]
                )
            except RuleError as error:
                await tell(interaction, str(error))
                return
            name = discord.utils.escape_markdown(card.name)
            await self.games.post_table(
                session,
                f"{session.name(interaction.user.id)} takes "
                f"**{card.code}** {name}.\n",
            )


@app_commands.guild_only()
class DraftCommands(app_commands.Group):
    def __init__(self, games: DraftGames) -> None:
        super().__init__(name="draft", description="Draft five cards and duel")
        self.games = games

    @app_commands.command(description="Starts a duel against somebody")
    async def start(
        self, interaction: discord.Interaction, opponent: discord.Member
    ) -> None:
        channel = interaction.channel
        if channel is None or channel.id in self.games.sessions:
            raise RuleError("There is already a duel in this channel.")
        if opponent.bot or opponent.id == interaction.user.id:
            raise RuleError("Choose somebody else to play against.")
        check_permissions(interaction)
        decks = find_decks(self.games.cards_path)
        if not decks:
            raise RuleError("There are no cards. Check `CARDS_DIR` of the bot.")
        cards = [c for quartet in decks[0].quartets.values() for c in quartet]
        game = Draft((interaction.user.id, opponent.id), cards)
        channel = await open_thread(
            interaction,
            f"Draft Duel: {interaction.user.display_name} vs "
            f"{opponent.display_name}",
        )
        session = Session(
            channel,
            game,
            {
                interaction.user.id: interaction.user.display_name,
                opponent.id: opponent.display_name,
            },
        )
        self.games.sessions[channel.id] = session
        try:
            await interaction.response.send_message(
                f"A Draft Duel against {opponent.mention} starts in "
                f"{channel.mention}."
            )
            async with session.lock:
                await self.games.post_table(
                    session, f"Draft {TEAM_SIZE} cards each.\n"
                )
        except discord.HTTPException:
            self.games.end(session)
            raise

    @app_commands.command(description="Shows the duel again")
    async def table(self, interaction: discord.Interaction) -> None:
        session = self.games.session_of(interaction)
        await interaction.response.defer(ephemeral=True)
        async with session.lock:
            if not session.is_closed:
                await self.games.post_table(session, "The duel goes on.\n")
        await tell(interaction, "Here it is.")

    @app_commands.command(description="Ends the duel")
    async def stop(self, interaction: discord.Interaction) -> None:
        session = self.games.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError("There is no duel in this channel.")
        if (
            interaction.user.id not in session.names
            and not interaction.permissions.manage_messages
        ):
            raise RuleError("Only the players can do this.")
        self.games.end(session)
        await interaction.response.send_message("The duel was stopped.")
        async with session.lock:
            await remove_buttons(session)
