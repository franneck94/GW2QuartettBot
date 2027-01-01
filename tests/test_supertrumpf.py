import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from quartett.bot import QuartettBot
from quartett.deck import Card
from quartett.game import RuleError
from quartett.supertrumpf import MAX_ROUNDS
from quartett.supertrumpf import Supertrumpf
from quartett.supertrumpf_bot import CardView
from quartett.supertrumpf_bot import LobbyView
from tests.test_bot import FakeChannel
from tests.test_bot import click


def card(number, **traits):
    return Card(number, "A", f"p{number}", Path(), traits=tuple(traits.items()))


def test_rules():
    game = Supertrumpf((1, 2), [card(n, place=str(n)) for n in (1, 2)], 2)
    with pytest.raises(RuleError):
        game.play(3 - game.current, "place")
    with pytest.raises(RuleError):
        game.play(game.current, "kills")
    best = next(p for p in game.players if game.stacks[p][0].quartet == 1)
    played = game.play(game.current, "place")
    assert played.winner == best  # the lower place is better
    assert game.is_finished and game.winners == [best]


def test_tie_keeps_cards_in_the_middle():
    cards = [card(n, kills="5") for n in range(4)]
    game = Supertrumpf((1, 2), cards, 4)
    first = game.current
    assert game.play(first, "kills").winner is None
    assert len(game.pot) == 2 and game.current == first
    game.play(first, "kills")
    assert game.is_finished and game.winners == [1, 2]


class Channel(FakeChannel):
    mention = "<#5>"

    async def send(self, **options):
        if "view" in options:
            options["view"].to_components()
        self.sent.append(options)
        return SimpleNamespace(id=len(self.sent))


def test_whole_game_in_discord():
    async def run():
        bot = QuartettBot(Path(__file__).parent.parent / "top100")
        channel = Channel()
        group = bot.tree.get_command("supertrumpf")
        await group.start.callback(group, click(channel, 1), 9)
        games = bot.supertrumpf
        await LobbyView(games).join.callback(click(channel, 2))
        await LobbyView(games).join.callback(click(channel, 3))
        await LobbyView(games).start.callback(click(channel, 1))
        game = games.sessions[channel.id].game
        assert [len(s) for s in game.stacks.values()] == [3, 3, 3]
        while games.sessions:
            interaction = click(channel, game.current)
            await CardView(games).card.callback(interaction)
            shown = interaction.edit_original_response.await_args.kwargs
            view = shown["view"]
            view.to_components()
            view.select._values = [game.choices()[0]]
            await view.select.callback(click(channel, game.current))
        assert game.is_finished and game.rounds <= MAX_ROUNDS
        assert "🏆" in channel.sent[-1]["embed"].description
        assert "view" not in channel.sent[-1]

    asyncio.run(run())
