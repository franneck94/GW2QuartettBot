from io import BytesIO
from pathlib import Path

from PIL import Image

from quartett import pictures
from quartett.deck import Card
from quartett.deck import find_decks


UPLOAD_LIMIT = 10_000_000


def test_sheets(cards_path):
    (deck,) = find_decks(cards_path)
    quartets = list(deck.quartets.values())
    for count in (1, 3, 4, 24):
        chosen = quartets[:count]
        hand = {cards[0] for cards in chosen}
        content = pictures.draw_quartets(chosen, hand)
        assert len(content) < UPLOAD_LIMIT
        with Image.open(BytesIO(content)) as sheet:
            assert sheet.format == "JPEG"
            # the first card is a picture, the second one is not
            y = pictures.GAP + 40
            first = sheet.getpixel((pictures.GAP + 40, y))
            second = sheet.getpixel(
                (pictures.GAP * 2 + pictures.CARD_SIZE[0] + 40, y)
            )
            assert first != second
            gray = pictures.MISSING_COLOR
            assert all(abs(a - b) < 8 for a, b in zip(second, gray))


def test_unreadable_picture(tmp_path: Path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"not a picture")
    card = Card(1, "A", "A name that is much too long for a card.1234", path)
    assert pictures.draw_card(card).startswith(b"\xff\xd8")
