"""The rules of the game, without anything about Discord."""

from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Sequence
from dataclasses import dataclass
import random

from quartett.deck import QUARTET_SIZE
from quartett.deck import Card


MIN_PLAYERS = 2
MAX_PLAYERS = 8
# With two players and no pile, everybody would know the cards of the other one.
HAND_SIZE_OF_TWO = 7


class RuleError(Exception):
    """A move that is not allowed, the message is for the player."""


@dataclass(frozen=True)
class Completed:
    player: int
    quartet: int


@dataclass(frozen=True)
class Move:
    asker: int
    target: int
    card: Card
    is_hit: bool
    has_drawn: bool
    completed: tuple[Completed, ...]


class Game:
    def __init__(
        self,
        players: Sequence[int],
        quartets: Iterable[Sequence[Card]],
        rng: random.Random | None = None,
    ) -> None:
        if not MIN_PLAYERS <= len(players) <= MAX_PLAYERS:
            message = f"The game needs {MIN_PLAYERS} to {MAX_PLAYERS} players."
            raise RuleError(message)
        self._rng = rng or random.SystemRandom()
        self.quartets = {cards[0].quartet: tuple(cards) for cards in quartets}
        self.players = list(players)
        self.hands: dict[int, set[Card]] = {player: set() for player in players}
        self.completed: dict[int, list[int]] = {
            player: [] for player in players
        }
        self.pile = [card for cards in self.quartets.values() for card in cards]
        self._rng.shuffle(self.pile)
        self.current = self._rng.choice(self.players)

        dealt = len(self.pile)
        if len(players) == MIN_PLAYERS:
            dealt = min(HAND_SIZE_OF_TWO * MIN_PLAYERS, dealt)
        for index in range(dealt):
            player = self.players[index % len(self.players)]
            self.hands[player].add(self.pile.pop())
        self.dealt_quartets = self._settle()

    @property
    def is_finished(self) -> bool:
        return len(self.players) < MIN_PLAYERS or not (
            self.pile or any(self.hands.values())
        )

    @property
    def winners(self) -> list[int]:
        best = max(map(len, self.completed.values()), default=0)
        return [
            player
            for player, quartets in self.completed.items()
            if len(quartets) == best and best > 0
        ]

    def held_quartets(self, player: int) -> list[int]:
        return sorted({card.quartet for card in self.hands[player]})

    def missing_cards(self, player: int, quartet: int) -> list[Card]:
        """The cards of this quartet that the player can ask for."""
        hand = self.hands[player]
        cards = self.quartets[quartet]
        if hand.isdisjoint(cards):
            return []
        return [card for card in cards if card not in hand]

    def possible_targets(self, player: int) -> list[int]:
        return [
            other
            for other in self.players
            if other != player and self.hands[other]
        ]

    def ask(self, asker: int, target: int, card: Card) -> Move:
        if self.is_finished:
            raise RuleError("The game is over.")
        if asker != self.current:
            raise RuleError("It's not your turn.")
        if target not in self.possible_targets(asker):
            raise RuleError("You can't ask this player.")
        if card in self.hands[asker]:
            raise RuleError("You already have this card.")
        if card not in self.missing_cards(asker, card.quartet):
            raise RuleError("You need a card of this quartet to ask for it.")

        is_hit = card in self.hands[target]
        has_drawn = False
        if is_hit:
            self.hands[target].remove(card)
            self.hands[asker].add(card)
        else:
            if self.pile:
                self.hands[asker].add(self.pile.pop())
                has_drawn = True
            self.current = target
        return Move(asker, target, card, is_hit, has_drawn, self._settle())

    def remove(self, player: int) -> None:
        """The cards go to the pile, so that all quartets stay possible."""
        if self.current == player:
            self.current = self._next_player(player)
        self.players.remove(player)
        self.pile.extend(self.hands.pop(player))
        self._rng.shuffle(self.pile)
        # These quartets are out of the game, but nobody wins with them.
        del self.completed[player]
        if not self.is_finished:
            self._settle()

    def _next_player(self, player: int) -> int:
        index = self.players.index(player) + 1
        return self.players[index % len(self.players)]

    def _settle(self) -> tuple[Completed, ...]:
        """Lays down quartets, and nobody has an empty hand if avoidable."""
        completed = []
        for player in self.players:
            hand = self.hands[player]
            for quartet in self.held_quartets(player):
                cards = self.quartets[quartet]
                if sum(card in hand for card in cards) == QUARTET_SIZE:
                    hand.difference_update(cards)
                    self.completed[player].append(quartet)
                    completed.append(Completed(player, quartet))
            if not hand and self.pile:
                hand.add(self.pile.pop())
        if any(self.hands.values()):
            while not self.hands[self.current]:
                self.current = self._next_player(self.current)
        return tuple(completed)
