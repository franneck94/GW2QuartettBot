"""Pictures of cards for messages, small enough to load fast."""

from __future__ import annotations

from collections.abc import Collection
from collections.abc import Sequence
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image
from PIL import ImageDraw
from PIL import ImageFont

from quartett.deck import QUARTET_SIZE
from quartett.deck import Card


CARD_SIZE = (300, 450)
GAP = 12
GROUP_GAP = 44
BACKGROUND = (24, 25, 28)
MISSING_COLOR = (44, 46, 51)
UNREADABLE_COLOR = (112, 88, 36)  # a card in the hand without its picture
TEXT_COLOR = (150, 153, 160)
# Few columns, as Discord shows wide pictures very small.
MAX_ROWS_OF_ONE_COLUMN = 3
MAX_ROWS_OF_TWO_COLUMNS = 6
BOARD_COLUMNS = 6
BACK_SIZE = (100, 150)
BACK_COLOR = (116, 36, 40)


def _count_columns(quartets: int) -> int:
    if quartets <= MAX_ROWS_OF_ONE_COLUMN:
        return 1
    return 2 if quartets <= 2 * MAX_ROWS_OF_TWO_COLUMNS else 3


@lru_cache(maxsize=128)
def _load(path: Path) -> Image.Image | None:
    try:
        with Image.open(path) as picture:
            # Resizing is only correct with premultiplied transparency.
            small = picture.convert("RGBa").resize(
                CARD_SIZE, Image.Resampling.LANCZOS, reducing_gap=2.0
            )
            return small.convert("RGBA")
    except OSError:
        return None


def _draw_placeholder(
    sheet: Image.Image,
    card: Card,
    x: int,
    y: int,
    color: tuple[int, int, int],
) -> None:
    width, height = CARD_SIZE
    draw = ImageDraw.Draw(sheet)
    draw.rounded_rectangle(
        (x, y, x + width - 1, y + height - 1), 18, fill=color
    )
    center = x + width // 2
    draw.text(
        (center, y + height // 2 - 20),
        card.code,
        TEXT_COLOR,
        ImageFont.load_default(84),
        anchor="mm",
    )
    font_size = 26
    font = ImageFont.load_default(font_size)
    while font_size > 12 and draw.textlength(card.name, font) > width - 20:
        font_size -= 2
        font = ImageFont.load_default(font_size)
    draw.text(
        (center, y + height // 2 + 50), card.name, TEXT_COLOR, font, anchor="mm"
    )


def draw_quartets(
    quartets: Sequence[Sequence[Card]], hand: Collection[Card]
) -> bytes:
    """A JPEG with one row per quartet, cards outside the hand are gray."""
    width, height = CARD_SIZE
    columns = _count_columns(len(quartets))
    rows = -(-len(quartets) // columns)
    group_width = QUARTET_SIZE * (width + GAP) - GAP
    sheet = Image.new(
        "RGB",
        (
            columns * (group_width + GROUP_GAP) - GROUP_GAP + 2 * GAP,
            rows * (height + GAP) + GAP,
        ),
        BACKGROUND,
    )
    for index, cards in enumerate(quartets):
        row, column = divmod(index, columns)
        for position, card in enumerate(cards):
            x = GAP + column * (group_width + GROUP_GAP)
            x += position * (width + GAP)
            y = GAP + row * (height + GAP)
            is_held = card in hand
            picture = _load(card.path) if is_held else None
            if picture is None:
                color = UNREADABLE_COLOR if is_held else MISSING_COLOR
                _draw_placeholder(sheet, card, x, y, color)
            else:
                sheet.paste(picture, (x, y), picture)
    return _to_jpeg(sheet)


def draw_board(
    cards: Sequence[Card],
    ruled_out: Collection[Card],
    columns: int = BOARD_COLUMNS,
) -> bytes:
    """A JPEG with rows of cards, ruled out ones show only their name."""
    width, height = CARD_SIZE
    rows = -(-len(cards) // columns)
    sheet = Image.new(
        "RGB",
        (
            columns * (width + GAP) + GAP,
            rows * (height + GAP) + GAP,
        ),
        BACKGROUND,
    )
    for index, card in enumerate(cards):
        row, column = divmod(index, columns)
        x = GAP + column * (width + GAP)
        y = GAP + row * (height + GAP)
        is_open = card not in ruled_out
        picture = _load(card.path) if is_open else None
        if picture is None:
            color = UNREADABLE_COLOR if is_open else MISSING_COLOR
            _draw_placeholder(sheet, card, x, y, color)
        else:
            sheet.paste(picture, (x, y), picture)
    return _to_jpeg(sheet)


def draw_backs(total: int, down: int) -> bytes:
    """A JPEG with the backs of the cards of the other player.

    The turned down ones come last, so their places don't tell which they are.
    """
    width, height = BACK_SIZE
    columns = 2 * BOARD_COLUMNS
    rows = -(-total // columns)
    sheet = Image.new(
        "RGB",
        (columns * (width + GAP) + GAP, rows * (height + GAP) + GAP),
        BACKGROUND,
    )
    draw = ImageDraw.Draw(sheet)
    for index in range(total):
        row, column = divmod(index, columns)
        x = GAP + column * (width + GAP)
        y = GAP + row * (height + GAP)
        if index < total - down:
            box = (x, y, x + width - 1, y + height - 1)
            draw.rounded_rectangle(box, 8, BACK_COLOR, TEXT_COLOR, 3)
        else:  # lies flat
            box = (x, y + height - 30, x + width - 1, y + height - 1)
            draw.rounded_rectangle(box, 8, MISSING_COLOR)
    return _to_jpeg(sheet)


def draw_card(card: Card) -> bytes:
    sheet = Image.new("RGB", CARD_SIZE, BACKGROUND)
    picture = _load(card.path)
    if picture is None:
        _draw_placeholder(sheet, card, 0, 0, UNREADABLE_COLOR)
    else:
        sheet.paste(picture, (0, 0), picture)
    return _to_jpeg(sheet)


def _to_jpeg(picture: Image.Image) -> bytes:
    buffer = BytesIO()
    picture.save(buffer, "JPEG", quality=85)
    return buffer.getvalue()
