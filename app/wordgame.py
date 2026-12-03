"""The word game ("Bubliny"): guess the secret word letter by letter.

It works like hangman (šibenice), but nobody hangs: every wrong letter pops
one of the bubbles, and the game is lost when the last bubble pops.

Claude picks the word; this module keeps it, so the board is always right
and Claude can't lose track of which letters were guessed. The game lives in
the conversation's session (``Slot``), because Claude only sees the text of
earlier turns, not its earlier tool calls. Each turn, ``prompt_line`` tells
Claude how the game stands.

Letters are compared without diacritics, so guessing "C" also uncovers "Č":
children (and speech-to-text) can't be expected to tell them apart.
"""
from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

BUBBLES = 8              # wrong guesses allowed
MIN_LETTERS = 3
MAX_LETTERS = 12
MAX_HINT_CHARS = 40


class GameError(ValueError):
    """The move can't be made. The message goes back to Claude."""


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
    last: dict = field(default_factory=dict)          # the latest move, for the page

    @property
    def bubbles_left(self) -> int:
        return max(BUBBLES - len(self.wrong), 0)

    @property
    def finished(self) -> bool:
        return self.status != "playing"

    def _hidden(self) -> set[str]:
        return {base_letter(ch) for ch in self.word} - set(self.guessed)

    def board(self) -> list[str | None]:
        """One entry per letter: the letter once uncovered, else None.

        Unlike ``word`` in ``for_page``, a finished game doesn't fill in the
        rest, so the page can show which letters the child found.
        """
        return [ch if base_letter(ch) in self.guessed else None for ch in self.word]

    def board_text(self) -> str:
        return " ".join(ch or "_" for ch in self.board())

    def guess_letter(self, letter) -> str:
        if self.finished:
            raise GameError("the game is over; start a new one")
        letter = _clean_letter(letter)
        if letter in self.guessed:
            self.last = {"letter": letter, "repeat": True}
            return (f"{letter} was already guessed, nothing changes. "
                    f"{self._summary()}")
        self.guessed.append(letter)
        count = sum(base_letter(ch) == letter for ch in self.word)
        self.last = {"letter": letter, "hit": count > 0}
        if count:
            if not self._hidden():  # every letter found
                self.status = "won"
                return f"{letter} is in the word. The child guessed the whole word: {self.word}!"
            times = "once" if count == 1 else f"{count} times"
            return f"Yes, {letter} is in the word {times}. {self._summary()}"
        self.wrong.append(letter)
        if not self.bubbles_left:
            self.status = "lost"
            return (f"No, {letter} is not in the word, and the last bubble popped. "
                    f"The game is over; the word was {self.word}.")
        return f"No, {letter} is not in the word; a bubble popped. {self._summary()}"

    def guess_word(self, word) -> str:
        if self.finished:
            raise GameError("the game is over; start a new one")
        try:
            word = _clean_word(word)
        except GameError:
            raise GameError("a word guess must be one word with letters only") from None
        same = base_letter(word) == base_letter(self.word)
        self.last = {"word": word, "hit": same}
        if same:
            self.status = "won"
            return f"Right! The child guessed the whole word: {self.word}!"
        self.wrong.append(word)
        if not self.bubbles_left:
            self.status = "lost"
            return (f"No, it isn't {word}, and the last bubble popped. "
                    f"The game is over; the word was {self.word}.")
        return f"No, it isn't {word}; a bubble popped. {self._summary()}"

    def give_up(self) -> str:
        if self.finished:
            raise GameError("the game is already over")
        self.status = "given_up"
        self.last = {}
        return f"The game is over. The word was {self.word}."

    def _summary(self) -> str:
        wrong = ", ".join(self.wrong) or "none"
        return (f"Board: {self.board_text()}. Wrong guesses: {wrong}. "
                f"Bubbles left: {self.bubbles_left} of {BUBBLES}.")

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


@dataclass
class Slot:
    """Holds one conversation's game (or none)."""
    game: WordGame | None = None

    def prompt_line(self) -> str | None:
        """How the game stands, for the end of the system prompt (None: no game)."""
        g = self.game
        if g is None or g.finished:
            return None
        wrong = ", ".join(g.wrong) or "none"
        hint = f" (hint on the screen: {g.hint})" if g.hint else ""
        return (f"A word game is going on. The secret word is {g.word}{hint}: never say "
                f"it, spell it or give away its letters unless the child gives up. "
                f"Board: {g.board_text()}. Wrong guesses: {wrong}. Bubbles left: "
                f"{g.bubbles_left} of {BUBBLES}. When the child says a letter or a word, "
                "check it with the word_game tool.")
