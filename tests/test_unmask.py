import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from quartett import pictures
from quartett.bot import QuartettBot
from quartett.deck import Card
from quartett.deck import find_decks
from quartett.deck import load_deck
from quartett.game import RuleError
from quartett.unmask import BOARD_SIZE
from quartett.unmask import SOLO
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

        with pytest.raises(RuleError):
            await TableView(bot.unmask).spectate.callback(click(channel, other))
        spectator = click(channel, 3)
        await TableView(bot.unmask).spectate.callback(spectator)
        shown = spectator.edit_original_response.await_args.kwargs
        assert len(shown["embeds"]) == 2
        assert len(shown["attachments"]) == 4

        game.ask(player, "Guardian?")
        await TableView(bot.unmask).yes.callback(click(channel, other))
        assert game.current == other
        assert spectator.edit_original_response.await_count == 2

        mine = click(channel, other)
        await show_board(bot.unmask, mine, session)
        await bot.unmask.update_views(session)
        assert mine.edit_original_response.await_count == 2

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


def test_no_card_twice():
    cards = [
        Card(n, "A", "a", Path(), boss)
        for n, boss in [(1, "Cairn"), (2, "Ura")]
    ]
    assert len(Unmask((1, 2), cards).cards) == 1


def test_board_picture(cards_path):
    cards = cards_of(cards_path)[:BOARD_SIZE]
    assert pictures.draw_board(cards, cards[:3]).startswith(b"\xff\xd8")
    assert pictures.draw_backs(len(cards), 3).startswith(b"\xff\xd8")


@pytest.mark.parametrize("is_yes", [True, False])
def test_boss_question_turns_down_cards(is_yes):
    cards = [
        Card(1, letter, letter, Path(), boss)
        for letter, boss in zip("ABCD", ["Cairn", "Cairn", "Ura", ""])
    ]
    game = Unmask((1, 2), cards)
    first = game.current
    game.secrets[game.opponent(first)] = game.cards[0 if is_yes else 2]
    assert game.ask_trait(first, "boss", "Cairn") == is_yes
    turned = {c.letter for c in game.ruled_out[first]}
    assert turned == ({"C", "D"} if is_yes else {"A", "B"})
    assert game.current == game.opponent(first)


def test_boss_from_file_name(tmp_path):
    for letter, end in zip("ABCD", ["_Soulless Horror", "_Ura", "", "_Cairn"]):
        (tmp_path / f"01{letter} Name.1234{end}.png").touch()
    cards = load_deck(tmp_path).quartets[1]
    assert [c.name for c in cards] == ["Name.1234"] * 4
    assert [c.boss for c in cards] == ["Soulless Horror", "Ura", "", "Cairn"]


def test_traits_from_json(tmp_path):
    deck = tmp_path / "Top"
    deck.mkdir()
    entries = []
    for letter in "ABCD":
        name = f"01{letter} Name.1234_Cairn.png"
        (deck / name).touch()
        entry = {"file": f"Top/{name}", "spec": "Druid", "rank": ""}
        groups = [
            {"name": f"W{n}", "kills": kills}
            for n, kills in enumerate(["1,200", "5", "5"], 1)
        ]
        entry["groups"] = groups
        entries.append({**entry, "category_ranks": {"Damage": "SS"}})
    (tmp_path / "cards.json").write_text(json.dumps({"cards": entries}))
    card = load_deck(deck).quartets[1][0]
    assert card.trait("spec") == "Druid"
    assert card.trait("class") == "Ranger"
    assert card.trait("Damage rank") == "SS"
    assert card.trait("overall rank") == ""
    assert card.has("wing with most logs", "W1")
    assert card.has("wing with least logs", "W2")
    assert card.has("wing with least logs", "W3")
    assert not card.has("wing with least logs", "W1")


def test_play_alone(cards_path):
    async def run():
        bot = QuartettBot(cards_path)
        channel = FakeChannel()
        channel.mention = "<#5>"
        channel.send = AsyncMock(return_value=SimpleNamespace(id=1))
        group = bot.tree.get_command("unmask")
        await group.start.callback(group, click(channel, 1), None)
        session = bot.unmask.sessions[channel.id]
        game = session.game
        start = channel.send.await_args.kwargs
        assert start["files"][0].filename == "board.jpg"
        assert f"{len(game.cards)} cards left" in start["embed"].description

        interaction = click(channel, 1)
        await show_board(bot.unmask, interaction, session)
        view = interaction.edit_original_response.await_args.kwargs["view"]
        assert view.ask not in view.children

        wrong = next(c for c in game.cards if c != game.secrets[SOLO])
        assert not game.guess(1, wrong)
        assert game.current == 1
        assert game.guess(1, game.secrets[SOLO])
        assert game.tries == 2
        await bot.unmask.post_table(session, "done")
        end = channel.send.await_args.kwargs
        assert "files" not in end
        assert f"{len(game.cards) - 1} cards left" in end["embed"].description
        assert not bot.unmask.sessions

    asyncio.run(run())


def test_own_question_only_once():
    card = Card(1, "A", "Name.1234", Path("1A.png"))
    game = Unmask((1, 2), [card])
    game.current = 1
    game.ask(1, "First?")
    game.answer(2)
    game.ask(2, "Mine?")
    game.answer(1)
    with pytest.raises(RuleError, match="only once"):
        game.ask(1, "Second?")
