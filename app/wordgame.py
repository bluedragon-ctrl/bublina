"""The word game ("Bubliny"): guess the secret word letter by letter.

It works like hangman (šibenice), but nobody hangs: every wrong letter pops
one of the bubbles, and the game is lost when the last bubble pops.

Claude only starts a game (it picks the word and a hint with the word_game
tool). The child then plays in a window on the page, and each letter is
checked here, through /api/game/guess, with no call to Claude: a whole game
costs two Claude turns, not one per letter. When the window closes, Claude
gets one note with the result (``result_note``) and comments on it.

The word stays on the server, so the page can't give it away early. Letters
are compared without diacritics, so guessing "C" also uncovers "Č": children
(and speech-to-text) can't be expected to tell them apart.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

BUBBLES = 8              # wrong guesses allowed
MIN_LETTERS = 3
MAX_LETTERS = 12
MAX_HINT_CHARS = 40


class GameError(ValueError):
    """The move can't be made. The message goes back to Claude or the page."""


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


@dataclass
class WordGame:
    word: str                       # upper case, with diacritics: "KOČKA"
    hint: str = ""                  # shown on the screen: "zvíře"
    guessed: list[str] = field(default_factory=list)  # base letters, in order
    wrong: list[str] = field(default_factory=list)    # wrong base letters, in order
    status: str = "playing"         # playing | won | lost | given_up
    last: dict = field(default_factory=dict)          # the latest guess, for the page

    @property
    def bubbles_left(self) -> int:
        return max(BUBBLES - len(self.wrong), 0)

    @property
    def finished(self) -> bool:
        return self.status != "playing"

    def board(self) -> list[str | None]:
        """One entry per letter: the letter once uncovered, else None.

        A finished game doesn't fill in the rest (``for_page`` adds the word),
        so the page can show which letters the child found.
        """
        return [ch if base_letter(ch) in self.guessed else None for ch in self.word]

    def board_text(self) -> str:
        return " ".join(ch or "_" for ch in self.board())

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
                self.status = "lost"
        elif all(self.board()):
            self.status = "won"

    def give_up(self) -> None:
        if not self.finished:
            self.status = "given_up"
            self.last = {}

    def for_page(self) -> dict:
        """What the page draws. The word is only in it once the game is over."""
        data = {"hint": self.hint, "board": self.board(), "guessed": list(self.guessed),
                "wrong": list(self.wrong), "bubbles": self.bubbles_left, "max": BUBBLES,
                "status": self.status, "last": dict(self.last)}
        if self.finished:
            data["word"] = self.word
        return data


def new_game(word, hint="") -> WordGame:
    hint = " ".join(str(hint or "").split())[:MAX_HINT_CHARS]
    return WordGame(word=_clean_word(word), hint=hint)


def result_note(game: WordGame) -> str:
    """What Claude is told when the game window closes (the next user turn)."""
    misses = len(game.wrong)
    wrong = f"{misses} wrong guess" + ("" if misses == 1 else "es")
    if game.status == "won":
        what = f"the child guessed the word {game.word} with {wrong}"
    elif game.status == "lost":
        what = (f"all the bubbles popped, so the child didn't guess it; the word was "
                f"{game.word}, and they had found {game.board_text()}")
    else:
        what = (f"the child closed the game before finishing; the word was {game.word}, "
                f"and they had found {game.board_text()} with {wrong}")
    return f"(Note from the word game window, not the child's words: {what}.)"


@dataclass
class Slot:
    """Holds one conversation's game (or none)."""
    game: WordGame | None = None
