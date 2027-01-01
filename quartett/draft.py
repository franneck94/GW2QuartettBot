"""The rules of Draft Duel: pick cards in turns, the better team wins."""

from __future__ import annotations

from collections.abc import Iterable
import random

from quartett.deck import CATEGORIES
from quartett.deck import Card
from quartett.game import RuleError


TEAM_SIZE = 5
POOL_SIZE = 12


class Draft:
    def __init__(
        self,
        players: tuple[int, int],
        cards: Iterable[Card],
        rng: random.Random | None = None,
    ) -> None:
        rng = rng or random.SystemRandom()
        # one card per player, and only cards with ranks
        pool = list(
            {
                c.name: c
                for c in cards
                if any(c.score(f"{k} rank") is not None for k in CATEGORIES)
            }.values()
        )
        if len(pool) < POOL_SIZE:
            raise RuleError("There are not enough cards with ranks.")
        self.pool = tuple(sorted(rng.sample(pool, POOL_SIZE)))
        self.players = players
        self.teams: dict[int, list[Card]] = {p: [] for p in players}
        first, second = rng.sample(players, 2)
        # 1, 2, 2, 1, 1, ... so the first pick is not that much better
        self.order = [
            first if turn % 4 in (0, 3) else second
            for turn in range(2 * TEAM_SIZE)
        ]

    @property
    def picks(self) -> int:
        return sum(map(len, self.teams.values()))

    @property
    def is_finished(self) -> bool:
        return self.picks == len(self.order)

    @property
    def current(self) -> int:
        return self.order[min(self.picks, len(self.order) - 1)]

    @property
    def open_cards(self) -> list[Card]:
        taken = {c for team in self.teams.values() for c in team}
        return [c for c in self.pool if c not in taken]

    def pick(self, player: int, code: str) -> Card:
        if self.is_finished:
            raise RuleError("The duel is over.")
        if player != self.current:
            raise RuleError("It's not your turn.")
        card = next((c for c in self.open_cards if c.code == code), None)
        if card is None:
            raise RuleError("This card is taken.")
        self.teams[player].append(card)
        return card

    def totals(self, category: str) -> tuple[int, int]:
        """The sum of each team, D counts 1 and SSS 10, unknown 0."""
        first, second = (
            sum(
                0
                if (score := c.score(f"{category} rank")) is None
                else score + 1
                for c in self.teams[player]
            )
            for player in self.players
        )
        return first, second

    @property
    def winner(self) -> int | None:
        """None for a draw."""
        totals = [self.totals(category) for category in CATEGORIES]
        difference = sum((a > b) - (a < b) for a, b in totals)
        if difference == 0:
            return None
        return self.players[0 if difference > 0 else 1]
