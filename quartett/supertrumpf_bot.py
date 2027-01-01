"""Supertrumpf in Discord."""

from __future__ import annotations

import asyncio
from pathlib import Path

import discord
from discord import app_commands

from quartett import pictures
from quartett.deck import Card
from quartett.deck import find_decks
from quartett.game import RuleError
from quartett.supertrumpf import MAX_PLAYERS
from quartett.supertrumpf import MAX_ROUNDS
from quartett.supertrumpf import Round
from quartett.supertrumpf import Supertrumpf
from quartett.ui import COLOR
from quartett.ui import ChannelSession
from quartett.ui import SafeView
from quartett.ui import check_permissions
from quartett.ui import open_thread
from quartett.ui import picture_file
from quartett.ui import remove_buttons
from quartett.ui import tell


def stat_name(stat: str) -> str:
    return stat[0].upper() + stat[1:]


def shown_value(card: Card, stat: str) -> str:
    value = card.trait(stat)
    if not value:
        return "-"
    if stat == "place":
        return f"#{value}"
    return f"{int(value):,}" if stat.endswith("kills") else value


class Session(ChannelSession):
    """The lobby and the game of one channel."""

    def __init__(
        self,
        channel: discord.abc.Messageable,
        host: int,
        cards: list[Card],
        count: int,
    ) -> None:
        super().__init__(channel)
        self.host = host
        self.cards = cards
        self.count = count
        self.names: dict[int, str] = {}
        self.game: Supertrumpf | None = None

    def name(self, player: int) -> str:
        return f"**{discord.utils.escape_markdown(self.names[player])}**"


def lobby_embed(session: Session) -> discord.Embed:
    players = "\n".join(map(session.name, session.names))
    return discord.Embed(
        title="Supertrumpf",
        description=(
            f"Cards: **{session.count}**\n"
            "Choose a value of your top card, the best one takes the cards."
            f"\n\nPlayers ({len(session.names)}/{MAX_PLAYERS}):\n{players}"
        ),
        color=COLOR,
    )


def describe_round(session: Session, played: Round) -> str:
    text = f"**{stat_name(played.stat)}**"
    for player, card in played.played.items():
        mark = "🏅 " if player == played.winner else ""
        name = discord.utils.escape_markdown(card.name)
        text += (
            f"\n{mark}{session.name(player)}: {card.code} {name}, "
            f"{shown_value(card, played.stat)}"
        )
    if played.winner is None:
        return text + "\n\nA tie, the cards stay in the middle."
    return text + f"\n\n{session.name(played.winner)} takes the cards."


class SupertrumpfGames:
    """All running games, one per channel."""

    def __init__(self, cards_path: Path) -> None:
        self.cards_path = cards_path
        self.sessions: dict[int, Session] = {}

    def session_of(self, interaction: discord.Interaction) -> Session:
        session = self.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError(
                "There is no game in this channel. Start one with "
                "`/supertrumpf start`."
            )
        return session

    def running_game(
        self, interaction: discord.Interaction
    ) -> tuple[Session, Supertrumpf]:
        session = self.session_of(interaction)
        if session.game is None:
            raise RuleError("The game has not started yet.")
        if interaction.user.id not in session.names:
            raise RuleError("You are not in this game.")
        return session, session.game

    def end(self, session: Session) -> None:
        session.is_closed = True
        self.sessions.pop(session.channel.id, None)

    async def post_table(
        self, session: Session, event: str, cards: list[Card] | None = None
    ) -> None:
        """The state of the game as a new message, the buttons move there."""
        game = session.game
        assert game is not None
        event += "\n"
        for player in game.players:
            count = len(game.stacks[player])
            event += f"\n{session.name(player)}: {count} cards"
        if game.pot:
            event += f"\nIn the middle: {len(game.pot)}"
        options: dict[str, object] = {}
        if game.is_finished:
            self.end(session)
            winners = " and ".join(map(session.name, game.winners))
            verb = "win" if len(game.winners) > 1 else "wins"
            event += f"\n\n🏆 The game is over, {winners} {verb}!"
        else:
            event += (
                f"\n\nRound {game.rounds + 1} of {MAX_ROUNDS}, it's the turn "
                f"of {session.name(game.current)}."
            )
            options["view"] = CardView(self)
            options["content"] = f"<@{game.current}>"
            options["allowed_mentions"] = discord.AllowedMentions(
                users=[discord.Object(game.current)]
            )
        embed = discord.Embed(
            title="Supertrumpf", description=event, color=COLOR
        )
        if cards:
            board = await asyncio.to_thread(
                pictures.draw_board, cards, (), min(len(cards), 4)
            )
            embed.set_image(url="attachment://board.jpg")
            options["files"] = [picture_file(board, "board.jpg")]
        message = await session.channel.send(embed=embed, **options)
        await remove_buttons(session)
        if not game.is_finished:
            session.message_id = message.id


class LobbyView(SafeView):
    """Without a state, so that old buttons still answer after a restart."""

    def __init__(self, games: SupertrumpfGames) -> None:
        super().__init__(timeout=None)
        self.games = games

    def _lobby(self, interaction: discord.Interaction) -> Session:
        session = self.games.session_of(interaction)
        if session.game is not None:
            raise RuleError("The game has already started.")
        return session

    @discord.ui.button(
        label="Join",
        style=discord.ButtonStyle.success,
        custom_id="supertrumpf:join",
    )
    async def join(
        self, interaction: discord.Interaction, _: discord.ui.Button[LobbyView]
    ) -> None:
        session = self._lobby(interaction)
        if interaction.user.id in session.names:
            raise RuleError("You are already in the game.")
        if len(session.names) >= MAX_PLAYERS:
            raise RuleError("The game is full.")
        session.names[interaction.user.id] = interaction.user.display_name
        await interaction.response.edit_message(embed=lobby_embed(session))

    @discord.ui.button(
        label="Start",
        style=discord.ButtonStyle.primary,
        custom_id="supertrumpf:start",
    )
    async def start(
        self, interaction: discord.Interaction, _: discord.ui.Button[LobbyView]
    ) -> None:
        session = self._lobby(interaction)
        if interaction.user.id != session.host:
            raise RuleError("Only the host can start the game.")
        session.game = Supertrumpf(
            list(session.names), session.cards, session.count
        )
        await interaction.response.defer()
        async with session.lock:
            await self.games.post_table(session, "The cards are dealt.")


class CardView(SafeView):
    def __init__(self, games: SupertrumpfGames) -> None:
        super().__init__(timeout=None)
        self.games = games

    @discord.ui.button(
        label="My card",
        style=discord.ButtonStyle.primary,
        custom_id="supertrumpf:card",
    )
    async def card(
        self, interaction: discord.Interaction, _: discord.ui.Button[CardView]
    ) -> None:
        session, game = self.games.running_game(interaction)
        player = interaction.user.id
        if not game.stacks[player]:
            raise RuleError("You have no cards left.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        content = await asyncio.to_thread(
            pictures.draw_card, game.stacks[player][0]
        )
        view = None
        text = f"It's the turn of {session.name(game.current)}."
        if game.current == player:
            text = "**It's your turn.** Choose a value."
            view = ChooseView(self.games, session, game)
        embed = discord.Embed(
            title="Your top card", description=text, color=COLOR
        )
        embed.set_image(url="attachment://card.jpg")
        await interaction.edit_original_response(
            embed=embed,
            attachments=[picture_file(content, "card.jpg")],
            view=view,
        )


class ChooseView(SafeView):
    """The list of values for the top card of the player."""

    def __init__(
        self, games: SupertrumpfGames, session: Session, game: Supertrumpf
    ) -> None:
        super().__init__(timeout=3600.0)
        self.games = games
        self.session = session
        self.game = game
        self.round = game.rounds  # an old list must not play the next card
        top = game.stacks[game.current][0]
        self.select: discord.ui.Select[ChooseView] = discord.ui.Select(
            placeholder="Value",
            options=[
                discord.SelectOption(
                    label=f"{stat_name(s)}: {shown_value(top, s)}", value=s
                )
                for s in game.choices()
            ],
        )
        self.select.callback = self._choose  # type: ignore[method-assign]
        self.add_item(self.select)

    async def _choose(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.session.lock:
            if self.session.is_closed or self.round != self.game.rounds:
                await tell(interaction, "This card was played already.")
                return
            try:
                played = self.game.play(
                    interaction.user.id, self.select.values[0]
                )
            except RuleError as error:
                await tell(interaction, str(error))
                return
            await self.games.post_table(
                self.session,
                describe_round(self.session, played),
                list(played.played.values()),
            )
        await interaction.edit_original_response(view=None)


@app_commands.guild_only()
class SupertrumpfCommands(app_commands.Group):
    def __init__(self, games: SupertrumpfGames) -> None:
        super().__init__(
            name="supertrumpf", description="The best value takes the cards"
        )
        self.games = games

    @app_commands.command(description="Opens a new game in this channel")
    @app_commands.describe(cards="How many cards to play with, 32 if empty")
    async def start(
        self,
        interaction: discord.Interaction,
        cards: app_commands.Range[int, 8, 100] = 32,
    ) -> None:
        channel = interaction.channel
        if channel is None or channel.id in self.games.sessions:
            raise RuleError("There is already a game in this channel.")
        check_permissions(interaction)
        decks = find_decks(self.games.cards_path)
        if not decks:
            raise RuleError("There are no cards. Check `CARDS_DIR` of the bot.")
        every = [c for quartet in decks[0].quartets.values() for c in quartet]
        channel = await open_thread(
            interaction, f"Supertrumpf: {interaction.user.display_name}"
        )
        session = Session(channel, interaction.user.id, every, cards)
        session.names[interaction.user.id] = interaction.user.display_name
        self.games.sessions[channel.id] = session
        try:
            await interaction.response.send_message(
                f"A game of Supertrumpf opens in {channel.mention}."
            )
            message = await channel.send(
                embed=lobby_embed(session), view=LobbyView(self.games)
            )
            session.message_id = message.id
        except discord.HTTPException:
            self.games.end(session)
            raise

    @app_commands.command(description="Shows the game again")
    async def table(self, interaction: discord.Interaction) -> None:
        session, _ = self.games.running_game(interaction)
        await interaction.response.defer(ephemeral=True)
        async with session.lock:
            if not session.is_closed:
                await self.games.post_table(session, "The game goes on.")
        await tell(interaction, "Here it is.")

    @app_commands.command(description="Ends the game")
    async def stop(self, interaction: discord.Interaction) -> None:
        session = self.games.session_of(interaction)
        if (
            interaction.user.id not in session.names
            and not interaction.permissions.manage_messages
        ):
            raise RuleError("Only the players can do this.")
        self.games.end(session)
        await interaction.response.send_message("The game was stopped.")
        async with session.lock:
            await remove_buttons(session)
