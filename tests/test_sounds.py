import re
from pathlib import Path

import httpx
import pytest

from app import sounds

ROOT = Path(__file__).resolve().parent.parent


def test_catalogue_is_complete():
    catalogue = sounds.catalogue()
    assert len(catalogue) >= 40 and "cow" in catalogue
    for sound in catalogue.values():
        assert re.fullmatch(r"[a-z]+(-[a-z]+)*", sound.id)
        assert sound.emoji and sound.cs and sound.en and sound.prompt
        assert 0.5 <= sound.seconds <= 6


def test_every_sound_can_be_synthesized_in_the_browser():
    js = (ROOT / "static" / "js" / "sounds.js").read_text(encoding="utf-8")
    recipes = set(re.findall(r'^  "?([a-z-]+)"?: \[', js, re.M))
    assert recipes == set(sounds.catalogue())


def test_recordings_are_used_when_present(tmp_path):
    assert sounds.recording("cow", tmp_path) is None
    (tmp_path / "cow.ogg").write_bytes(b"x")
    assert sounds.recording("cow", tmp_path) == "/static/sounds/cow.ogg"
    (tmp_path / "cow.mp3").write_bytes(b"x")
    assert sounds.recording("cow", tmp_path) == "/static/sounds/cow.mp3"


def test_pick_keeps_the_order():
    assert [s.id for s in sounds.pick(["rain", "cow"])] == ["rain", "cow"]
    assert [s.id for s in sounds.pick("cow")] == ["cow"]
    with pytest.raises(sounds.SoundError, match="too many"):
        sounds.pick(["cow"] * (sounds.MAX_SOUNDS + 1))


# ------------------------------------------------------------------ recording script

def _script():
    import importlib.util
    spec = importlib.util.spec_from_file_location("make_sounds", ROOT / "scripts" / "make_sounds.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_makes_missing_recordings(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if b"cow" in request.content:
            return httpx.Response(200, content=b"ID3cow")
        return httpx.Response(500)

    (tmp_path / "dog.wav").write_bytes(b"old")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    code = _script().main(["cow", "dog", "pig"], client=client, folder=tmp_path, api_key="k")
    assert code == 1  # dog and pig failed
    assert (tmp_path / "cow.mp3").read_bytes() == b"ID3cow"
    assert (tmp_path / "dog.wav").read_bytes() == b"old"  # kept when the new take failed
    first = seen[0]
    assert first.headers["xi-api-key"] == "k"
    assert first.url.params["output_format"] == "mp3_44100_128"
    assert b'"duration_seconds":2.5' in first.content.replace(b" ", b"")


def test_script_dry_run_needs_no_key(tmp_path, capsys):
    (tmp_path / "cow.mp3").write_bytes(b"x")
    assert _script().main(["--dry-run"], folder=tmp_path, api_key="") == 0
    out = capsys.readouterr().out
    assert "pig" in out and "cow," not in out
