"""Bubble echo: the bubbles sing, the child sings back ("Simon says" with a piano).

A row of bubbles, each with its own piano note, low to high from left to right
like piano keys. Bublina plays a short sequence and the bubbles light up as they
sing; the child repeats it by tapping them. Each round adds one note. A wrong
tap costs one of the child's bubbles (lives) and the round starts again.

Five levels differ in the number of bubbles, how far apart their notes are, how
fast they sing, how long the sequence gets, the lives and the replays. Two
options go on top of a level:

* ``song``: the sequence is the opening of a songbook song (app/songs.json),
  in its own rhythm, and the bubbles take that song's notes. Only songs whose
  opening needs no more notes than the level has bubbles fit. When the child
  gets to the end, the whole song plays.
* ``ears_only`` (from level normal up): the bubbles don't light up while they
  sing; the child has to listen.

The whole sequence stays on the server: the page gets only the part to play now.
"""
from __future__ import annotations

import random
from dataclasses import dataclass

from .. import music
from ..config import Settings
from .base import LOST, PLAYING, WON, Game, GameError, next_level


@dataclass(frozen=True)
class Level:
    notes: tuple[int, ...]      # MIDI notes of the bubbles in random mode, low to high
    note_ms: int                # one beat (a quarter note in a song)
    goal: int                   # notes to reach
    start: int                  # notes in the first round
    lives: int
    replays: int | None         # replay presses allowed (None = no limit)
    auto_replay: bool           # after a mistake the sequence plays again by itself
    no_repeats: bool            # random mode: never the same note twice in a row

    @property
    def bubbles(self) -> int:
        return len(self.notes)


C4, D4, E4, F4, G4, A4, B4, C5 = 60, 62, 64, 65, 67, 69, 71, 72
LEVELS = {
    "tiny": Level((C4, E4, G4), 750, 5, 1, 5, None, True, True),
    "easy": Level((C4, E4, G4, C5), 650, 8, 1, 4, None, True, True),
    "normal": Level((C4, D4, E4, G4, A4), 550, 10, 2, 3, 3, False, False),
    "hard": Level((C4, D4, E4, F4, G4, A4), 450, 12, 3, 3, 2, False, False),
    "expert": Level((C4, D4, E4, F4, G4, A4, B4, C5), 350, 16, 3, 3, 1, False, False),
}
LEVEL_IDS = tuple(LEVELS)
EARS_FROM = "normal"        # ears_only is offered from this level up
MAX_BEATS = 2.0             # a long note in a song plays at most this long


def ears_allowed(level: str) -> bool:
    return LEVEL_IDS.index(level) >= LEVEL_IDS.index(EARS_FROM)


def _opening(song_id: str, count: int) -> list[list]:
    """The first ``count`` notes of a song, without rests: [[midi, beats], ...]."""
    notes, _, _ = music.tune(song_id)
    return [n for n in notes if n[0] is not None][:count]


def fits(song_id: str, level: str) -> bool:
    """A song fits a level when its opening (the level's goal) is long enough and
    needs no more different notes than the level has bubbles."""
    lv = LEVELS[level]
    opening = _opening(song_id, lv.goal)
    return len(opening) == lv.goal and len({m for m, _ in opening}) <= lv.bubbles


def songs_for(level: str) -> list[str]:
    return [song_id for song_id in music.songbook() if fits(song_id, level)]


def random_sequence(lv: Level, rng: random.Random) -> list[int]:
    """Bubble indexes: never three alike in a row (never two on the easy levels)."""
    seq: list[int] = []
    while len(seq) < lv.goal:
        i = rng.randrange(lv.bubbles)
        if seq and seq[-1] == i and (lv.no_repeats or (len(seq) > 1 and seq[-2] == i)):
            continue
        seq.append(i)
    return seq


class EchoGame(Game):
    kind = "echo_game"
    title = "bubble echo game"

    def __init__(self, level="easy", song: str | None = None, ears_only=False,
                 secret_song=False, rng: random.Random | None = None):
        self.level = level if level in LEVELS else "easy"
        lv = self.lv = LEVELS[self.level]
        self.ears_only = bool(ears_only) and ears_allowed(self.level)
        self.song = song if song and fits(song, self.level) else None
        self.secret_song = secret_song   # picked at random in the menu: told at the end
        rng = rng or random.Random()
        if self.song:
            opening = _opening(self.song, lv.goal)
            self.notes = sorted({m for m, _ in opening})
            self.sequence = [self.notes.index(m) for m, _ in opening]
            self.beats = [min(b, MAX_BEATS) for _, b in opening]
        else:
            self.notes = list(lv.notes)
            self.sequence = random_sequence(lv, rng)
            self.beats = [1.0] * lv.goal
        self.length = lv.start        # notes in this round
        self.pos = 0                  # taps right so far in this round
        self.lives = lv.lives
        self.mistakes = 0
        self.replays = 0              # replay presses used
        self.best = 0                 # the longest round repeated
        self.last: dict = {"play": True}
        self.status = PLAYING

    # ------------------------------------------------ Claude's side

    @classmethod
    def enabled(cls, settings: Settings) -> bool:
        return settings.echo_game_enabled and settings.music_enabled

    @classmethod
    def tool(cls, settings: Settings) -> dict:
        ladder = "; ".join(
            f"{k}: {lv.bubbles} bubbles, up to {lv.goal} notes" for k, lv in LEVELS.items())
        fit = "; ".join(f"{k}: {', '.join(songs_for(k)) or '-'}" for k in LEVEL_IDS)
        return {
            "description": (
                "Opens a listening game on the child's screen (like 'Simon says'): coloured "
                "bubbles each sing a piano note; you play a short sequence, the bubbles light "
                "up, and the child repeats it by tapping them. Each round adds a note; a wrong "
                "tap pops one of the child's bubbles (lives). The child plays alone. Use it "
                "when the child wants a music, memory or listening game, wants to play a song "
                f"themselves, or to play 'echo' / 'Simon says'. Levels: {ladder}. Use tiny "
                "for children under 5, easy up to about 6, normal after that. With a song "
                "the sequence is the start of that song and the whole song plays at the end; "
                "pick one the child just heard or asked for if it fits the level. Songs that "
                f"fit each level: {fit}. The note at the end suggests the next level."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "level": {"type": "string", "enum": list(LEVEL_IDS)},
                    "song": {"type": "string", "enum": list(music.songbook()),
                             "description": "A songbook song that fits the level; leave it "
                                            "out for random notes."},
                    "ears_only": {"type": "boolean",
                                  "description": "The bubbles don't light up while they "
                                                 "sing: listening only. Only from level "
                                                 f"{EARS_FROM} up, for a child who wants "
                                                 "it harder."},
                },
                "required": ["level"],
            },
        }

    @classmethod
    def start(cls, tool_input: dict, settings: Settings) -> "EchoGame":
        level, song = tool_input.get("level"), tool_input.get("song")
        if level not in LEVELS:
            raise GameError("unknown level; use one of " + ", ".join(LEVEL_IDS))
        if song:
            if song not in music.songbook():
                raise GameError("unknown song; use a songbook id or leave it out")
            if not fits(song, level):
                fitting = songs_for(level)
                raise GameError(f"song {song} doesn't fit level {level}; songs that fit: "
                                + (", ".join(fitting) or "none") + "; or leave the song out")
        return cls(level, song, tool_input.get("ears_only") is True)

    @classmethod
    def from_menu(cls, options: dict, language: str, settings: Settings) -> "EchoGame":
        level = options.get("level") if options.get("level") in LEVELS else "easy"
        song = None
        if options.get("song") is True:
            fitting = songs_for(level)
            song = random.choice(fitting) if fitting else None
        return cls(level, song, options.get("ears_only") is True, secret_song=True)

    def shown_input(self) -> dict:
        out: dict = {"level": self.level}
        if self.song:
            out["song"] = self.song
        if self.ears_only:
            out["ears_only"] = True
        return out

    def started(self) -> str:
        what = f"the start of the song {self.song_title('en')}" if self.song else "random notes"
        ears = ", listening only (no lights)" if self.ears_only else ""
        return (f"The bubble echo window opens on the child's screen after you speak: level "
                f"{self.level}, {len(self.notes)} bubbles, {what}, up to {self.lv.goal} notes"
                f"{ears}. The child plays alone; you'll get a note with the result when it "
                "closes.")

    def song_title(self, lang: str) -> str:
        song = music.songbook()[self.song]
        return song.title_cs if lang == "cs" else song.title_en

    def suggestion(self) -> str | None:
        if self.status == PLAYING:
            return None
        return next_level(LEVEL_IDS, self.level,
                          up=self.status == WON and self.mistakes <= 1,
                          down=self.status == LOST and self.best < self.lv.goal / 2)

    def result(self) -> str:
        what = f"level {self.level}"
        what += f", song {self.song_title('en')}" if self.song else ", random notes"
        if self.ears_only:
            what += ", ears only"
        used = (f"used {self.mistakes} of {self.lv.lives} lives and replayed "
                f"{self.replays} time" + ("" if self.replays == 1 else "s"))
        if self.status == WON:
            text = f"{what}: the child played all {self.lv.goal} notes, {used}"
        elif self.status == LOST:
            text = (f"{what}: the child repeated up to {self.best} of {self.lv.goal} notes "
                    "before all the bubbles popped")
        else:
            text = (f"{what}: the child stopped after repeating up to {self.best} of "
                    f"{self.lv.goal} notes, {used}")
        nxt = self.suggestion()
        if nxt:
            text += f". Suggest next level: {nxt}"
        return text

    # ------------------------------------------------ the page's side

    @property
    def replays_left(self) -> int | None:
        return None if self.lv.replays is None else max(0, self.lv.replays - self.replays)

    def move(self, data: dict) -> None:
        if self.finished:
            raise GameError("the game is over")
        if data.get("round") != self.length:        # meant for a round that is over
            self.last = {"stale": True}
            return
        if data.get("replay") is True:
            if self.replays_left == 0:
                raise GameError("no replays left")
            self.replays += 1
            self.pos = 0
            self.last = {"play": True, "replay": True}
            return
        tap, at = data.get("tap"), data.get("at")
        if isinstance(tap, bool) or not isinstance(tap, int) or not 0 <= tap < len(self.notes):
            raise GameError("tap a bubble")
        if at != self.pos:                          # a tap from before a mistake
            self.last = {"stale": True}
            return
        if tap != self.sequence[self.pos]:
            self.mistakes += 1
            self.lives -= 1
            self.pos = 0
            self.last = {"wrong": tap, "play": self.lv.auto_replay}
            if self.lives <= 0:
                self.status = LOST
            return
        self.pos += 1
        self.last = {"tap": tap}
        if self.pos < self.length:
            return
        self.best = self.length
        if self.length >= self.lv.goal:
            self.status = WON
            self.last = {"tap": tap, "round_done": True}
            return
        self.length += 1
        self.pos = 0
        self.last = {"tap": tap, "round_done": True, "play": True}

    def state(self) -> dict:
        out = {
            "level": self.level, "levels": list(LEVEL_IDS), "notes": list(self.notes),
            "play": self.sequence[:self.length], "beats": self.beats[:self.length],
            "note_ms": self.lv.note_ms, "round": self.length, "goal": self.lv.goal,
            "pos": self.pos, "best": self.best, "lives": self.lives, "max_lives": self.lv.lives,
            "replays_left": self.replays_left, "auto_replay": self.lv.auto_replay,
            "ears_only": self.ears_only, "song": bool(self.song), "last": dict(self.last),
            "next_level": self.suggestion(),
        }
        if self.song and (self.finished or not self.secret_song):
            song = music.songbook()[self.song]
            out["song_title"] = {"cs": song.title_cs, "en": song.title_en}
        if self.song and self.status == WON:        # the reward: the whole song
            notes, tempo, _ = music.tune(self.song)
            out["tune"] = {"tempo": tempo, "notes": notes}
        return out


__all__ = ["EchoGame", "LEVELS", "LEVEL_IDS", "fits", "random_sequence", "songs_for"]
