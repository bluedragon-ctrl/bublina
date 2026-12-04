"""What every game in a window has in common.

A game is started by Claude through a tool (the tool's name is the game's
``kind``). The child then plays it in a window on the page; each move goes to
``POST /api/game/move`` and is handled by ``Game.move`` here, with no call to
Claude. When the window closes, ``POST /api/game/end`` gives Claude one note
(``Game.result``) so Bublina can comment. A game costs two Claude turns.

To add a game, subclass ``Game`` (see word_game.py), add it to ``GAMES`` in
``__init__.py`` and write its page part in ``static/js/games/<kind>.js``.

A game can also be started from the page's game menu, without Claude: then
``from_menu`` builds it and the end is a fixed line, not a Claude turn.
"""
from __future__ import annotations

from typing import ClassVar

from ..config import Settings

PLAYING, WON, LOST, GIVEN_UP, DONE = "playing", "won", "lost", "given_up", "done"


def next_level(levels: tuple[str, ...], level: str, *, up: bool, down: bool) -> str | None:
    """The level to suggest after a game: one up after an easy win, one down after a
    hard loss, None to stay (or at either end of the ladder)."""
    i = levels.index(level)
    if up and i + 1 < len(levels):
        return levels[i + 1]
    if down and not up and i > 0:
        return levels[i - 1]
    return None


class GameError(ValueError):
    """The game can't start or the move can't be made. The message goes back to
    Claude (at the start) or to the page (for a move)."""


class Game:
    kind: ClassVar[str] = ""      # the tool's name and the page module's file name
    title: ClassVar[str] = ""     # in English, for Claude's note: "word game"

    # playing | won | lost | given_up, or done for games nobody wins
    status: str = PLAYING

    # ------------------------------------------------ Claude's side

    @classmethod
    def enabled(cls, settings: Settings) -> bool:
        return True

    @classmethod
    def tool(cls, settings: Settings) -> dict:
        """The tool's description and input_schema (the name is added from ``kind``)."""
        raise NotImplementedError

    @classmethod
    def start(cls, tool_input: dict, settings: Settings) -> "Game":
        """A new game from Claude's tool input. Raises GameError."""
        raise NotImplementedError

    @classmethod
    def from_menu(cls, options: dict, language: str, settings: Settings) -> "Game":
        """A new game the child picked in the game menu (no Claude). ``options``
        come from the page, e.g. {"level": "normal"}. Raises GameError."""
        raise GameError("this game can't be started from the menu")

    def shown_input(self) -> dict:
        """The tool input as the logs and the tool card show it: no secrets."""
        return {}

    def started(self) -> str:
        """The tool result: what Claude should know now that the window opens."""
        return (f"The {self.title} window opens on the child's screen after you speak. The "
                "child plays alone; you'll get a note with the result when it closes.")

    def result(self) -> str:
        """How it went, for Claude's note when the window has closed."""
        raise NotImplementedError

    # ------------------------------------------------ the page's side

    @property
    def finished(self) -> bool:
        return self.status != PLAYING

    def move(self, data: dict) -> None:
        """One move from the page, e.g. {"letter": "K"}. Raises GameError."""
        raise NotImplementedError

    def give_up(self) -> None:
        """The window closed before the game was over."""
        if not self.finished:
            self.status = GIVEN_UP

    def state(self) -> dict:
        """What the page draws. Keep secrets out until the game is finished."""
        raise NotImplementedError

    def for_page(self) -> dict:
        return {"kind": self.kind, "status": self.status, **self.state()}

    def note(self) -> str:
        return f"(Note from the {self.title} window, not the child's words: {self.result()}.)"
