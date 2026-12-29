import asyncio

import pytest

from quartett import pictures
from quartett.bot import QuartettBot
from quartett.deck import find_decks
from quartett.game import RuleError
from quartett.unmask import BOARD_SIZE
from quartett.unmask import Unmask
from quartett.unmask_bot import BoardView
from quartett.unmask_bot import Session
from quartett.unmask_bot import TableView
from quartett.unmask_bot import show_board
from tests.test_bot import FakeChannel
from tests.test_bot import click


def cards_of(cards_path):
    deck = find_decks(cards_path)[0]
    return [card for quartet in deck.quartets.values() for card in quartet]


def test_rules(cards_path):
    game = Unmask((1, 2), cards_of(cards_path))
    assert len(game.cards) == BOARD_SIZE
    first, second = game.current, game.opponent(game.current)
    with pytest.raises(RuleError):
        game.ask(second, "?")
    game.ask(first, "Guardian?")
    with pytest.raises(RuleError):
        game.guess(first, game.cards[0])
    with pytest.raises(RuleError):
        game.answer(first)
    assert game.answer(second) == "Guardian?"
    wrong = next(c for c in game.cards if c != game.secrets[first])
    assert not game.guess(second, wrong)
    assert wrong in game.ruled_out[second]
    assert game.guess(first, game.secrets[second])
    assert game.winner == first
    with pytest.raises(RuleError):
        game.ask(first, "?")


class Channel(FakeChannel):
    async def send(self, **options):
        if "view" in options:
            options["view"].to_components()
        self.sent.append(options)
        return type("Message", (), {"id": len(self.sent)})


def test_views(cards_path):
    async def run():
        bot = QuartettBot(cards_path)
        channel = Channel()
        game = Unmask((1, 2), cards_of(cards_path))
        session = Session(channel, game, {1: "a", 2: "b"})
        bot.unmask.sessions[channel.id] = session
        player, other = game.current, game.opponent(game.current)

        interaction = click(channel, player)
        await show_board(bot.unmask, interaction, session)
        view = interaction.edit_original_response.await_args.kwargs["view"]
        view.to_components()

        game.ask(player, "Guardian?")
        await TableView(bot.unmask).yes.callback(click(channel, other))
        assert game.current == other

        view = BoardView(bot.unmask, session, other)
        assert view.guess_select not in view.children
        await view.guess.callback(click(channel, other))
        assert view.guess_select in view.children
        view.guess_select._values = [game.secrets[player].code]
        await view.guess_select.callback(click(channel, other))
        await view.guess.callback(click(channel, other))
        assert game.winner == other
        assert not bot.unmask.sessions
        assert "view" not in channel.sent[-1]

    asyncio.run(run())


def test_board_picture(cards_path):
    cards = cards_of(cards_path)[:BOARD_SIZE]
    assert pictures.draw_board(cards, cards[:3]).startswith(b"\xff\xd8")
    assert pictures.draw_backs(len(cards), 3).startswith(b"\xff\xd8")
