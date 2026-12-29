"""Plays through the buttons and lists, only Discord itself is replaced."""

import asyncio
from collections import Counter
from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import MagicMock

import discord
import pytest

from quartett import bot as bot_module
from quartett.bot import HandView
from quartett.bot import LobbyView
from quartett.bot import QuartettBot
from quartett.bot import TableView
from quartett.game import RuleError


class FakeChannel:
    id = 5

    def __init__(self):
        self.sent = []
        self.edits = []

    async def send(self, **options):
        embed = options["embed"]
        assert len(embed) <= 6000
        for file in options["files"]:
            assert f"attachment://{file.filename}" in (
                embed.image.url,
                embed.thumbnail.url,
            )
        if "view" in options:
            options["view"].to_components()
        self.sent.append(options)
        return SimpleNamespace(id=100 + len(self.sent))

    def get_partial_message(self, message_id):
        async def edit(**options):
            self.edits.append((message_id, options))

        return SimpleNamespace(edit=edit)


def click(channel, user):
    """An interaction that remembers if it was answered."""
    interaction = MagicMock()
    interaction.channel = channel
    interaction.channel_id = channel.id
    interaction.user = SimpleNamespace(id=user, display_name=f"Player_{user}_")
    interaction.permissions = discord.Permissions.none()
    interaction.app_permissions = bot_module.PERMISSIONS
    is_done = []
    response = interaction.response
    response.is_done = lambda: bool(is_done)

    async def answer(*_, **__):
        assert not is_done, "Discord allows only one answer"
        is_done.append(True)

    for name in ("defer", "send_message", "edit_message"):
        setattr(response, name, AsyncMock(side_effect=answer))
    interaction.edit_original_response = AsyncMock()
    interaction.original_response = AsyncMock(
        return_value=SimpleNamespace(id=100)
    )
    interaction.followup.send = AsyncMock()
    return interaction


async def open_game(cards_path, players, quartets=5):
    bot = QuartettBot(cards_path)
    channel = FakeChannel()
    group = bot.tree.get_command("quartett")
    await group.start.callback(group, click(channel, 1), quartets, None)
    lobby = LobbyView(bot)
    for player in range(2, players + 1):
        await lobby.join.callback(click(channel, player))
    return bot, channel, group, lobby


def choose(select, value):
    assert value in [option.value for option in select.options]
    select._values = [value]
    return select.callback


async def open_hand(bot, channel, player):
    interaction = click(channel, player)
    await TableView(bot).show_hand.callback(interaction)
    return interaction.edit_original_response.await_args.kwargs


async def play(cards_path, players):
    bot, channel, _, lobby = await open_game(cards_path, players)
    await lobby.start.callback(click(channel, 1))
    session = bot.sessions[channel.id]
    game = session.game
    turns = 0
    while not game.is_finished:
        turns += 1
        assert turns < 2000
        player = game.current
        other = next(p for p in game.players if p != player)
        hand = await open_hand(bot, channel, other)
        assert HandView.ask not in hand["view"].children
        assert len(hand["view"].children) == 1

        hand = await open_hand(bot, channel, player)
        view = hand["view"]
        view.to_components()
        number = view.quartet_select.options[0].value
        await choose(view.quartet_select, number)(click(channel, player))
        # Always finds the card, unless it is in the pile
        card = game.missing_cards(player, int(number))[0]
        target = next(
            (p for p in game.players if card in game.hands[p]),
            game.possible_targets(player)[0],
        )
        await choose(view.card_select, card.code)(click(channel, player))
        await choose(view.target_select, str(target))(click(channel, player))
        view.to_components()
        assert not view.ask.disabled
        interaction = click(channel, player)
        await view.ask.callback(interaction)
        interaction.edit_original_response.assert_awaited_once()
    assert bot.sessions == {}
    assert "view" not in channel.sent[-1]
    assert "🏆" in channel.sent[-1]["embed"].description
    # the buttons of every other message are gone
    removed = Counter(message for message, _ in channel.edits)
    assert removed == Counter(range(100, 100 + len(channel.sent)))


@pytest.mark.parametrize("players", [2, 3, 8])
def test_whole_game(cards_path, players):
    asyncio.run(play(cards_path, players))


def test_lobby_rules(cards_path):
    async def run():
        bot, channel, group, lobby = await open_game(cards_path, 1)
        with pytest.raises(RuleError):  # alone
            await lobby.start.callback(click(channel, 1))
        with pytest.raises(RuleError):  # twice
            await lobby.join.callback(click(channel, 1))
        with pytest.raises(RuleError):  # second game
            await group.start.callback(group, click(channel, 2), 5, None)
        await lobby.join.callback(click(channel, 2))
        with pytest.raises(RuleError):  # not the host
            await lobby.start.callback(click(channel, 2))
        await lobby.leave.callback(click(channel, 1))
        assert bot.sessions[channel.id].host == 2
        await lobby.leave.callback(click(channel, 2))
        assert bot.sessions == {}

    asyncio.run(run())


def test_old_hand_and_double_click(cards_path):
    async def run():
        bot, channel, _, lobby = await open_game(cards_path, 3)
        await lobby.start.callback(click(channel, 1))
        game = bot.sessions[channel.id].game
        player = game.current
        view = (await open_hand(bot, channel, player))["view"]
        view.quartet = game.held_quartets(player)[0]
        view.card = game.missing_cards(player, view.quartet)[0]
        view.target = game.possible_targets(player)[0]
        posts = len(channel.sent)
        clicks = [click(channel, player), click(channel, player)]
        await asyncio.gather(*(view.ask.callback(c) for c in clicks))
        assert len(channel.sent) == posts + 1
        told = sum(c.followup.send.await_count for c in clicks)
        assert told == 1

    asyncio.run(run())


def test_leave_kick_and_stop(cards_path):
    async def run():
        bot, channel, group, lobby = await open_game(cards_path, 4)
        await lobby.start.callback(click(channel, 1))
        session = bot.sessions[channel.id]
        with pytest.raises(RuleError):
            await group.kick.callback(
                group, click(channel, 2), SimpleNamespace(id=3)
            )
        await group.kick.callback(
            group, click(channel, 1), SimpleNamespace(id=3)
        )
        assert session.game.players == [1, 2, 4]
        await group.leave.callback(group, click(channel, 1))
        assert session.host == 2
        with pytest.raises(RuleError):
            await open_hand(bot, channel, 1)
        await group.table.callback(group, click(channel, 4))
        await group.stop.callback(group, click(channel, 2))
        assert bot.sessions == {}
        assert session.message_id is None

    asyncio.run(run())


def test_commands_can_be_sent_to_discord(cards_path):
    async def run():
        bot = QuartettBot(cards_path)
        command = bot.tree.get_command("quartett")
        names = {o["name"] for o in command.to_dict(bot.tree)["options"]}
        assert names == {"start", "table", "leave", "kick", "stop"}
        choices = await command.complete_deck(click(FakeChannel(), 1), "raid")
        assert [choice.name[-13:] for choice in choices] == ["(24 quartets)"]

    asyncio.run(run())


def test_start_opens_a_thread(cards_path):
    async def run():
        bot = QuartettBot(cards_path)
        thread = FakeChannel()
        thread.id, thread.mention = 6, "<#6>"
        thread.send = AsyncMock(return_value=SimpleNamespace(id=1))
        parent = MagicMock(spec=discord.TextChannel, id=5)
        parent.create_thread = AsyncMock(return_value=thread)
        group = bot.tree.get_command("quartett")
        await group.start.callback(group, click(parent, 1), 5, None)
        assert list(bot.sessions) == [thread.id]
        assert "view" in thread.send.await_args.kwargs

    asyncio.run(run())
