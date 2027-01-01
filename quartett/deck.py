"""Finds the decks that the "Export Top 100" button of the addon saved."""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
import json
from pathlib import Path
import re


LETTERS = "ABCD"
QUARTET_SIZE = len(LETTERS)
CATEGORIES = ("Damage", "Mechanics", "Speed", "Support", "Teamplay")
RANKS = ("D", "C", "C+", "B", "B+", "A", "A+", "S", "SS", "SSS")  # worst first
# like "07B Name.1234_Cairn.png", older exports have no boss
FILE_PATTERN = re.compile(
    r"(\d{2})([A-D]) (.+?)(?:(?<=\.\d{4})_([^_]+))?\.png", re.IGNORECASE
)
# the specs of each class, the class itself is also the name of its core spec
SPECS = {
    "Guardian": "Dragonhunter Firebrand Willbender Luminary",
    "Warrior": "Berserker Spellbreaker Bladesworn Paragon",
    "Engineer": "Scrapper Holosmith Mechanist Amalgam",
    "Ranger": "Druid Soulbeast Untamed Galeshot",
    "Thief": "Daredevil Deadeye Specter Antiquary",
    "Elementalist": "Tempest Weaver Catalyst Evoker",
    "Mesmer": "Chronomancer Mirage Virtuoso Troubadour",
    "Necromancer": "Reaper Scourge Harbinger Ritualist",
    "Revenant": "Herald Renegade Vindicator Conduit",
}
CLASS_OF = {
    spec: name
    for name, specs in SPECS.items()
    for spec in [name, *specs.split()]
}


@dataclass(frozen=True, order=True)
class Card:
    quartet: int
    letter: str
    name: str
    path: Path
    boss: str = ""
    # what else can be asked about, from cards.json
    traits: tuple[tuple[str, str], ...] = field(default=(), compare=False)

    def trait(self, name: str) -> str:
        """Empty if it is unknown."""
        return self.boss if name == "boss" else dict(self.traits).get(name, "")

    def has(self, name: str, value: str) -> bool:
        """A trait can have several values, like two wings with a tie."""
        return value in self.trait(name).split(", ")

    def score(self, stat: str) -> int | None:
        """Higher is better, None if it is unknown."""
        value = self.trait(stat)
        if stat.endswith("kills"):
            return int(value) if value else None
        if stat == "place":  # the first place is the best
            return -int(value) if value else None
        return RANKS.index(value) if value in RANKS else None

    @property
    def code(self) -> str:
        return f"{self.quartet}{self.letter}"


@dataclass(frozen=True)
class Deck:
    name: str
    # Only complete quartets, the export skips players that it cannot load.
    quartets: dict[int, tuple[Card, ...]]


def _load_traits(folder: Path) -> dict[str, tuple[tuple[str, str], ...]]:
    """By file name. The cards.json is in the deck folder or next to it."""
    for path in (folder / "cards.json", folder.parent / "cards.json"):
        try:
            data = json.loads(path.read_text("utf-8"))
            # newer exports have one list per role instead of "cards"
            entries = data.get("cards") or data["dps"] + data["boon_dps"]
            found = {}
            for entry in entries:
                parent, _, name = entry["file"].rpartition("/")
                if path.parent != folder and parent != folder.name:
                    continue
                traits = {
                    "class": CLASS_OF.get(entry.get("spec")),
                    "spec": entry.get("spec"),
                    "overall rank": entry.get("rank"),
                    "place": str(entry.get("place") or ""),
                }
                for category, rank in entry.get("category_ranks", {}).items():
                    traits[f"{category} rank"] = rank
                kills = 0
                wings: dict[str, int] = {}
                for group in entry.get("groups", ()):
                    number = int(group["kills"].replace(",", ""))
                    traits[f"{group['name']} kills"] = str(number)
                    kills += number
                    if re.fullmatch(r"W\d+", group["name"]):
                        wings[group["name"]] = number
                traits["kills"] = str(kills) if kills else None
                if any(wings.values()):
                    for which, best in (("most", max), ("least", min)):
                        target = best(wings.values())
                        traits[f"wing with {which} logs"] = ", ".join(
                            w for w, n in wings.items() if n == target
                        )
                found[name] = tuple((k, v) for k, v in traits.items() if v)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        return found
    return {}


def load_deck(folder: Path) -> Deck:
    traits = _load_traits(folder)
    found: dict[int, dict[str, Card]] = {}
    for path in sorted(folder.iterdir()):
        match = FILE_PATTERN.fullmatch(path.name)
        if match is None:
            continue
        quartet, letter = int(match[1]), match[2].upper()
        found.setdefault(quartet, {})[letter] = Card(
            quartet,
            letter,
            match[3],
            path,
            match[4] or "",
            traits.get(path.name, ()),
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
