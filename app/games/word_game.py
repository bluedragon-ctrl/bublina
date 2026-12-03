"""The word game ("Bubliny"): guess the secret word letter by letter.

It works like hangman (šibenice), but nobody hangs: every wrong letter pops
one of the bubbles, and the game is lost when the last bubble pops. Claude
picks the word and a hint; the child guesses in the game window.

The word stays on the server, so the page can't give it away early. Letters
are compared without diacritics, so guessing "C" also uncovers "Č": children
can't be expected to tell them apart.
"""
from __future__ import annotations

import json
import random
import unicodedata
from functools import lru_cache
from pathlib import Path

from ..config import Settings
from .base import GIVEN_UP, LOST, PLAYING, WON, Game, GameError

BUBBLES = 8              # wrong guesses allowed
MIN_LETTERS = 3
MAX_LETTERS = 12
MAX_HINT_CHARS = 40


def base_letter(ch: str) -> str:
    """'č' -> 'C', 'á' -> 'A'."""
    decomposed = unicodedata.normalize("NFKD", ch)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).upper()


def _clean_word(word) -> str:
    word = " ".join(str(word or "").split()).upper()
    if not word:
        raise GameError("give the secret word")
    if not all(ch.isalpha() for ch in word):
        raise GameError("the word must be one word with letters only (no spaces, digits or "
                        "punctuation)")
    if not MIN_LETTERS <= len(word) <= MAX_LETTERS:
        raise GameError(f"the word must have {MIN_LETTERS} to {MAX_LETTERS} letters")
    return word


def _clean_letter(letter) -> str:
    letter = base_letter(str(letter or "").strip())
    if len(letter) != 1 or not letter.isalpha():
        raise GameError("give exactly one letter")
    return letter


@lru_cache(maxsize=4)
def menu_words(path: Path) -> dict[str, list[dict]]:
    """prompts/words.json: words and hints per language, for games started from the menu."""
    return json.loads(path.read_text(encoding="utf-8"))


class WordGame(Game):
    kind = "word_game"
    title = "word game"

    def __init__(self, word, hint=""):
        self.word = _clean_word(word)       # upper case, with diacritics: "KOČKA"
        self.hint = " ".join(str(hint or "").split())[:MAX_HINT_CHARS]
        self.guessed: list[str] = []         # base letters, in order
        self.wrong: list[str] = []           # wrong base letters, in order
        self.last: dict = {}                 # the latest guess, for the page
        self.status = PLAYING

    # ------------------------------------------------ Claude's side

    @classmethod
    def enabled(cls, settings: Settings) -> bool:
        return settings.word_game_enabled

    @classmethod
    def tool(cls, settings: Settings) -> dict:
        return {
            "description": (
                "Opens a word-guessing game on the child's screen, like hangman (šibenice) but "
                "with bubbles: a blank box for every letter of a secret word and "
                f"{BUBBLES} bubbles. The child plays alone by tapping letters; every wrong "
                "letter pops a bubble. Use it when the child wants to play hangman, šibenice, "
                "guess a word or a letter game. You choose the secret word: one ordinary word "
                f"in the child's language that a child knows ({MIN_LETTERS} to {MAX_LETTERS} "
                "letters; 4 to 6 for small children), and a hint (a category like 'zvíře', "
                "'jídlo', 'v kuchyni'). Pick a different word each game."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "word": {"type": "string", "description": "The secret word."},
                    "hint": {"type": "string",
                             "description": "A short category shown on the screen, in the "
                                            "child's language."},
                },
                "required": ["word", "hint"],
            },
        }

    @classmethod
    def start(cls, tool_input: dict, settings: Settings) -> "WordGame":
        return cls(tool_input.get("word"), tool_input.get("hint"))

    @classmethod
    def from_menu(cls, options: dict, language: str, settings: Settings) -> "WordGame":
        words = menu_words(settings.prompts_dir / "words.json")
        choices = words.get(language) or words.get(settings.language) or words.get("cs") or []
        if not choices:
            raise GameError("no words for the menu")
        pick = random.choice(choices)
        return cls(pick["word"], pick.get("hint", ""))

    def shown_input(self) -> dict:
        return {"hint": self.hint, "letters": len(self.word)}

    def started(self) -> str:
        # Models often miscount letters, so Bublina is given the number to say.
        return (f"The game window opens on the child's screen after you speak: "
                f"{len(self.word)} empty boxes and the hint. The word has exactly "
                f"{len(self.word)} letters: if you mention how many, say {len(self.word)}, "
                "don't count them yourself. The child plays alone; you'll get a note with the "
                "result when it closes.")

    def result(self) -> str:
        misses = len(self.wrong)
        wrong = f"{misses} wrong guess" + ("" if misses == 1 else "es")
        if self.status == WON:
            return f"the child guessed the word {self.word} with {wrong}"
        if self.status == LOST:
            return (f"all the bubbles popped, so the child didn't guess it; the word was "
                    f"{self.word}, and they had found {self.board_text()}")
        return (f"the child closed the game before finishing; the word was {self.word}, and "
                f"they had found {self.board_text()} with {wrong}")

    # ------------------------------------------------ the page's side

    @property
    def bubbles_left(self) -> int:
        return max(BUBBLES - len(self.wrong), 0)

    def board(self) -> list[str | None]:
        """One entry per letter: the letter once uncovered, else None.

        A finished game doesn't fill in the rest (``state`` adds the word), so
        the page can show which letters the child found.
        """
        return [ch if base_letter(ch) in self.guessed else None for ch in self.word]

    def board_text(self) -> str:
        return " ".join(ch or "_" for ch in self.board())

    def move(self, data: dict) -> None:
        self.guess(data.get("letter"))

    def guess(self, letter) -> None:
        if self.finished:
            raise GameError("the game is over")
        letter = _clean_letter(letter)
        if letter in self.guessed:
            self.last = {"letter": letter, "repeat": True}
            return
        self.guessed.append(letter)
        hit = any(base_letter(ch) == letter for ch in self.word)
        self.last = {"letter": letter, "hit": hit}
        if not hit:
            self.wrong.append(letter)
            if not self.bubbles_left:
                self.status = LOST
        elif all(self.board()):
            self.status = WON

    def give_up(self) -> None:
        if not self.finished:
            self.last = {}
        super().give_up()

    def state(self) -> dict:
        data = {"hint": self.hint, "board": self.board(), "guessed": list(self.guessed),
                "wrong": list(self.wrong), "bubbles": self.bubbles_left, "max": BUBBLES,
                "last": dict(self.last)}
        if self.finished:
            data["word"] = self.word
        return data


__all__ = ["BUBBLES", "GIVEN_UP", "WordGame", "base_letter"]
