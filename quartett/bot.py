"""Everything that players see and click in Discord."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass
from dataclasses import field
import logging
from pathlib import Path
import random
from typing import Any

import discord
from discord import app_commands

from quartett import pictures
from quartett.deck import Card
from quartett.deck import Deck
from quartett.deck import find_decks
from quartett.draft_bot import DraftCommands
from quartett.draft_bot import DraftGames
from quartett.draft_bot import DraftView
from quartett.game import MAX_PLAYERS
from quartett.game import Completed
from quartett.game import Game
from quartett.game import Move
from quartett.game import RuleError
from quartett.higher_bot import HigherCommands
from quartett.higher_bot import HigherGames
from quartett.higher_bot import HigherView
from quartett.supertrumpf_bot import CardView as SupertrumpfCardView
from quartett.supertrumpf_bot import LobbyView as SupertrumpfLobbyView
from quartett.supertrumpf_bot import SupertrumpfCommands
from quartett.supertrumpf_bot import SupertrumpfGames
from quartett.ui import COLOR
from quartett.ui import PERMISSIONS
from quartett.ui import SafeView
from quartett.ui import check_permissions
from quartett.ui import open_thread
from quartett.ui import picture_file
from quartett.ui import report_error
from quartett.ui import tell
from quartett.unmask_bot import TableView as UnmaskTableView
from quartett.unmask_bot import UnmaskCommands
from quartett.unmask_bot import UnmaskGames


log = logging.getLogger(__name__)

MIN_QUARTETS = 5
MAX_QUARTETS = 25  # also the most options that a list in Discord can have
DEFAULT_QUARTETS = 10
MAX_CHOICE_LENGTH = 100
HAND_TIMEOUT = 3600.0
GAMES = (
    "**Quartett** `/quartett start`\nCollect quartets, 2 to 8 players.\n\n"
    "**Unmask** `/unmask start`\nFind the secret card, alone or against "
    "somebody.\n\n"
    "**Higher or Lower** `/higher start`\nGuess the next card, alone or as a "
    "group.\n\n"
    "**Draft Duel** `/draft start`\nDraft five cards and duel, 2 players.\n\n"
    "**Supertrumpf** `/supertrumpf start`\nThe best value takes the cards, "
    "2 to 8 players."
)


@dataclass
class Session:
    """The lobby and the game of one channel."""

    channel: Any  # every channel of a server where messages can be sent
    host: int
    deck: Deck
    quartet_count: int
    names: dict[int, str] = field(default_factory=dict)
    game: Game | None = None
    message_id: int | None = None  # the one with the buttons
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    is_closed: bool = False

    def name(self, player: int) -> str:
        """For messages, the lists show the plain name."""
        return f"**{discord.utils.escape_markdown(self.names[player])}**"


def describe(card: Card) -> str:
    return f"**{card.code}** ({discord.utils.escape_markdown(card.name)})"


def lobby_embed(session: Session) -> discord.Embed:
    embed = discord.Embed(
        title="Quartett",
        description=(
            f"Deck: **{discord.utils.escape_markdown(session.deck.name)}**\n"
            f"Quartets: **{session.quartet_count}**\n\n"
            "Collect all four cards of a quartet, like 7A, 7B, 7C, and 7D. "
            "Ask another player for a card on your turn. If they have it, you "
            "get it and go again, otherwise it's their turn."
        ),
        color=COLOR,
    )
    players = [
        session.name(player) + (" (host)" if player == session.host else "")
        for player in session.names
    ]
    embed.add_field(
        name=f"Players ({len(players)}/{MAX_PLAYERS})", value="\n".join(players)
    )
    return embed


def table_embed(session: Session, game: Game, event: str) -> discord.Embed:
    embed = discord.Embed(title="Quartett", description=event, color=COLOR)
    for player in game.players:
        is_current = player == game.current and not game.is_finished
        quartets = game.completed[player]
        numbers = ", ".join(map(str, sorted(quartets)))
        value = f"Quartets: **{len(quartets)}**"
        if numbers:
            value += f" ({numbers})"
        if not game.is_finished:
            value += f"\nCards: {len(game.hands[player])}"
        embed.add_field(
            name=("▶ " if is_current else "") + session.name(player),
            value=value,
        )
    if game.pile and not game.is_finished:
        embed.set_footer(text=f"Cards in the pile: {len(game.pile)}")
    return embed


def describe_completed(session: Session, completed: Iterable[Completed]) -> str:
    return "".join(
        f"\n🎉 {session.name(entry.player)} completed quartet "
        f"**{entry.quartet}**!"
        for entry in completed
    )


def describe_move(session: Session, move: Move) -> str:
    asker, target = session.name(move.asker), session.name(move.target)
    if move.is_hit:
        text = f"✅ {asker} got {describe(move.card)} from {target}."
    else:
        text = f"❌ {asker} asked {target} for {describe(move.card)}, no luck."
        if move.has_drawn:
            text += f" {asker} drew a card from the pile."
    return text + describe_completed(session, move.completed)


def describe_result(session: Session, game: Game) -> str:
    winners = " and ".join(map(session.name, game.winners))
    if not winners:
        return "\n\nThe game is over, nobody has a quartet."
    verb = "win" if len(game.winners) > 1 else "wins"
    return f"\n\n🏆 The game is over, {winners} {verb}!"


class LobbyView(SafeView):
    """Without a state, so that old buttons still answer after a restart."""

    def __init__(self, bot: QuartettBot) -> None:
        super().__init__(timeout=None)
        self.bot = bot

    def _lobby(self, interaction: discord.Interaction) -> Session:
        session = self.bot.session_of(interaction)
        if session.game is not None:
            raise RuleError("The game has already started.")
        return session

    @discord.ui.button(
        label="Join",
        style=discord.ButtonStyle.success,
        custom_id="quartett:join",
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

    @discord.ui.button(label="Leave", custom_id="quartett:leave")
    async def leave(
        self, interaction: discord.Interaction, _: discord.ui.Button[LobbyView]
    ) -> None:
        session = self._lobby(interaction)
        await self.bot.drop_player(interaction, session, interaction.user.id)

    @discord.ui.button(
        label="Start",
        style=discord.ButtonStyle.primary,
        custom_id="quartett:start",
    )
    async def start(
        self, interaction: discord.Interaction, _: discord.ui.Button[LobbyView]
    ) -> None:
        session = self._lobby(interaction)
        if interaction.user.id != session.host:
            raise RuleError("Only the host can start the game.")
        numbers = random.SystemRandom().sample(
            sorted(session.deck.quartets), session.quartet_count
        )
        game = Game(
            list(session.names), [session.deck.quartets[n] for n in numbers]
        )
        session.game = game
        await interaction.response.defer()
        async with session.lock:
            event = "The cards are dealt."
            event += describe_completed(session, game.dealt_quartets)
            await self.bot.post_table(session, event)


class TableView(SafeView):
    def __init__(self, bot: QuartettBot) -> None:
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(
        label="My hand",
        style=discord.ButtonStyle.primary,
        custom_id="quartett:hand",
    )
    async def show_hand(
        self, interaction: discord.Interaction, _: discord.ui.Button[TableView]
    ) -> None:
        session, _game = self.bot.running_game(interaction)
        await interaction.response.defer(ephemeral=True, thinking=True)
        await show_hand(self.bot, interaction, session)


async def show_hand(
    bot: QuartettBot, interaction: discord.Interaction, session: Session
) -> None:
    """Replaces the answer to a deferred interaction with the hand."""
    player, game = interaction.user.id, session.game
    if (
        session.is_closed
        or game is None
        or game.is_finished
        or player not in game.hands
    ):
        await interaction.edit_original_response(
            content="This game is over for you.",
            embed=None,
            attachments=[],
            view=None,
        )
        return

    # Copies, the game can go on while the picture is drawn.
    hand = frozenset(game.hands[player])
    quartets = [game.quartets[number] for number in game.held_quartets(player)]
    view = HandView(bot, session, game, player)
    if game.current == player:
        text = "**It's your turn.** Choose a card and who to ask."
    else:
        text = f"It's the turn of {session.name(game.current)}."
    embed = discord.Embed(title="Your hand", description=text, color=COLOR)
    files = []
    if quartets:
        content = await asyncio.to_thread(
            pictures.draw_quartets, quartets, hand
        )
        files.append(picture_file(content, "hand.jpg"))
        embed.set_image(url="attachment://hand.jpg")
        embed.set_footer(text="Gray cards are the ones you can ask for.")
    else:
        embed.description = f"You have no cards left. {text}"
    await interaction.edit_original_response(
        content=None, embed=embed, attachments=files, view=view
    )


class HandView(SafeView):
    """The hand of one player, with the lists to ask while it's their turn."""

    def __init__(
        self, bot: QuartettBot, session: Session, game: Game, player: int
    ) -> None:
        super().__init__(timeout=HAND_TIMEOUT)
        self.bot = bot
        self.session = session
        self.game = game
        self.player = player
        self.quartet: int | None = None
        self.card: Card | None = None
        self.target: int | None = None
        self.quartet_select: discord.ui.Select[HandView] = discord.ui.Select(
            placeholder="Quartet", row=0
        )
        self.card_select: discord.ui.Select[HandView] = discord.ui.Select(
            placeholder="Card", row=1
        )
        self.target_select: discord.ui.Select[HandView] = discord.ui.Select(
            placeholder="Player", row=2
        )
        self.quartet_select.callback = self._choose_quartet  # type: ignore[method-assign]
        self.card_select.callback = self._choose_card  # type: ignore[method-assign]
        self.target_select.callback = self._choose_target  # type: ignore[method-assign]
        if game.current != player:
            self.remove_item(self.ask)
            return

        quartets = game.held_quartets(player)
        targets = game.possible_targets(player)
        if len(quartets) == 1:
            self.quartet = quartets[0]
        if len(targets) == 1:
            self.target = targets[0]
        for select in (
            self.quartet_select,
            self.card_select,
            self.target_select,
        ):
            self.add_item(select)
        self._update()

    def _update(self) -> None:
        """Fills the lists, they lose what was chosen otherwise."""
        game, player = self.game, self.player
        self.quartet_select.options = []
        for number in game.held_quartets(player):
            missing = game.missing_cards(player, number)
            letters = ", ".join(card.letter for card in missing)
            self.quartet_select.add_option(
                label=f"Quartet {number}",
                value=str(number),
                description=f"Missing: {letters}",
                default=number == self.quartet,
            )
        cards = (
            []
            if self.quartet is None
            else game.missing_cards(player, self.quartet)
        )
        self.card_select.options = [
            discord.SelectOption(
                label=f"{card.code} {card.name}"[:MAX_CHOICE_LENGTH],
                value=card.code,
                default=card == self.card,
            )
            for card in cards
        ]
        self.card_select.disabled = not cards
        if not cards:  # an empty list is not allowed
            self.card_select.add_option(label="Choose a quartet first")
        self.target_select.options = [
            discord.SelectOption(
                label=self.session.names[target][:MAX_CHOICE_LENGTH],
                value=str(target),
                description=f"Cards: {len(game.hands[target])}",
                default=target == self.target,
            )
            for target in game.possible_targets(player)
        ]
        self.ask.disabled = self.card is None or self.target is None

    async def _is_outdated(self, interaction: discord.Interaction) -> bool:
        """Shows the current hand if this one cannot be used anymore."""
        if (
            not self.session.is_closed
            and self.player in self.game.players
            and self.game.current == self.player
        ):
            return False
        await interaction.response.defer()
        await show_hand(self.bot, interaction, self.session)
        return True

    async def _choose_quartet(self, interaction: discord.Interaction) -> None:
        if await self._is_outdated(interaction):
            return
        self.quartet = int(self.quartet_select.values[0])
        self.card = None
        self._update()
        await interaction.response.edit_message(view=self)

    async def _choose_card(self, interaction: discord.Interaction) -> None:
        if await self._is_outdated(interaction) or self.quartet is None:
            return
        code = self.card_select.values[0]
        cards = self.game.quartets[self.quartet]
        self.card = next(card for card in cards if card.code == code)
        self._update()
        await interaction.response.edit_message(view=self)

    async def _choose_target(self, interaction: discord.Interaction) -> None:
        if await self._is_outdated(interaction):
            return
        self.target = int(self.target_select.values[0])
        self._update()
        await interaction.response.edit_message(view=self)

    @discord.ui.button(label="Ask", style=discord.ButtonStyle.success, row=3)
    async def ask(
        self, interaction: discord.Interaction, _: discord.ui.Button[HandView]
    ) -> None:
        if self.card is None or self.target is None:
            raise RuleError("Choose a card and a player first.")
        await interaction.response.defer()
        async with self.session.lock:
            if not self.session.is_closed:
                try:
                    move = self.game.ask(self.player, self.target, self.card)
                except RuleError as error:  # the hand was an old one
                    await tell(interaction, str(error))
                else:
                    await self.bot.post_move(self.session, self.game, move)
        await show_hand(self.bot, interaction, self.session)

    @discord.ui.button(label="Refresh", row=3)
    async def refresh(
        self, interaction: discord.Interaction, _: discord.ui.Button[HandView]
    ) -> None:
        await interaction.response.defer()
        await show_hand(self.bot, interaction, self.session)


class QuartettBot(discord.Client):
    def __init__(self, cards_path: Path) -> None:
        super().__init__(
            intents=discord.Intents(guilds=True),
            allowed_mentions=discord.AllowedMentions.none(),
        )
        self.cards_path = cards_path
        self.sessions: dict[int, Session] = {}
        self.tree = app_commands.CommandTree(self)
        self.tree.add_command(QuartettCommands(self))
        self.unmask = UnmaskGames(cards_path)
        self.tree.add_command(UnmaskCommands(self.unmask))
        self.higher = HigherGames(cards_path)
        self.tree.add_command(HigherCommands(self.higher))
        self.draft = DraftGames(cards_path)
        self.tree.add_command(DraftCommands(self.draft))
        self.supertrumpf = SupertrumpfGames(cards_path)
        self.tree.add_command(SupertrumpfCommands(self.supertrumpf))
        self.tree.add_command(games_command)
        self.tree.error(report_error)

    async def setup_hook(self) -> None:
        self.add_view(LobbyView(self))
        self.add_view(TableView(self))
        self.add_view(UnmaskTableView(self.unmask))
        self.add_view(HigherView(self.higher))
        self.add_view(DraftView(self.draft))
        self.add_view(SupertrumpfLobbyView(self.supertrumpf))
        self.add_view(SupertrumpfCardView(self.supertrumpf))
        await self.tree.sync()

    async def on_ready(self) -> None:
        log.info("Logged in as %s", self.user)
        if self.application_id is not None:
            url = discord.utils.oauth_url(
                self.application_id, permissions=PERMISSIONS
            )
            log.info("Invite the bot with this link: %s", url)

    def session_of(self, interaction: discord.Interaction) -> Session:
        session = self.sessions.get(interaction.channel_id or 0)
        if session is None:
            raise RuleError(
                "There is no game in this channel. Start one with "
                "`/quartett start`."
            )
        return session

    def running_game(
        self, interaction: discord.Interaction
    ) -> tuple[Session, Game]:
        session = self.session_of(interaction)
        if session.game is None:
            raise RuleError("The game has not started yet.")
        if interaction.user.id not in session.game.players:
            raise RuleError("You are not in this game.")
        return session, session.game

    def end_session(self, session: Session) -> None:
        session.is_closed = True
        self.sessions.pop(session.channel.id, None)

    async def remove_buttons(self, session: Session) -> None:
        if session.message_id is None:
            return
        message = session.channel.get_partial_message(session.message_id)
        session.message_id = None
        try:
            await message.edit(view=None)
        except discord.HTTPException:
            log.info("The buttons of an old message could not be removed")

    async def post_table(
        self,
        session: Session,
        event: str,
        *,
        image: bytes | None = None,
        thumbnail: bytes | None = None,
        has_new_turn: bool = True,
    ) -> None:
        """The state of the game as a new message, the buttons move there."""
        game = session.game
        if game is None:
            return
        if game.is_finished:
            self.end_session(session)
            event += describe_result(session, game)
        else:
            event += f"\n\nIt's the turn of {session.name(game.current)}."
        embed = table_embed(session, game, event)
        files = []
        if image is not None:
            files.append(picture_file(image, "quartet.jpg"))
            embed.set_image(url="attachment://quartet.jpg")
        if thumbnail is not None:
            files.append(picture_file(thumbnail, "card.jpg"))
            embed.set_thumbnail(url="attachment://card.jpg")

        options: dict[str, Any] = {"embed": embed, "files": files}
        if not game.is_finished:
            options["view"] = TableView(self)
            if has_new_turn:
                options["content"] = f"<@{game.current}>, it's your turn!"
                options["allowed_mentions"] = discord.AllowedMentions(
                    users=[discord.Object(game.current)]
                )
        message = await session.channel.send(**options)
        await self.remove_buttons(session)
        if not game.is_finished:
            session.message_id = message.id

    async def post_move(self, session: Session, game: Game, move: Move) -> None:
        image = thumbnail = None
        if move.completed:
            quartets = [game.quartets[done.quartet] for done in move.completed]
            cards = [card for quartet in quartets for card in quartet]
            image = await asyncio.to_thread(
                pictures.draw_quartets, quartets, cards
            )
        elif move.is_hit:
            thumbnail = await asyncio.to_thread(pictures.draw_card, move.card)
        await self.post_table(
            session,
            describe_move(session, move),
            image=image,
            thumbnail=thumbnail,
            has_new_turn=game.current != move.asker,
        )

    async def drop_player(
        self, interaction: discord.Interaction, session: Session, player: int
    ) -> None:
        """For somebody who leaves or was kicked, in the lobby or the game."""
        await interaction.response.defer(ephemeral=True)
        async with session.lock:
            game = session.game
            players = session.names if game is None else game.players
            if session.is_closed or player not in players:
                raise RuleError("This player is not in the game.")

            if game is not None:
                previous = game.current
                game.remove(player)
                self._choose_host(session, game.players)
                await self.post_table(
                    session,
                    f"👋 {session.name(player)} left the game. "
                    "Their cards are in the pile now.",
                    has_new_turn=game.current != previous,
                )
            else:
                del session.names[player]
                self._choose_host(session, list(session.names))
                await self._update_lobby(session)
        await tell(interaction, "The player left the game.")

    @staticmethod
    def _choose_host(session: Session, players: list[int]) -> None:
        if session.host not in players and players:
            session.host = players[0]

    async def _update_lobby(self, session: Session) -> None:
        if session.message_id is None:
            return
        message = session.channel.get_partial_message(session.message_id)
        if session.names:
            await message.edit(embed=lobby_embed(session))
            return
        self.end_session(session)
        embed = discord.Embed(
            title="Quartett", description="Everybody left.", color=COLOR
        )
        await message.edit(embed=embed, view=None)


@app_commands.command(name="games", description="Shows all games")
async def games_command(interaction: discord.Interaction) -> None:
    embed = discord.Embed(title="Games", description=GAMES, color=COLOR)
    await interaction.response.send_message(embed=embed, ephemeral=True)


@app_commands.guild_only()
class QuartettCommands(app_commands.Group):
    def __init__(self, bot: QuartettBot) -> None:
        super().__init__(
            name="quartett", description="A card game with GW2 player cards"
        )
        self.bot = bot

    @app_commands.command(description="Opens a new game in this channel")
    @app_commands.describe(
        quartets="How many quartets to play with, more take longer",
        deck="The newest one if you leave it empty",
    )
    async def start(
        self,
        interaction: discord.Interaction,
        quartets: app_commands.Range[
            int, MIN_QUARTETS, MAX_QUARTETS
        ] = DEFAULT_QUARTETS,
        deck: str | None = None,
    ) -> None:
        channel = interaction.channel
        if channel is None or channel.id in self.bot.sessions:
            raise RuleError("There is already a game in this channel.")
        check_permissions(interaction)
        decks = [
            found
            for found in find_decks(self.bot.cards_path)
            if len(found.quartets) >= MIN_QUARTETS
            and (deck is None or found.name == deck)
        ]
        if not decks:
            raise RuleError(
                "I can't find this deck. Export the cards with **Export Top "
                "100** in GW2 HelperBox, and check `CARDS_DIR` of the bot."
            )
        channel = await open_thread(
            interaction, f"Quartett: {interaction.user.display_name}"
        )
        session = Session(
            channel=channel,
            host=interaction.user.id,
            deck=decks[0],
            quartet_count=min(quartets, len(decks[0].quartets)),
        )
        session.names[interaction.user.id] = interaction.user.display_name
        self.bot.sessions[channel.id] = session
        try:
            if channel == interaction.channel:
                await interaction.response.send_message(
                    embed=lobby_embed(session), view=LobbyView(self.bot)
                )
                message = await interaction.original_response()
            else:
                await interaction.response.send_message(
                    f"A game of Quartett opens in {channel.mention}."
                )
                message = await channel.send(
                    embed=lobby_embed(session), view=LobbyView(self.bot)
                )
            session.message_id = message.id
        except discord.HTTPException:
            self.bot.end_session(session)
            raise

    @start.autocomplete("deck")
    async def complete_deck(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        del interaction
        return [
            app_commands.Choice(
                name=f"{deck.name} ({len(deck.quartets)} quartets)",
                value=deck.name,
            )
            for deck in find_decks(self.bot.cards_path)
            if current.lower() in deck.name.lower()
            and len(deck.name) < MAX_CHOICE_LENGTH - len(" (25 quartets)")
        ][:25]

    @app_commands.command(description="Shows the game again")
    async def table(self, interaction: discord.Interaction) -> None:
        session, _ = self.bot.running_game(interaction)
        await interaction.response.defer(ephemeral=True)
        async with session.lock:
            if not session.is_closed:
                await self.bot.post_table(session, "The game goes on.")
        await tell(interaction, "Here it is.")

    @app_commands.command(description="Leaves the game")
    async def leave(self, interaction: discord.Interaction) -> None:
        session = self.bot.session_of(interaction)
        await self.bot.drop_player(interaction, session, interaction.user.id)

    @app_commands.command(description="Removes a player, only for the host")
    async def kick(
        self, interaction: discord.Interaction, player: discord.Member
    ) -> None:
        session = self.bot.session_of(interaction)
        self._check_host(interaction, session)
        await self.bot.drop_player(interaction, session, player.id)

    @app_commands.command(description="Ends the game, only for the host")
    async def stop(self, interaction: discord.Interaction) -> None:
        session = self.bot.session_of(interaction)
        self._check_host(interaction, session)
        self.bot.end_session(session)
        await interaction.response.send_message("The game was stopped.")
        async with session.lock:
            await self.bot.remove_buttons(session)

    @staticmethod
    def _check_host(interaction: discord.Interaction, session: Session) -> None:
        if (
            interaction.user.id != session.host
            and not interaction.permissions.manage_messages
        ):
            raise RuleError("Only the host can do this.")
