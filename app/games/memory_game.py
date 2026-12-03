"""The memory game (pexeso): find the pairs of bubbles.

A 5×5 grid: 24 face-down cards (12 pairs) and Bublina herself in the middle
square, which isn't a card. Every card is a bubble with a colour and a face;
the two cards of a pair match in both. The child turns two cards at a time:
a pair stays face up, two different cards turn back at the next move (the
page turns them back by itself after a moment).

Claude only picks the level: "easy" gives every pair its own colour, "normal"
uses six colours, each on two pairs with different faces, so the faces matter.

The layout stays on the server: the page sees only the cards that are face up.
"""
from __future__ import annotations

import random

from ..config import Settings
from .base import PLAYING, WON, Game, GameError

SIZE = 5
CELLS = SIZE * SIZE
CENTER = CELLS // 2                # Bublina's square, not a card
PAIRS = (CELLS - 1) // 2           # 12
LEVELS = ("easy", "normal")

# The page has a picture for each face and paints the bubble in the colour.
# Light enough for the dark face drawn on them, and far enough apart to tell.
COLORS = ["#f87171", "#fb923c", "#fde047", "#a3e635", "#34d399", "#22d3ee",
          "#93c5fd", "#818cf8", "#c084fc", "#f9a8d4", "#d6a36a", "#cbd5e1"]
FACES = ["happy", "laugh", "surprised", "wink", "silly", "sleepy", "love", "cool"]


def deal(level: str, rng: random.Random) -> list[tuple[str, str] | None]:
    """The 25 squares: a (colour, face) card twice for every pair, None in the middle."""
    if level == "easy":
        kinds = [(color, rng.choice(FACES)) for color in rng.sample(COLORS, PAIRS)]
    else:
        kinds = []
        for color in rng.sample(COLORS, PAIRS // 2):
            kinds += [(color, face) for face in rng.sample(FACES, 2)]
    cards = kinds * 2
    rng.shuffle(cards)
    cards.insert(CENTER, None)
    return cards


class MemoryGame(Game):
    kind = "memory_game"
    title = "memory game"

    def __init__(self, level="easy", rng: random.Random | None = None):
        self.level = level if level in LEVELS else "easy"
        self.cards = deal(self.level, rng or random.Random())
        self.matched: set[int] = set()
        self.open: list[int] = []        # face up but not (yet) a pair: 0, 1 or 2 squares
        self.turns = 0                   # pairs of cards turned
        self.last: dict = {}             # the latest move, for the page
        self.status = PLAYING

    # ------------------------------------------------ Claude's side

    @classmethod
    def enabled(cls, settings: Settings) -> bool:
        return settings.memory_game_enabled

    @classmethod
    def tool(cls, settings: Settings) -> dict:
        return {
            "description": (
                "Opens a memory game (pexeso, pairs) on the child's screen: a 5×5 grid of "
                f"face-down cards, {PAIRS} pairs of bubbles with different colours and faces, "
                "and you (Bublina) in the middle square. The child plays alone, turning two "
                "cards at a time to find the pairs. Use it when the child wants to play "
                "pexeso, memory or find the pairs. Level 'easy' gives every pair its own "
                "colour (for small children); 'normal' repeats the colours, so the faces "
                "tell the pairs apart."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "level": {"type": "string", "enum": list(LEVELS),
                              "description": "'easy' unless the child wants it harder or is "
                                             "older than about six."},
                },
                "required": ["level"],
            },
        }

    @classmethod
    def start(cls, tool_input: dict, settings: Settings) -> "MemoryGame":
        return cls(tool_input.get("level"))

    @classmethod
    def from_menu(cls, options: dict, language: str, settings: Settings) -> "MemoryGame":
        return cls(options.get("level"))

    def shown_input(self) -> dict:
        return {"level": self.level}

    def started(self) -> str:
        return (f"The memory game window opens on the child's screen after you speak: "
                f"{PAIRS} pairs of bubble cards, level {self.level}. The child plays alone; "
                "you'll get a note with the result when it closes.")

    def result(self) -> str:
        found = len(self.matched) // 2
        turns = f"{self.turns} turn" + ("" if self.turns == 1 else "s")
        if self.status == WON:
            return f"the child found all {PAIRS} pairs in {turns} (level {self.level})"
        return (f"the child closed the game before finishing, with {found} of {PAIRS} pairs "
                f"found in {turns}")

    # ------------------------------------------------ the page's side

    def move(self, data: dict) -> None:
        self.turn(data.get("card"))

    def turn(self, card) -> None:
        if self.finished:
            raise GameError("the game is over")
        if isinstance(card, bool) or not isinstance(card, int) or not 0 <= card < CELLS \
                or card == CENTER:
            raise GameError("pick a card")
        if len(self.open) == 2:          # two different cards turn back (the page has
            self.open = []               # already turned them, so either can be picked)
        if card in self.matched or card in self.open:
            self.last = {"repeat": True}
            return
        self.open.append(card)
        self.last = {"card": card}
        if len(self.open) < 2:
            return
        self.turns += 1
        a, b = self.open
        if self.cards[a] == self.cards[b]:
            self.matched |= {a, b}
            self.open = []
            self.last = {"card": card, "pair": [a, b]}
            if len(self.matched) == 2 * PAIRS:
                self.status = WON
        else:
            self.last = {"card": card, "miss": [a, b]}

    def give_up(self) -> None:
        if not self.finished:
            self.last = {}
        super().give_up()

    def state(self) -> dict:
        shown = set(range(CELLS)) if self.finished else self.matched | set(self.open)
        cards = [{"color": c[0], "face": c[1]} if c and i in shown else None
                 for i, c in enumerate(self.cards)]
        return {"size": SIZE, "center": CENTER, "cards": cards, "matched": sorted(self.matched),
                "open": list(self.open), "turns": self.turns, "pairs": len(self.matched) // 2,
                "total": PAIRS, "level": self.level, "last": dict(self.last)}


__all__ = ["CENTER", "CELLS", "COLORS", "FACES", "MemoryGame", "PAIRS", "deal"]
