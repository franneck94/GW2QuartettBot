"""The rules of Higher or Lower: is the value of the next card higher?"""

from __future__ import annotations

from collections.abc import Iterable
import random

from quartett.deck import Card
from quartett.game import RuleError


class HigherLower:
    def __init__(
        self,
        cards: Iterable[Card],
        stat: str,
        rng: random.Random | None = None,
    ) -> None:
        rng = rng or random.SystemRandom()
        self.stat = stat
        self.pile = [c for c in cards if c.score(stat) is not None]
        if len(self.pile) < 2:
            raise RuleError("The cards don't have this value.")
        rng.shuffle(self.pile)
        self.card = self.pile.pop()
        self.streak = 0
        self.is_over = False

    def guess(self, is_higher: bool) -> bool:
        """Turns the next card. The same value is always right."""
        if self.is_over:
            raise RuleError("The game is over.")
        old, self.card = self.card, self.pile.pop()
        difference = (self.card.score(self.stat) or 0) - (
            old.score(self.stat) or 0
        )
        is_right = difference >= 0 if is_higher else difference <= 0
        if is_right:
            self.streak += 1
        self.is_over = not is_right or not self.pile
        return is_right
