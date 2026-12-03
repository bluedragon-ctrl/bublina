"""Tunes for the music tool: a small note language and a songbook.

Claude writes a tune as text, one note per word: ``C4/4 E4 G4/2 R/4 A4/8.``.
A note is a letter A-G (H is read as B, the Czech way), an optional # or b and
an octave; ``R`` is a rest. ``/1 /2 /4 /8 /16`` is the length (whole, half,
quarter, eighth, sixteenth), a trailing dot makes it half as long again, and a
note without a length keeps the previous one. Bar lines ``|`` are ignored.

The browser plays the parsed notes on a sampled piano that covers C4-B5, so a
tune is moved by whole octaves into that range when it fits. Known songs come
from ``songs.json`` (public-domain melodies written in the same language), so
they are always right, not remembered by the model.
"""
from __future__ import annotations

import functools
import json
import re
from dataclasses import dataclass
from pathlib import Path

SONGS_FILE = Path(__file__).resolve().parent / "songs.json"

LOWEST_NOTE = 60          # C4: the piano samples cover C4-B5
HIGHEST_NOTE = 83         # B5
MIN_TEMPO, MAX_TEMPO, DEFAULT_TEMPO = 50, 200, 100
MAX_TUNE_NOTES = 64       # a tune Claude writes; songbook songs may be longer
MAX_SONG_NOTES = 120
MAX_TUNE_SECONDS = 40
MAX_NOTES_CHARS = 1200

_NOTE = re.compile(r"(?:(R)|([A-H])([#b]?)(\d))(?:/(1|2|4|8|16))?(\.?)")
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11, "H": 11}
_LENGTHS = {"1": 4.0, "2": 2.0, "4": 1.0, "8": 0.5, "16": 0.25}  # in quarter notes


class MusicError(ValueError):
    """The tune can't be played. The message goes back to Claude."""


@dataclass(frozen=True)
class Song:
    id: str
    title_cs: str
    title_en: str
    tempo: int
    notes: str


def parse_notes(text: str, max_notes: int = MAX_TUNE_NOTES) -> list[list]:
    """``text`` as ``[[midi or None, beats], ...]`` (beats in quarter notes).

    Raises MusicError with a short reason Claude can act on.
    """
    text = str(text or "").replace("|", " ").replace(",", " ")
    if len(text) > MAX_NOTES_CHARS:
        raise MusicError(f"tune too long: keep it under {MAX_NOTES_CHARS} characters")
    words = text.split()
    if not words:
        raise MusicError("no notes")
    if len(words) > max_notes:
        raise MusicError(f"too many notes: at most {max_notes}")
    notes: list[list] = []
    beats = 1.0
    for word in words:
        m = _NOTE.fullmatch(word[0].upper() + word[1:])
        if not m:
            raise MusicError(f"can't read note {word[:12]!r}: write e.g. C4/4, F#4/8, Bb4/2. or R/4")
        rest, letter, accidental, octave, length, dot = m.groups()
        if length:
            beats = _LENGTHS[length] * (1.5 if dot else 1.0)
        elif dot:
            beats *= 1.5
        if rest:
            notes.append([None, beats])
            continue
        midi = (int(octave) + 1) * 12 + _STEPS[letter] + {"#": 1, "b": -1}.get(accidental, 0)
        notes.append([midi, beats])
    if all(n[0] is None for n in notes):
        raise MusicError("the tune has only rests")
    return _into_range(notes)


def _into_range(notes: list[list]) -> list[list]:
    """Move the tune by whole octaves so every note fits the piano samples."""
    pitches = [n[0] for n in notes if n[0] is not None]
    low, high = min(pitches), max(pitches)
    if high - low > HIGHEST_NOTE - LOWEST_NOTE:
        raise MusicError("the tune spans too many notes: keep it between C4 and B5")
    shift = 0
    while low + shift < LOWEST_NOTE:
        shift += 12
    while high + shift > HIGHEST_NOTE:
        shift -= 12
    if low + shift < LOWEST_NOTE:
        raise MusicError("the tune doesn't fit between C4 and B5")
    return [[None if m is None else m + shift, b] for m, b in notes]


def tempo_of(value, default: int = DEFAULT_TEMPO) -> int:
    try:
        tempo = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(MIN_TEMPO, min(MAX_TEMPO, tempo))


def seconds(notes: list[list], tempo: int) -> float:
    return sum(b for _, b in notes) * 60.0 / tempo


@functools.lru_cache(maxsize=1)
def songbook() -> dict[str, Song]:
    """The songs in songs.json, by id. Every song is checked when it is loaded."""
    data = json.loads(SONGS_FILE.read_text(encoding="utf-8"))
    songs = {}
    for item in data:
        song = Song(id=item["id"], title_cs=item["title_cs"], title_en=item["title_en"],
                    tempo=tempo_of(item.get("tempo")), notes=item["notes"])
        parse_notes(song.notes, MAX_SONG_NOTES)  # a broken song fails loudly here
        songs[song.id] = song
    return songs


def tune(song_id: str = "", notes: str = "", tempo=None) -> tuple[list[list], int, Song | None]:
    """The notes to play: a songbook song, or a tune Claude wrote."""
    song_id = str(song_id or "").strip()
    if song_id:
        song = songbook().get(song_id)
        if song is None:
            raise MusicError(f"unknown song {song_id[:40]!r}; known songs: "
                             + ", ".join(songbook()))
        return parse_notes(song.notes, MAX_SONG_NOTES), song.tempo, song
    if not str(notes or "").strip():
        raise MusicError("give a song or notes")
    parsed = parse_notes(notes)
    bpm = tempo_of(tempo)
    if seconds(parsed, bpm) > MAX_TUNE_SECONDS:
        raise MusicError(f"tune too long: at most {MAX_TUNE_SECONDS} seconds")
    return parsed, bpm, None
