# GW2 Quartett Bot

A Discord bot to play Quartett with the player cards from GW2 HelperBox. Only the person who runs the bot needs the addon and the cards, everybody else just needs Discord.

## Setup

1. **Export the cards:** in the game, open the **Wingman** tab of GW2 HelperBox and click **Export Top 100**. This takes some minutes.
2. **Create the bot:** open the [Discord Developer Portal](https://discord.com/developers/applications), click **New Application**, open **Bot**, and click **Reset Token** to get the token. The bot needs none of the privileged intents.
3. **Settings:** copy `.env.example` to `.env`. Enter the token as `DISCORD_TOKEN`, and the `cards` folder of the addon as `CARDS_DIR`. Never share the token, anybody who has it controls the bot. Use a new application for this bot, as it replaces all slash commands of its application.
4. **Start:** double-click `start.bat`. The first start installs what is needed and requires Python 3.11 or newer.
5. **Invite:** open the link that the bot shows after the start, and choose your server.

The bot runs as long as the window is open. A running game is lost when you close it.

`/games` shows all games and how to start them.

## Commands

| Command | |
|---|---|
| `/quartett start` | Opens a lobby in this channel. You can choose the number of quartets (5 to 25) and the deck. |
| `/quartett table` | Shows the game again at the bottom of the channel |
| `/quartett leave` | Leaves the game |
| `/quartett kick` | Removes a player, for example if they are away |
| `/quartett stop` | Ends the game |

Only the host, or somebody who can manage messages, can use `kick` and `stop`. `/quartett start` and `/unmask start` open a new thread for the game, use the other commands there. In a thread, the game starts in that thread. Each thread can have one game.

## Rules

- 2 to 8 players. All cards are dealt. With two players, everybody gets 7 cards and the others are the pile.
- **My hand** shows your cards, only you can see them. On your turn, choose a card and a player there, and click **Ask**.
- You can only ask for cards of a quartet that you already have a card of.
- If the player has the card, you get it and go again. If not, it's their turn, and you draw a card if there is a pile.
- Complete quartets are laid down automatically. Whoever has the most at the end wins.
- The cards of a player who leaves go to the pile. Their quartets are out of the game.
- Without any cards left, you draw one if there is a pile. Otherwise, you are skipped.

## Unmask

A second game with the same cards, for two players. Each gets a secret card out of a board of 24, and tries to find out the one of the other.

| Command | |
|---|---|
| `/unmask start` | Starts a game against somebody, or alone without an opponent |
| `/unmask table` | Shows the game again at the bottom of the channel |
| `/unmask stop` | Ends the game, for the two players or somebody who can manage messages |

- **My board** shows your cards and your secret card, only you can see them. Rule out cards there at any time. It is updated after every turn for 15 minutes after your last click on it, then click **My board** again.
- On your turn, and only once per game, ask your own yes or no question, for example about the profession or a rank on the card. The other player answers with **Yes** or **No**, then it's their turn.
- **Ask about the card** asks for its boss, class, spec, overall rank, one of the category ranks, like Damage, or the wing with the most or least logs. All but the boss need the `cards.json` of the export. The bot answers it right away and turns down all cards that it excludes.
- Instead of asking, you can guess. A right guess wins, a wrong one ends your turn.
- Alone, the bot has the secret card. Use **Ask about the card** and **Guess**, with as few tries as you can.
- Spectators see the board in the first message, and how many cards each player has left after every turn. With **Spectate**, they see both secret cards and boards, updated after every turn for 15 minutes. Then click it again. The two players cannot use it.
- Each channel or thread can have one game of Unmask.

## Higher or Lower

One card is shown. Guess whether the next one has a higher or a lower value, and build a streak. Play alone, or everybody in the channel shares one streak.

| Command | |
|---|---|
| `/higher start` | Starts a game. The value is the total kills, the overall rank, or a category rank. |
| `/higher table` | Shows the game again at the bottom of the channel |
| `/higher stop` | Ends the game, for whoever started it or somebody who can manage messages |

- The same value counts as right. The first wrong guess ends the game.

## Draft Duel

For two players. Both see 12 cards and take turns to draft 5 each, in the order 1, 2, 2, 1, 1, 2, and so on.

| Command | |
|---|---|
| `/draft start` | Starts a duel against somebody |
| `/draft table` | Shows the duel again at the bottom of the channel |
| `/draft stop` | Ends the duel, for the two players or somebody who can manage messages |

- After the draft, the ranks of each team are added up per category (Damage, Mechanics, Speed, Support, Teamplay). The higher sum wins the category, and most categories win the duel.
- A card without a rank in a category adds nothing there.

## Supertrumpf

Top Trumps for 2 to 8 players. The cards are dealt into stacks. On your turn, look at your top card and choose a value. The best value takes the top cards of everybody and chooses next.

| Command | |
|---|---|
| `/supertrumpf start` | Opens a lobby. You can choose the number of cards (8 to 100, 32 if left empty). |
| `/supertrumpf table` | Shows the game again at the bottom of the channel |
| `/supertrumpf stop` | Ends the game, for the players or somebody who can manage messages |

- Values are the ranks, the place, the total kills and the kills per wing. The lower place is better.
- If the best value is there twice, the cards stay in the middle for the winner of the next round.
- The game ends when one player is left with cards, or after 40 rounds. Then the most cards win.

Higher or Lower, Draft Duel and Supertrumpf need the `cards.json` of the export.

## Development

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m mypy
```

The rules in `quartett/game.py` know nothing about Discord, so they can be used for something else, too.
