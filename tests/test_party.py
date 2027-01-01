import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from quartett.bot import QuartettBot
from quartett.deck import CATEGORIES
from quartett.deck import Card
from quartett.deck import load_deck
from quartett.draft import TEAM_SIZE
from quartett.draft import Draft
from quartett.draft_bot import DraftView
from quartett.game import RuleError
from quartett.higher import HigherLower
from quartett.higher_bot import HigherView
from tests.test_bot import FakeChannel
from tests.test_bot import click


def card(number, **traits):
    return Card(number, "A", f"p{number}", Path(), traits=tuple(traits.items()))


def ranked(number, rank):
    return Card(
        number,
        "A",
        f"p{number}",
        Path(),
        traits=tuple((f"{c} rank", rank) for c in CATEGORIES),
    )


def test_ranks_of_export_with_two_lists():
    deck = load_deck(Path(__file__).parent.parent / "top100")
    first = deck.quartets[1][0]
    assert first.score("kills") and first.score("Damage rank") is not None


def test_higher_rules():
    game = HigherLower([card(n, kills=str(n)) for n in range(3)], "kills")
    is_higher = game.pile[-1].score("kills") > game.card.score("kills")
    assert game.guess(is_higher)
    assert game.streak == 1
    is_higher = game.pile[-1].score("kills") > game.card.score("kills")
    assert not game.guess(not is_higher)
    assert game.is_over and game.streak == 1
    with pytest.raises(RuleError):
        game.guess(True)


def test_draft_rules():
    cards = [ranked(n, "SSS" if n < 5 else "D") for n in range(12)]
    game = Draft((1, 2), cards)
    with pytest.raises(RuleError):
        game.pick(3 - game.current, game.pool[0].code)
    first = game.current
    while not game.is_finished:
        game.pick(game.current, max(game.open_cards, key=sum_of).code)
    assert [len(team) for team in game.teams.values()] == [TEAM_SIZE] * 2
    assert game.winner == first
    with pytest.raises(RuleError):
        game.pick(first, game.open_cards[0].code)


def sum_of(c):
    return sum(c.score(f"{k} rank") for k in CATEGORIES)


class Channel(FakeChannel):
    mention = "<#5>"

    async def send(self, **options):
        if "view" in options:
            options["view"].to_components()
        self.sent.append(options)
        return SimpleNamespace(id=len(self.sent))


def test_play_both_in_discord():
    async def run():
        bot = QuartettBot(Path(__file__).parent.parent / "top100")
        channel = Channel()
        group = bot.tree.get_command("higher")
        await group.start.callback(group, click(channel, 1), "kills")
        view = HigherView(bot.higher)
        old = click(channel, 2)
        old.message.id = 99
        streak = bot.higher.sessions[channel.id].game.streak
        await view.higher.callback(old)
        old.followup.send.assert_awaited_once()
        assert bot.higher.sessions[channel.id].game.streak == streak
        while bot.higher.sessions:
            interaction = click(channel, 2)
            interaction.message.id = len(channel.sent)
            await view.higher.callback(interaction)
        assert "view" not in channel.sent[-1]

        group = bot.tree.get_command("draft")
        opponent = SimpleNamespace(
            id=2, bot=False, display_name="b", mention="<@2>"
        )
        await group.start.callback(group, click(channel, 1), opponent)
        game = bot.draft.sessions[channel.id].game
        while bot.draft.sessions:
            view = channel.sent[-1]["view"]
            assert isinstance(view, DraftView)
            view.select._values = [game.open_cards[0].code]
            await view.select.callback(click(channel, game.current))
        assert game.is_finished
        assert "wins" in channel.sent[-1]["embed"].description or (
            "draw" in channel.sent[-1]["embed"].description
        )

    asyncio.run(run())


def test_games_lists_every_game():
    async def run():
        bot = QuartettBot(Path())
        interaction = click(FakeChannel(), 1)
        await bot.tree.get_command("games").callback(interaction)
        sent = interaction.response.send_message.await_args.kwargs
        for command in bot.tree.get_commands():
            if command.name != "games":
                assert f"/{command.name} start" in sent["embed"].description

    asyncio.run(run())
