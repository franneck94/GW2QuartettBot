"""Unmask in Discord."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from dataclasses import field
import logging
from pathlib import Path

import discord
from discord import app_commands

from quartett import pictures
from quartett.deck import Card
from quartett.deck import find_decks
from quartett.game import RuleError
from quartett.ui import COLOR
from quartett.ui import SafeView
from quartett.ui import check_permissions
from quartett.ui import open_thread
from quartett.ui import picture_file
from quartett.ui import report_error
from quartett.ui import tell
from quartett.unmask import SOLO
from quartett.unmask import Unmask


log = logging.getLogger(__name__)

# what the bot can answer by itself
TRAITS = (
    "boss",
    "class",
    "spec",
    "overall rank",
    "Damage rank",
    "Mechanics rank",
    "Speed rank",
    "Support rank",
    "Teamplay rank",
    "wing with most logs",
    "wing with least logs",
)


def _rank_order(value: str) -> tuple[int, int, str]:
    """SSS before S before A+ before A, other words by the alphabet."""
    if value.rstrip("+-").strip("S") and len(value) > 2:
        return 9, 0, value
    return "SABCDEF".find(value[0]), -len(value), value

MAX_QUESTION_LENGTH = 200
MAX_LABEL_LENGTH = 100
BOARD_TIMEOUT = 3600.0


@dataclass
class Session:
    channel: discord.abc.Messageable
    game: Unmask
    names: dict[int, str]
    message_id: int | None = None  # the one with the buttons
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    is_closed: bool = False
    # their views are updated after every turn
    boards: dict[int, discord.Interaction] = field(default_factory=dict)
    spectators: dict[int, discord.Interaction] = field(default_factory=dict)

    def name(self, player: int) -> str:
        return f"**{discord.utils.escape_markdown(self.names[player])}**"


def label(card: Card) -> str:
    return f"{card.code} {card.name}"[:MAX_LABEL_LENGTH]


class UnmaskGames:
    """All running games, one per channel."""

    def __init__(self, cards_path: Path) -> None:
        self.cards_path = cards_path
        self.sessions: dict[int, Session] = {}

    def session_of(self, interaction: discord.Interaction) -> Session:
        session = self.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError(
                "There is no game in this channel. Start one with "
                "`/unmask start`."
            )
        if interaction.user.id not in session.names:
            raise RuleError("You are not in this game.")
        return session

    async def post_table(self, session: Session, event: str) -> None:
        """The state of the game as a new message, the buttons move there."""
        game = session.game
        options: dict[str, object] = {}
        left = "".join(
            f"\n{session.name(p)}: {len(game.cards) - len(game.ruled_out[p])} "
            "cards left"
            for p in game.players
            if p != SOLO
        )
        event += f"\n{left}"
        if game.winner is not None:
            session.is_closed = True
            self.sessions.pop(session.channel.id, None)  # type: ignore[attr-defined]
            secrets = "".join(
                f"\n{session.name(player)} had "
                f"**{discord.utils.escape_markdown(label(card))}**."
                for player, card in game.secrets.items()
                if not (game.is_solo and player != SOLO)
            )
            event += f"\n\n🏆 {session.name(game.winner)} wins!{secrets}"
            if game.is_solo:
                event += f"\nTries: {game.tries}"
        else:
            waiting = game.current
            if game.is_solo:
                event += f"\n\nTries so far: {game.tries}"
            elif game.question is None:
                event += f"\n\nIt's the turn of {session.name(waiting)}."
            else:
                waiting = game.opponent(waiting)
                event += f"\n\n{session.name(waiting)}, yes or no?"
            options["view"] = TableView(self, game.question is not None)
            options["content"] = f"<@{waiting}>"
            options["allowed_mentions"] = discord.AllowedMentions(
                users=[discord.Object(waiting)]
            )
        embed = discord.Embed(title="Unmask", description=event, color=COLOR)
        if session.message_id is None:  # the start, also for spectators
            board = await asyncio.to_thread(
                pictures.draw_board, game.cards, frozenset()
            )
            embed.set_image(url="attachment://board.jpg")
            options["files"] = [picture_file(board, "board.jpg")]
        message = await session.channel.send(embed=embed, **options)  # type: ignore[call-overload]
        await self.remove_buttons(session)
        if game.winner is None:
            session.message_id = message.id
        await self.update_views(session)

    async def update_views(self, session: Session) -> None:
        for player, interaction in list(session.boards.items()):
            try:
                await show_board(self, interaction, session)
            except discord.HTTPException:  # Discord allows it for 15 minutes
                session.boards.pop(player, None)
        for user_id, interaction in list(session.spectators.items()):
            try:
                await show_spectator(interaction, session)
            except discord.HTTPException:  # Discord allows it for 15 minutes
                session.spectators.pop(user_id, None)

    async def remove_buttons(self, session: Session) -> None:
        if session.message_id is None:
            return
        message = session.channel.get_partial_message(session.message_id)  # type: ignore[attr-defined]
        session.message_id = None
        try:
            await message.edit(view=None)
        except discord.HTTPException:
            log.info("The buttons of an old message could not be removed")


class TableView(SafeView):
    """Without a state, so that old buttons still answer after a restart."""

    def __init__(self, games: UnmaskGames, has_question: bool = True) -> None:
        super().__init__(timeout=None)
        self.games = games
        if not has_question:
            self.remove_item(self.yes)
            self.remove_item(self.no)

    @discord.ui.button(
        label="My board",
        style=discord.ButtonStyle.primary,
        custom_id="unmask:board",
    )
    async def board(
        self, interaction: discord.Interaction, _: discord.ui.Button[TableView]
    ) -> None:
        session = self.games.session_of(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await show_board(self.games, interaction, session)

    @discord.ui.button(
        label="Yes",
        style=discord.ButtonStyle.success,
        custom_id="unmask:yes",
    )
    async def yes(
        self, interaction: discord.Interaction, _: discord.ui.Button[TableView]
    ) -> None:
        await self._answer(interaction, "✅ Yes")

    @discord.ui.button(
        label="No", style=discord.ButtonStyle.danger, custom_id="unmask:no"
    )
    async def no(
        self, interaction: discord.Interaction, _: discord.ui.Button[TableView]
    ) -> None:
        await self._answer(interaction, "❌ No")

    @discord.ui.button(
        label="Spectate",
        style=discord.ButtonStyle.secondary,
        custom_id="unmask:spectate",
    )
    async def spectate(
        self, interaction: discord.Interaction, _: discord.ui.Button[TableView]
    ) -> None:
        session = self.games.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError("There is no game in this channel.")
        if interaction.user.id in session.names:
            raise RuleError("Players cannot spectate their own game.")
        await interaction.response.defer(ephemeral=True, thinking=True)
        await show_spectator(interaction, session)
        session.spectators[interaction.user.id] = interaction

    async def _answer(
        self, interaction: discord.Interaction, answer: str
    ) -> None:
        session = self.games.session_of(interaction)
        question = session.game.answer(interaction.user.id)
        await interaction.response.defer()
        async with session.lock:
            if not session.is_closed:
                asker = session.name(session.game.opponent(interaction.user.id))
                await self.games.post_table(
                    session,
                    f"{asker} asked: {discord.utils.escape_markdown(question)}"
                    f"\n{answer}",
                )


async def show_board(
    games: UnmaskGames, interaction: discord.Interaction, session: Session
) -> None:
    """Replaces the answer to a deferred interaction with the board."""
    player, game = interaction.user.id, session.game
    session.boards[player] = interaction
    if session.is_closed:
        await interaction.edit_original_response(
            content="This game is over.", embed=None, attachments=[], view=None
        )
        return

    content = await asyncio.to_thread(
        pictures.draw_board, game.cards, frozenset(game.ruled_out[player])
    )
    secret = discord.utils.escape_markdown(label(game.secrets[player]))
    text = f"Your secret card is **{secret}**, it is shown at the top right."
    if game.is_solo:
        text = f"Find the secret card of the bot. Tries so far: {game.tries}"
    elif game.current != player:
        text += f"\nIt's the turn of {session.name(game.current)}."
    elif game.question is not None:
        text += "\nWait for the answer to your question."
    else:
        text += "\n**It's your turn.** Ask a question, or guess."
    other = game.opponent(player)
    down = len(game.ruled_out[other])
    embed = discord.Embed(title="Your board", description=text, color=COLOR)
    embed.set_image(url="attachment://board.jpg")
    if game.is_solo:  # no own card, and nobody else turns cards down
        await interaction.edit_original_response(
            content=None,
            embeds=[embed],
            attachments=[picture_file(content, "board.jpg")],
            view=BoardView(games, session, player),
        )
        return
    embed.set_thumbnail(url="attachment://card.jpg")
    card = await asyncio.to_thread(pictures.draw_card, game.secrets[player])
    backs = await asyncio.to_thread(pictures.draw_backs, len(game.cards), down)
    other_embed = discord.Embed(
        description=f"{session.name(other)} has turned down "
        f"{down} of {len(game.cards)} cards.",
        color=COLOR,
    )
    other_embed.set_image(url="attachment://backs.jpg")
    await interaction.edit_original_response(
        content=None,
        embeds=[embed, other_embed],
        attachments=[
            picture_file(content, "board.jpg"),
            picture_file(card, "card.jpg"),
            picture_file(backs, "backs.jpg"),
        ],
        view=BoardView(games, session, player),
    )


async def show_spectator(
    interaction: discord.Interaction, session: Session
) -> None:
    """Both boards and secret cards, only for those who do not play."""
    game = session.game
    embeds, files = [], []
    for i, player in enumerate(game.players):
        secret = discord.utils.escape_markdown(label(game.secrets[player]))
        text = f"Secret card: **{secret}**"
        embed = discord.Embed(description=text, color=COLOR)
        card = await asyncio.to_thread(pictures.draw_card, game.secrets[player])
        embed.set_thumbnail(url=f"attachment://card{i}.jpg")
        files.append(picture_file(card, f"card{i}.jpg"))
        if player != SOLO:  # the bot has no board
            board = await asyncio.to_thread(
                pictures.draw_board,
                game.cards,
                frozenset(game.ruled_out[player]),
            )
            embed.set_image(url=f"attachment://board{i}.jpg")
            files.append(picture_file(board, f"board{i}.jpg"))
        embed.title = session.names[player]
        embeds.append(embed)
    await interaction.edit_original_response(
        embeds=embeds, attachments=files
    )


class BoardView(SafeView):
    """The board of one player, who can rule out cards at any time."""

    def __init__(
        self, games: UnmaskGames, session: Session, player: int
    ) -> None:
        super().__init__(timeout=BOARD_TIMEOUT)
        self.games = games
        self.session = session
        self.player = player
        self.card: Card | None = None
        game = session.game
        ruled_out = game.ruled_out[player]
        self.rule_out_select: discord.ui.Select[BoardView] = discord.ui.Select(
            placeholder="Cards you ruled out",
            min_values=0,
            max_values=len(game.cards),
            options=[
                discord.SelectOption(
                    label=label(c), value=c.code, default=c in ruled_out
                )
                for c in game.cards
            ],
            row=0,
        )
        self.rule_out_select.callback = self._rule_out  # type: ignore[method-assign]
        self.add_item(self.rule_out_select)
        if game.current != player or game.question is not None:
            self.remove_item(self.ask)
            self.remove_item(self.ask_card)
            self.remove_item(self.guess)
            return
        # typed questions have nobody to answer them alone
        if game.is_solo or player in game.asked:
            self.remove_item(self.ask)

        self.guess_select: discord.ui.Select[BoardView] = discord.ui.Select(
            placeholder="Card to guess",
            options=[
                discord.SelectOption(label=label(c), value=c.code)
                for c in game.cards
                if c not in ruled_out
            ]
            or [
                discord.SelectOption(label=label(c), value=c.code)
                for c in game.cards
            ],
            row=2,
        )
        self.guess_select.callback = self._choose_guess  # type: ignore[method-assign]

        self.trait: str | None = None
        self.value: str | None = None
        self.values: dict[str, list[str]] = {}  # what can be asked, by trait
        open_cards = [c for c in game.cards if c not in ruled_out]
        for trait in TRAITS:
            found = {
                v for c in open_cards for v in c.trait(trait).split(", ") if v
            }
            if found:
                self.values[trait] = sorted(found, key=_rank_order)
        self.trait_select: discord.ui.Select[BoardView] = discord.ui.Select(
            placeholder="What to ask about",
            options=[
                discord.SelectOption(label=t[0].upper() + t[1:], value=t)
                for t in self.values
            ],
            row=1,
        )
        self.trait_select.callback = self._choose_trait  # type: ignore[method-assign]
        self.value_select: discord.ui.Select[BoardView] = discord.ui.Select(
            placeholder="Which one", row=2
        )
        self.value_select.callback = self._choose_value  # type: ignore[method-assign]
        if not self.values:
            self.remove_item(self.ask_card)

    def _cards(self, codes: list[str]) -> list[Card]:
        return [c for c in self.session.game.cards if c.code in codes]

    async def _rule_out(self, interaction: discord.Interaction) -> None:
        self.session.game.rule_out(
            self.player, self._cards(self.rule_out_select.values)
        )
        await interaction.response.defer()
        await show_board(self.games, interaction, self.session)

    async def _choose_guess(self, interaction: discord.Interaction) -> None:
        self.card = self._cards(self.guess_select.values)[0]
        for option in self.guess_select.options:
            option.default = option.value == self.card.code
        self.guess.disabled = False
        await interaction.response.edit_message(view=self)

    async def _choose_trait(self, interaction: discord.Interaction) -> None:
        self.trait, self.value = self.trait_select.values[0], None
        for option in self.trait_select.options:
            option.default = option.value == self.trait
        self.value_select.options = [
            discord.SelectOption(label=v) for v in self.values[self.trait]
        ]
        self.remove_item(self.value_select)
        self.add_item(self.value_select)
        self.ask_card.disabled = True
        await interaction.response.edit_message(view=self)

    async def _choose_value(self, interaction: discord.Interaction) -> None:
        self.value = self.value_select.values[0]
        for option in self.value_select.options:
            option.default = option.value == self.value
        self.ask_card.disabled = False
        await interaction.response.edit_message(view=self)

    async def _offer(
        self,
        interaction: discord.Interaction,
        select: discord.ui.Select[BoardView],
        button: discord.ui.Button[BoardView],
    ) -> None:
        """Shows one list, its button waits until something is chosen."""
        self.card = self.trait = self.value = None
        for other in (self.guess_select, self.trait_select, self.value_select):
            self.remove_item(other)
        for other in (self.guess_select, self.trait_select):
            for option in other.options:
                option.default = False
        self.guess.disabled = self.ask_card.disabled = False
        button.disabled = True
        self.add_item(select)
        await interaction.response.edit_message(view=self)

    @discord.ui.button(
        label="Ask a question", style=discord.ButtonStyle.primary, row=4
    )
    async def ask(
        self, interaction: discord.Interaction, _: discord.ui.Button[BoardView]
    ) -> None:
        await interaction.response.send_modal(
            QuestionModal(self.games, self.session)
        )

    @discord.ui.button(
        label="Ask about the card",
        style=discord.ButtonStyle.primary,
        row=4,
    )
    async def ask_card(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button[BoardView],
    ) -> None:
        if self.trait is None or self.value is None:
            await self._offer(interaction, self.trait_select, button)
            return
        await interaction.response.defer()
        async with self.session.lock:
            if not self.session.is_closed:
                try:
                    is_yes = self.session.game.ask_trait(
                        self.player, self.trait, self.value
                    )
                except RuleError as error:  # the board was an old one
                    await tell(interaction, str(error))
                else:
                    who = self.session.name(self.player)
                    answer = "✅ Yes" if is_yes else "❌ No"
                    await self.games.post_table(
                        self.session,
                        f"{who} asked: Is your card's {self.trait} "
                        f"{self.value}?"
                        f"\n{answer}",
                    )
        await show_board(self.games, interaction, self.session)

    @discord.ui.button(
        label="Guess",
        style=discord.ButtonStyle.success,
        row=4,
    )
    async def guess(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button[BoardView],
    ) -> None:
        if self.card is None:  # first click: only now offer the cards
            await self._offer(interaction, self.guess_select, button)
            return
        await interaction.response.defer()
        async with self.session.lock:
            if not self.session.is_closed:
                try:
                    is_right = self.session.game.guess(self.player, self.card)
                except RuleError as error:  # the board was an old one
                    await tell(interaction, str(error))
                else:
                    who = self.session.name(self.player)
                    name = discord.utils.escape_markdown(label(self.card))
                    result = "✅ Right!" if is_right else "❌ Wrong."
                    await self.games.post_table(
                        self.session,
                        f"{who} guessed **{name}**. {result}",
                    )
        await show_board(self.games, interaction, self.session)


class QuestionModal(discord.ui.Modal, title="Ask a yes or no question"):
    question: discord.ui.TextInput[QuestionModal] = discord.ui.TextInput(
        label="Question",
        placeholder="Is it a Guardian?",
        max_length=MAX_QUESTION_LENGTH,
    )

    def __init__(self, games: UnmaskGames, session: Session) -> None:
        super().__init__()
        self.games = games
        self.session = session

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        async with self.session.lock:
            if self.session.is_closed:
                return
            text = self.question.value
            self.session.game.ask(interaction.user.id, text)
            who = self.session.name(interaction.user.id)
            await self.games.post_table(
                self.session,
                f"{who} asks: {discord.utils.escape_markdown(text)}",
            )
        await show_board(self.games, interaction, self.session)

    async def on_error(  # type: ignore[override]
        self, interaction: discord.Interaction, error: Exception
    ) -> None:
        await report_error(interaction, error)


@app_commands.guild_only()
class UnmaskCommands(app_commands.Group):
    def __init__(self, games: UnmaskGames) -> None:
        super().__init__(
            name="unmask", description="Guess the secret card of the other"
        )
        self.games = games

    @app_commands.command(description="Starts a game, alone or with somebody")
    @app_commands.describe(opponent="Leave it empty to play alone")
    async def start(
        self,
        interaction: discord.Interaction,
        opponent: discord.Member | None = None,
    ) -> None:
        channel = interaction.channel
        if channel is None or channel.id in self.games.sessions:
            raise RuleError("There is already a game in this channel.")
        if opponent and (opponent.bot or opponent.id == interaction.user.id):
            raise RuleError("Choose somebody else to play against.")
        check_permissions(interaction)
        decks = find_decks(self.games.cards_path)
        if not decks:
            raise RuleError(
                "There are no cards. Export them with **Export Top 100** in "
                "GW2 HelperBox, and check `CARDS_DIR` of the bot."
            )
        cards = [c for quartet in decks[0].quartets.values() for c in quartet]
        title = f"Unmask: {interaction.user.display_name}"
        if opponent:
            title += f" vs {opponent.display_name}"
        channel = await open_thread(interaction, title)
        other = opponent.id if opponent else SOLO
        session = Session(
            channel=channel,
            game=Unmask((interaction.user.id, other), cards),
            names={
                interaction.user.id: interaction.user.display_name,
                other: opponent.display_name if opponent else "The bot",
            },
        )
        self.games.sessions[channel.id] = session
        try:
            await interaction.response.send_message(
                f"A game of Unmask with {len(session.game.cards)} cards starts "
                f"in {channel.mention}"
                + (f" against {opponent.mention}." if opponent else ".")
            )
            async with session.lock:
                await self.games.post_table(
                    session,
                    "Both of you have a secret card. Find out the one of the "
                    "other with yes or no questions."
                    if opponent
                    else "Find the secret card with as few tries as you can.",
                )
        except discord.HTTPException:
            self.games.sessions.pop(channel.id, None)
            raise

    @app_commands.command(description="Shows the game again")
    async def table(self, interaction: discord.Interaction) -> None:
        session = self.games.session_of(interaction)
        await interaction.response.defer(ephemeral=True)
        async with session.lock:
            if not session.is_closed:
                question = session.game.question
                event = (
                    "The game goes on."
                    if question is None
                    else "Open question: "
                    + discord.utils.escape_markdown(question)
                )
                await self.games.post_table(session, event)
        await tell(interaction, "Here it is.")

    @app_commands.command(description="Ends the game")
    async def stop(self, interaction: discord.Interaction) -> None:
        session = self.games.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError("There is no game in this channel.")
        if (
            interaction.user.id not in session.names
            and not interaction.permissions.manage_messages
        ):
            raise RuleError("Only the players can do this.")
        session.is_closed = True
        self.games.sessions.pop(interaction.channel_id or 0, None)
        await interaction.response.send_message("The game was stopped.")
        async with session.lock:
            await self.games.remove_buttons(session)
