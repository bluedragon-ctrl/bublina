"""Sound effects for the sound tool: a fixed catalogue Claude picks from.

Each sound in ``sounds.json`` has an id, an emoji, a Czech and an English
name, a length and a description (``prompt``) used to make a recording with
scripts/make_sounds.py. A recording in ``static/sounds/<id>.mp3`` (or .ogg or
.wav) is played when it exists; otherwise the browser makes the sound itself
with a small built-in synthesizer (static/js/sounds.js), so every sound in the
catalogue always plays, recorded or not.
"""
from __future__ import annotations

import functools
import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE_FILE = Path(__file__).resolve().parent / "sounds.json"
RECORDINGS_DIR = ROOT / "static" / "sounds"
RECORDINGS_URL = "/static/sounds"
FORMATS = (".mp3", ".ogg", ".wav")
MAX_SOUNDS = 4            # sounds in one tool call, played one after another


class SoundError(ValueError):
    """The sounds can't be played. The message goes back to Claude."""


@dataclass(frozen=True)
class Sound:
    id: str
    emoji: str
    cs: str
    en: str
    seconds: float
    prompt: str


@functools.lru_cache(maxsize=1)
def catalogue() -> dict[str, Sound]:
    data = json.loads(CATALOGUE_FILE.read_text(encoding="utf-8"))
    return {item["id"]: Sound(id=item["id"], emoji=item["emoji"], cs=item["cs"], en=item["en"],
                              seconds=float(item["seconds"]), prompt=item["prompt"])
            for item in data}


def recording(sound_id: str, folder: Path = RECORDINGS_DIR) -> str | None:
    """The URL of the sound's recording, or None if the browser should make it."""
    for ext in FORMATS:
        if (folder / f"{sound_id}{ext}").is_file():
            return f"{RECORDINGS_URL}/{sound_id}{ext}"
    return None


def pick(ids) -> list[Sound]:
    """The sounds Claude asked for, in order. Raises SoundError."""
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list) or not ids:
        raise SoundError("give one to four sounds")
    if len(ids) > MAX_SOUNDS:
        raise SoundError(f"too many sounds: at most {MAX_SOUNDS}")
    known = catalogue()
    unknown = [str(i)[:40] for i in ids if str(i) not in known]
    if unknown:
        raise SoundError(f"unknown sound {unknown[0]!r}; known sounds: " + ", ".join(known))
    return [known[str(i)] for i in ids]
