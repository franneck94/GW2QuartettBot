from pathlib import Path
import random

import pytest

from quartett.deck import Card
from quartett.game import Game
from quartett.game import RuleError


def make_quartets(count):
    return [
        tuple(Card(n, letter, f"{n}{letter}", Path()) for letter in "ABCD")
        for n in range(1, count + 1)
    ]


def make_game(players=3, quartets=10, seed=0):
    return Game(range(players), make_quartets(quartets), random.Random(seed))


def check(game, lost=0):
    """No card appears twice or gets lost, and the turn is always possible."""
    cards = [
        *game.pile,
        *(card for hand in game.hands.values() for card in hand),
    ]
    done = sum(map(len, game.completed.values()))
    assert len(cards) == len(set(cards))
    assert len(cards) + 4 * (done + lost) == 4 * len(game.quartets)
    if not game.is_finished:
        assert game.possible_targets(game.current)
        assert game.held_quartets(game.current)
        for number in game.held_quartets(game.current):
            assert 1 <= len(game.missing_cards(game.current, number)) <= 3


def random_move(game, rng):
    player = game.current
    number = rng.choice(game.held_quartets(player))
    return game.ask(
        player,
        rng.choice(game.possible_targets(player)),
        rng.choice(game.missing_cards(player, number)),
    )


@pytest.mark.parametrize("players", range(2, 9))
@pytest.mark.parametrize("quartets", [5, 10, 25])
def test_random_games_end(players, quartets):
    for seed in range(20):
        rng = random.Random(seed)
        game = make_game(players, quartets, seed)
        check(game)
        for _ in range(20_000):
            if game.is_finished:
                break
            asker = game.current
            move = random_move(game, rng)
            check(game)
            if not move.is_hit and not game.is_finished:
                assert move.asker == asker
        assert game.is_finished
        assert sum(map(len, game.completed.values())) == quartets
        assert game.winners


@pytest.mark.parametrize("players", [3, 5, 8])
def test_players_leave(players):
    for seed in range(50):
        rng = random.Random(seed)
        game = make_game(players, 10, seed)
        lost = 0
        while len(game.players) > 2:
            for _ in range(5):
                if not game.is_finished:
                    random_move(game, rng)
            if game.is_finished:
                break
            leaver = rng.choice(game.players)
            lost += len(game.completed[leaver])
            game.remove(leaver)
            check(game, lost)
        for _ in range(20_000):
            if game.is_finished:
                break
            random_move(game, rng)
            check(game, lost)
        assert game.is_finished


def test_last_player_ends_the_game():
    game = make_game(2)
    game.remove(0)
    assert game.is_finished


def fixed_game():
    """Player 0 has 1A 1B 1C 2A, player 1 has 1D 2B, player 2 the others."""
    game = make_game(3, 2)
    one, two = game.quartets[1], game.quartets[2]
    game.hands = {0: {*one[:3], two[0]}, 1: {one[3], two[1]}, 2: {*two[2:]}}
    game.completed = {0: [], 1: [], 2: []}
    game.current = 0
    return game, one, two


def test_hit_completes_and_goes_again():
    game, one, _ = fixed_game()
    move = game.ask(0, 1, one[3])
    assert move.is_hit
    assert [(done.player, done.quartet) for done in move.completed] == [(0, 1)]
    assert game.completed[0] == [1]
    assert game.current == 0


def test_miss_passes_the_turn_to_the_asked_player():
    game, one, _ = fixed_game()
    move = game.ask(0, 2, one[3])
    assert not move.is_hit
    assert not move.has_drawn
    assert game.current == 2


def test_forbidden_moves_change_nothing():
    game, one, two = fixed_game()
    for asker, target, card in [
        (1, 0, one[0]),  # not the turn
        (0, 0, one[3]),  # asks themselves
        (0, 1, one[0]),  # already has it
        (0, 9, one[3]),  # unknown player
    ]:
        with pytest.raises(RuleError):
            game.ask(asker, target, card)
    game.current = 2
    with pytest.raises(RuleError):
        game.ask(2, 0, one[0])  # has no card of the quartet
    assert game.hands[2] == set(two[2:])


def test_number_of_players():
    for players in (1, 9):
        with pytest.raises(RuleError):
            make_game(players)
