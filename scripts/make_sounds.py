"""Make recordings for the sound tool with ElevenLabs sound effects.

Bublina plays every sound in app/sounds.json even without recordings: the
browser synthesizes them. Recordings sound real. This script asks ElevenLabs
to generate each missing one from its description (``prompt``) and saves it as
static/sounds/<id>.mp3, which the page then plays instead.

    python scripts/make_sounds.py --dry-run     # list what would be made
    python scripts/make_sounds.py               # make the missing recordings
    python scripts/make_sounds.py cow dog       # only these (again, if they exist)

It uses ELEVENLABS_API_KEY from .env and spends ElevenLabs credits for every
sound it makes. Listen to the results: delete a recording you don't like and
run the script again for another take, or drop in your own recording (CC0 or
your own) under the same name (.mp3, .ogg or .wav).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import sounds  # noqa: E402
from app.config import Settings  # noqa: E402

API_URL = "https://api.elevenlabs.io/v1/sound-generation"
TIMEOUT = httpx.Timeout(120.0, connect=10.0)


def make(sound: sounds.Sound, api_key: str, client: httpx.Client) -> bytes:
    """The sound as MP3, generated from its description."""
    res = client.post(API_URL, params={"output_format": "mp3_44100_128"},
                      headers={"xi-api-key": api_key},
                      json={"text": sound.prompt, "duration_seconds": sound.seconds,
                            "prompt_influence": 0.6})
    res.raise_for_status()
    if not res.content:
        raise RuntimeError("empty answer")
    return res.content


def main(argv: list[str] | None = None, client: httpx.Client | None = None,
         folder: Path = sounds.RECORDINGS_DIR, api_key: str | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("ids", nargs="*", help="sounds to (re)make; default: all missing ones")
    parser.add_argument("--dry-run", action="store_true", help="only list what would be made")
    args = parser.parse_args(argv)

    catalogue = sounds.catalogue()
    unknown = [i for i in args.ids if i not in catalogue]
    if unknown:
        parser.error("unknown sound(s): " + ", ".join(unknown))
    todo = ([catalogue[i] for i in args.ids] if args.ids
            else [s for s in catalogue.values() if sounds.recording(s.id, folder) is None])
    if not todo:
        print("Every sound already has a recording.")
        return 0
    seconds = sum(s.seconds for s in todo)
    print(f"{len(todo)} sound(s), {seconds:.0f} seconds in all: " + ", ".join(s.id for s in todo))
    if args.dry_run:
        return 0
    api_key = api_key if api_key is not None else Settings.from_env().elevenlabs_api_key
    if not api_key:
        print("ELEVENLABS_API_KEY is not set (in .env).", file=sys.stderr)
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    failed = 0
    with client or httpx.Client(timeout=TIMEOUT) as http:
        for sound in todo:
            try:
                data = make(sound, api_key, http)
            except (httpx.HTTPError, RuntimeError) as exc:
                failed += 1
                print(f"  {sound.id}: failed ({exc})", file=sys.stderr)
                continue
            for old in folder.glob(f"{sound.id}.*"):
                old.unlink()  # only one recording per sound
            (folder / f"{sound.id}.mp3").write_bytes(data)
            print(f"  {sound.id}: {len(data) // 1024} kB")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
