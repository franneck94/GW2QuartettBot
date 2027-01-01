"""The rules of Supertrumpf: the best value takes the cards."""

from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Sequence
from dataclasses import dataclass
import random

from quartett.deck import CATEGORIES
from quartett.deck import Card
from quartett.game import RuleError


MIN_PLAYERS = 2
MAX_PLAYERS = 8
MAX_ROUNDS = 40  # a game until one player has all cards can take forever
STATS = (
    *(f"{category} rank" for category in CATEGORIES),
    "overall rank",
    "place",
    "kills",
    *(f"W{wing} kills" for wing in range(1, 9)),
)


@dataclass(frozen=True)
class Round:
    stat: str
    played: dict[int, Card]  # the top card of everybody who has cards
    winner: int | None  # None if the best value is there twice


class Supertrumpf:
    def __init__(
        self,
        players: Sequence[int],
        cards: Iterable[Card],
        count: int,
        rng: random.Random | None = None,
    ) -> None:
        if not MIN_PLAYERS <= len(players) <= MAX_PLAYERS:
            message = f"The game needs {MIN_PLAYERS} to {MAX_PLAYERS} players."
            raise RuleError(message)
        rng = rng or random.SystemRandom()
        pool = [c for c in cards if any(c.score(s) is not None for s in STATS)]
        count = min(count, len(pool))
        count -= count % len(players)  # everybody gets the same number
        if count < len(players):
            raise RuleError("There are not enough cards with values.")
        dealt = rng.sample(pool, count)
        self.players = list(players)
        self.stacks = {  # the top card is the first one
            player: dealt[index :: len(players)]
            for index, player in enumerate(players)
        }
        self.pot: list[Card] = []
        self.current = rng.choice(self.players)
        self.rounds = 0

    @property
    def active(self) -> list[int]:
        """Who still has cards."""
        return [p for p in self.players if self.stacks[p]]

    @property
    def is_finished(self) -> bool:
        return len(self.active) < MIN_PLAYERS or self.rounds >= MAX_ROUNDS

    @property
    def winners(self) -> list[int]:
        best = max(len(stack) for stack in self.stacks.values())
        return [p for p in self.players if len(self.stacks[p]) == best]

    def choices(self) -> list[str]:
        """The values of the top card of the current player."""
        top = self.stacks[self.current][0]
        return [s for s in STATS if top.score(s) is not None]

    def play(self, player: int, stat: str) -> Round:
        if self.is_finished:
            raise RuleError("The game is over.")
        if player != self.current:
            raise RuleError("It's not your turn.")
        if stat not in self.choices():
            raise RuleError("Your card doesn't have this value.")
        played = {p: self.stacks[p].pop(0) for p in self.active}
        scores = {
            p: score
            for p, card in played.items()
            if (score := card.score(stat)) is not None
        }
        best = max(scores.values())
        leaders = [p for p, score in scores.items() if score == best]
        winner = leaders[0] if len(leaders) == 1 else None
        self.rounds += 1
        self.pot.extend(played.values())
        if winner is not None:
            self.stacks[winner].extend(self.pot)
            self.pot = []
            self.current = winner
        elif not self.stacks[self.current] and self.active:
            start = self.players.index(self.current)
            order = self.players[start:] + self.players[:start]
            self.current = next(p for p in order if self.stacks[p])
        return Round(stat, played, winner)
