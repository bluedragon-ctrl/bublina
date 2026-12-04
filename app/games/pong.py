"""Pong against Bublina, with three bubbles as lives.

The child's paddle is at the bottom, Bublina's at the top, and the ball is a
bubble. When the ball gets past Bublina, the child scores a point; when it
gets past the child, one of the child's three bubbles pops. Five points win,
three popped bubbles lose.

The ball moves many times a second, so the page plays the rallies itself. After
each point it sends the totals so far ({"score": 2, "missed": 1, "hits": 9});
the server keeps them, decides when the game is over and tells Claude how it
went. Totals rather than single points, so a move the page dropped (one still
on its way) is not lost. They can only grow.

Claude only picks the level: "easy" has a slow ball and a sleepy Bublina,
"normal" a faster ball and a quicker Bublina.
"""
from __future__ import annotations

from ..config import Settings
from .base import LOST, PLAYING, WON, Game, GameError

LIVES = 3          # the child's bubbles
GOAL = 5           # points to win
LEVELS = ("easy", "normal")
MAX_HITS = 10_000  # returns counted in one game (just a sanity limit)


def _count(data: dict, key: str, now: int, most: int) -> int:
    value = data.get(key, now)
    if isinstance(value, bool) or not isinstance(value, int) or not now <= value <= most:
        raise GameError(f"bad {key}")
    return value


class PongGame(Game):
    kind = "pong"
    title = "pong game"

    def __init__(self, level="easy"):
        self.level = level if level in LEVELS else "easy"
        self.score = 0       # the child's points
        self.missed = 0      # the child's popped bubbles (Bublina's points)
        self.hits = 0        # times the child sent the ball back
        self.status = PLAYING

    # ------------------------------------------------ Claude's side

    @classmethod
    def enabled(cls, settings: Settings) -> bool:
        return settings.pong_enabled

    @classmethod
    def tool(cls, settings: Settings) -> dict:
        return {
            "description": (
                "Opens a pong game on the child's screen: the child moves a paddle at the bottom "
                "(finger, mouse or arrow keys) and plays a bubble ball against you (Bublina), "
                f"whose paddle is at the top. The child has {LIVES} bubbles as lives; one pops "
                f"when the ball gets past them. {GOAL} points win. The child plays alone. Use it "
                "when the child wants to play pong, ping-pong, tennis or a ball game on the screen."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "level": {"type": "string", "enum": list(LEVELS),
                              "description": "'easy' (slow ball) unless the child wants it "
                                             "harder or is older than about six."},
                },
                "required": ["level"],
            },
        }

    @classmethod
    def start(cls, tool_input: dict, settings: Settings) -> "PongGame":
        return cls(tool_input.get("level"))

    @classmethod
    def from_menu(cls, options: dict, language: str, settings: Settings) -> "PongGame":
        return cls(options.get("level"))

    def shown_input(self) -> dict:
        return {"level": self.level}

    def started(self) -> str:
        return (f"The pong window opens on the child's screen after you speak: the child "
                f"against you, {LIVES} bubbles as lives, first to {GOAL} points wins, level "
                f"{self.level}. The child plays alone; you'll get a note with the result when "
                "it closes.")

    def result(self) -> str:
        score = f"{self.score} : {self.missed}"
        hits = f"sent the ball back {self.hits} time" + ("" if self.hits == 1 else "s")
        if self.status == WON:
            return f"the child beat you {score} and {hits} (level {self.level})"
        if self.status == LOST:
            return (f"you (Bublina) won {self.missed} : {self.score}; the child lost all "
                    f"{LIVES} bubbles but {hits}")
        return f"the child stopped the game at {score} (child : you) and {hits}"

    # ------------------------------------------------ the page's side

    def move(self, data: dict) -> None:
        if self.finished:
            raise GameError("the game is over")
        score = _count(data, "score", self.score, GOAL)
        missed = _count(data, "missed", self.missed, LIVES)
        hits = _count(data, "hits", self.hits, MAX_HITS)
        self.score, self.missed, self.hits = score, missed, hits
        if self.score >= GOAL:
            self.status = WON
        elif self.missed >= LIVES:
            self.status = LOST

    def state(self) -> dict:
        return {"level": self.level, "score": self.score, "missed": self.missed,
                "hits": self.hits, "lives": LIVES - self.missed, "max_lives": LIVES,
                "goal": GOAL}


__all__ = ["GOAL", "LIVES", "PongGame"]
