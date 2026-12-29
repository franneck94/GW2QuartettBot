"""Finds the decks that the "Export Top 100" button of the addon saved."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re


LETTERS = "ABCD"
QUARTET_SIZE = len(LETTERS)
# like "07B Name.1234_Cairn.png", older exports have no boss
FILE_PATTERN = re.compile(
    r"(\d{2})([A-D]) (.+?)(?:(?<=\.\d{4})_([^_]+))?\.png", re.IGNORECASE
)


@dataclass(frozen=True, order=True)
class Card:
    quartet: int
    letter: str
    name: str
    path: Path
    boss: str = ""

    @property
    def code(self) -> str:
        return f"{self.quartet}{self.letter}"


@dataclass(frozen=True)
class Deck:
    name: str
    # Only complete quartets, the export skips players that it cannot load.
    quartets: dict[int, tuple[Card, ...]]


def load_deck(folder: Path) -> Deck:
    found: dict[int, dict[str, Card]] = {}
    for path in sorted(folder.iterdir()):
        match = FILE_PATTERN.fullmatch(path.name)
        if match is None:
            continue
        quartet, letter = int(match[1]), match[2].upper()
        found.setdefault(quartet, {})[letter] = Card(
            quartet, letter, match[3], path, match[4] or ""
        )
    return Deck(
        folder.name,
        {
            quartet: tuple(cards[letter] for letter in LETTERS)
            for quartet, cards in sorted(found.items())
            if len(cards) == QUARTET_SIZE
        },
    )


def find_decks(root: Path) -> list[Deck]:
    """All decks with cards, the newest first.

    The root can be the folder of one deck, or contain several of them.
    """
    if not root.is_dir():
        return []
    folders = [root, *(path for path in root.iterdir() if path.is_dir())]
    folders.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return [deck for deck in map(load_deck, folders) if deck.quartets]
