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


SOLO = 0  # the opponent if somebody plays alone, no Discord user has this ID


class Unmask:
    def __init__(
        self,
        players: tuple[int, int],
        cards: Iterable[Card],
        rng: random.Random | None = None,
    ) -> None:
        rng = rng or random.SystemRandom()
        # one card per player, not one for DPS and one for Boon DPS
        pool = list({c.name: c for c in cards}.values())
        self.cards = tuple(sorted(rng.sample(pool, min(BOARD_SIZE, len(pool)))))
        self.players = players
        self.secrets = {player: rng.choice(self.cards) for player in players}
        self.ruled_out: dict[int, set[Card]] = {p: set() for p in players}
        self.current = rng.choice(players)
        self.question: str | None = None  # the one that waits for its answer
        self.asked: set[int] = set()  # a typed question is allowed once
        self.winner: int | None = None
        self.is_solo = SOLO in players
        self.tries = 0  # questions to the cards and guesses
        if self.is_solo:
            self.current = next(p for p in players if p != SOLO)

    def opponent(self, player: int) -> int:
        return self.players[1 - self.players.index(player)]

    def rule_out(self, player: int, cards: Sequence[Card]) -> None:
        self.ruled_out[player] = set(cards)

    def ask(self, player: int, question: str) -> None:
        self._check_turn(player)
        if player in self.asked:
            raise RuleError("You can ask your own question only once.")
        self.asked.add(player)
        self.question = question

    def ask_trait(self, player: int, trait: str, value: str) -> bool:
        """Answered by the cards: turns down the wrong ones, ends the turn."""
        self._check_turn(player)
        is_yes = self.secrets[self.opponent(player)].has(trait, value)
        self.ruled_out[player].update(
            c for c in self.cards if c.has(trait, value) != is_yes
        )
        self._end_try(player)
        return is_yes

    def answer(self, player: int) -> str:
        """Ends the turn and returns the question that was answered."""
        if self.question is None or self.winner is not None:
            raise RuleError("There is no question to answer.")
        if player != self.opponent(self.current):
            raise RuleError("Only the other player can answer this.")
        question, self.question = self.question, None
        self.current = player
        return question

    def guess(self, player: int, card: Card) -> bool:
        self._check_turn(player)
        self.tries += 1
        if card == self.secrets[self.opponent(player)]:
            self.winner = player
            return True
        self.ruled_out[player].add(card)
        if not self.is_solo:
            self.current = self.opponent(player)
        return False

    def _end_try(self, player: int) -> None:
        self.tries += 1
        if not self.is_solo:
            self.current = self.opponent(player)

    def _check_turn(self, player: int) -> None:
        if self.winner is not None:
            raise RuleError("The game is over.")
        if player != self.current:
            raise RuleError("It's not your turn.")
        if self.question is not None:
            raise RuleError("Your question is not answered yet.")
