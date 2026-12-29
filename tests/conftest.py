from pathlib import Path

from PIL import Image
import pytest


@pytest.fixture(scope="session")
def cards_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder with one deck as the addon exports it, 02C is missing."""
    root = tmp_path_factory.mktemp("cards")
    folder = root / "Top 100 Raids 2026-12-29 20-00-00"
    folder.mkdir()
    for quartet in range(1, 26):
        for index, letter in enumerate("ABCD"):
            if (quartet, letter) == (2, "C"):
                continue
            color = (quartet * 10, 60 * index, 120, 255)
            picture = Image.new("RGBA", (120, 180), color)
            picture.save(
                folder
                / f"{quartet:02}{letter} Some_Player {quartet}-{index}.1234.png"
            )
    return root
