"""The rules of Unmask: find out the secret card of the other player."""

from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Sequence
import random

from quartett.deck import Card
from quartett.game import RuleError


BOARD_SIZE = (
    24  # one less than the most options that a list in Discord can have
)


class Unmask:
    def __init__(
        self,
        players: tuple[int, int],
        cards: Iterable[Card],
        rng: random.Random | None = None,
    ) -> None:
        rng = rng or random.SystemRandom()
        pool = list(cards)
        self.cards = tuple(sorted(rng.sample(pool, min(BOARD_SIZE, len(pool)))))
        self.players = players
        self.secrets = {player: rng.choice(self.cards) for player in players}
        self.ruled_out: dict[int, set[Card]] = {p: set() for p in players}
        self.current = rng.choice(players)
        self.question: str | None = None  # the one that waits for its answer
        self.boss: str | None = None  # set if that question asks for a boss
        self.winner: int | None = None

    def opponent(self, player: int) -> int:
        return self.players[1 - self.players.index(player)]

    def rule_out(self, player: int, cards: Sequence[Card]) -> None:
        self.ruled_out[player] = set(cards)

    def ask(self, player: int, question: str, boss: str | None = None) -> None:
        self._check_turn(player)
        self.question, self.boss = question, boss

    def answer(self, player: int, is_yes: bool) -> str:
        """Ends the turn and returns the question that was answered."""
        if self.question is None or self.winner is not None:
            raise RuleError("There is no question to answer.")
        if player != self.opponent(self.current):
            raise RuleError("Only the other player can answer this.")
        question, self.question = self.question, None
        if self.boss is not None:  # turns down what the answer excludes
            self.ruled_out[self.current].update(
                c for c in self.cards if (c.boss == self.boss) != is_yes
            )
        self.current = player
        return question

    def guess(self, player: int, card: Card) -> bool:
        self._check_turn(player)
        if card == self.secrets[self.opponent(player)]:
            self.winner = player
            return True
        self.ruled_out[player].add(card)
        self.current = self.opponent(player)
        return False

    def _check_turn(self, player: int) -> None:
        if self.winner is not None:
            raise RuleError("The game is over.")
        if player != self.current:
            raise RuleError("It's not your turn.")
        if self.question is not None:
            raise RuleError("Your question is not answered yet.")
