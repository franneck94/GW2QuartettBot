"""Starts the bot with the settings from the file .env."""

from __future__ import annotations

import logging
from pathlib import Path
import sys

import discord
from dotenv import dotenv_values

from quartett.bot import QuartettBot
from quartett.deck import find_decks


PROJECT_PATH = Path(__file__).resolve().parent.parent


def main() -> int:
    discord.utils.setup_logging(level=logging.INFO)
    log = logging.getLogger("quartett")
    # Never from the environment, a DISCORD_TOKEN there can be of another bot,
    # and the commands of that one would be replaced.
    settings = dotenv_values(PROJECT_PATH / ".env", interpolate=False)
    token = (settings.get("DISCORD_TOKEN") or "").strip()
    cards = (settings.get("CARDS_DIR") or "").strip()
    if not token or not cards:
        log.error(
            "Set DISCORD_TOKEN and CARDS_DIR in %s", PROJECT_PATH / ".env"
        )
        return 1

    decks = find_decks(Path(cards))
    if not decks:
        log.warning("There are no exported cards in %s yet", cards)
    for deck in decks:
        log.info("Deck: %s, %d quartets", deck.name, len(deck.quartets))
    try:
        QuartettBot(Path(cards)).run(token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord does not accept the DISCORD_TOKEN")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
