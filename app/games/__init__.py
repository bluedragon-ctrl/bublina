"""Games the child plays in a window, without Claude (see base.py).

This module is the glue: the tools Claude sees, starting a game from a tool
call, and the session's ``Slot`` that holds the game being played.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from ..safety import Blocklist
from .base import DONE, GIVEN_UP, LOST, PLAYING, WON, Game, GameError
from .memory_game import MemoryGame
from .word_game import WordGame

GAMES: dict[str, type[Game]] = {game.kind: game for game in (WordGame, MemoryGame)}
MAX_MOVE_CHARS = 200

__all__ = ["DONE", "GAMES", "GIVEN_UP", "LOST", "PLAYING", "WON", "Game", "GameError", "Slot",
           "definitions", "start"]


@dataclass
class Slot:
    """Holds one conversation's game (or none). A new game replaces the old one."""
    game: Game | None = None

    def move(self, data) -> dict | None:
        """Make one move. The board for the page, or None when no game is going on."""
        game = self.game
        if game is None or game.finished:
            return None
        if not isinstance(data, dict) or len(str(data)) > MAX_MOVE_CHARS:
            raise GameError("bad move")
        game.move(data)
        return game.for_page()

    def end(self) -> str | None:
        """The window closed: Claude's note about the game, which is then forgotten."""
        game, self.game = self.game, None
        if game is None:
            return None
        game.give_up()
        return game.note()


def definitions(settings: Settings) -> list[dict]:
    """Tool definitions for the enabled games."""
    return [{"name": kind, **game.tool(settings)}
            for kind, game in GAMES.items() if game.enabled(settings)]


def available(name: str, settings: Settings) -> bool:
    return name in GAMES and GAMES[name].enabled(settings)


def start(name: str, tool_input: dict, settings: Settings, slot: Slot,
          blocklist: Blocklist) -> tuple[dict, dict, str]:
    """Start a game from Claude's tool call: (shown input, page state, result for
    Claude). The input (e.g. a secret word) must pass the blocklist. Raises GameError."""
    if blocklist.find(" ".join(str(v) for v in tool_input.values())):
        raise GameError("that isn't suitable for children; pick something else")
    game = GAMES[name].start(tool_input, settings)
    slot.game = game
    return game.shown_input(), game.for_page(), game.started()

