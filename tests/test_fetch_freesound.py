"""scripts/fetch_freesound.py: search, candidates, listening page, processing, credits."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
CC0 = "http://creativecommons.org/publicdomain/zero/1.0/"


def _script():
    spec = importlib.util.spec_from_file_location("fetch_freesound", ROOT / "scripts" / "fetch_freesound.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _result(i, name, license=CC0, tags=()):
    return {"id": i, "name": name, "tags": list(tags), "username": f"user{i}", "license": license,
            "duration": 2.0, "url": f"https://freesound.org/s/{i}/", "avg_rating": 4.5, "num_ratings": 3,
            "num_downloads": 10, "previews": {"preview-hq-mp3": f"https://cdn.freesound.org/p/{i}.mp3"}}


def test_search_keeps_three_suitable_cc0_candidates(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "freesound.org":
            return httpx.Response(200, json={"results": [
                _result(1, "Cow moo loop"),                                     # music loop
                _result(2, "cow mooing", license="http://creativecommons.org/licenses/by/4.0/"),
                _result(3, "Cow moo", tags=["farm"]),
                _result(4, "man imitating cow"),                                # a person
                _result(5, "Cow moos twice"),
                _result(6, "cow", tags=["ambience"]),                           # ambient bed
                _result(7, "Dairy cow"),
                _result(8, "Another cow"),
            ]})
        return httpx.Response(200, content=b"ID3" + request.url.path.encode())

    client = httpx.Client(transport=httpx.MockTransport(handler))
    code = _script().main(["cow"], client=client, folder=tmp_path, key="secret", interval=0)
    assert code == 0
    search = seen[0]
    assert search.headers["Authorization"] == "Token secret"
    assert search.url.params["query"] == "cow moo"
    assert search.url.params["filter"] == 'license:"Creative Commons 0" duration:[0.5 TO 15]'
    assert search.url.params["sort"] == "rating_desc"
    assert search.url.params["page_size"] == "8"
    assert all("Authorization" not in r.headers for r in seen[1:])  # previews go without the key
    data = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    assert [c["freesound_id"] for c in data["cow"]["candidates"]] == [3, 5, 7]
    assert data["cow"]["candidates"][0]["author"] == "user3"
    assert (tmp_path / "cow" / "1.mp3").read_bytes() == b"ID3/p/3.mp3"
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert 'src="cow/2.mp3"' in page and "keep synthesized" in page and "Save choices" in page


def test_rerun_for_one_sound_keeps_the_others(tmp_path):
    def handler(request):
        if request.url.host == "freesound.org":
            return httpx.Response(200, json={"results": [_result(9, request.url.params["query"])]})
        return httpx.Response(200, content=b"ID3")

    def client():
        return httpx.Client(transport=httpx.MockTransport(handler))

    script = _script()
    assert script.main(["cow", "dog"], client=client(), folder=tmp_path, key="k", interval=0) == 0
    assert script.main(["dog"], client=client(), folder=tmp_path, key="k", interval=0) == 0
    data = json.loads((tmp_path / "candidates.json").read_text(encoding="utf-8"))
    assert list(data) == ["cow", "dog"]


def test_refused_key_stops_without_printing_it(tmp_path, capsys):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    assert _script().main(["cow", "dog"], client=client, folder=tmp_path, key="topsecret", interval=0) == 1
    err = capsys.readouterr().err
    assert "topsecret" not in err and "cow: failed (401)" in err and "dog" not in err


def test_no_key(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("FREESOUND_API_KEY", raising=False)
    assert _script().main(["cow"], folder=tmp_path, key="") == 2
    assert "FREESOUND_API_KEY" in capsys.readouterr().err


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_process_makes_even_mono_recordings_and_credits(tmp_path):
    cands = tmp_path / "candidates"
    (cands / "cow").mkdir(parents=True)
    # 1 s of silence, then 8 s of a quiet stereo tone
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "aevalsrc='if(gt(t,1),0.05*sin(2*PI*220*t),0)|if(gt(t,1),0.05*sin(2*PI*330*t),0)':s=48000:d=9",
                    str(cands / "cow" / "1.mp3")], check=True)
    cand = {"n": 1, "file": "cow/1.mp3", "freesound_id": 123, "name": "Cow", "url": "https://freesound.org/s/123/",
            "author": "farmer", "license": CC0, "duration": 9.0}
    (cands / "candidates.json").write_text(json.dumps({"cow": {"query": "cow moo", "candidates": [cand]}}))
    choices = tmp_path / "choices.json"
    choices.write_text(json.dumps({"cow": {"candidate": 1, "start": 0.5}, "dog": None}))
    out = tmp_path / "sounds"
    out.mkdir()
    (out / "cow.wav").write_bytes(b"old")
    credits = tmp_path / "README.md"
    credits.write_text("# Sound effect recordings\n\nIntro.\n\n| Sound | Source | Licence |\n|---|---|---|\n")

    assert _script().process(choices, cands, out, credits) == 0
    assert not (out / "cow.wav").exists()
    probe = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out / "cow.mp3")],
        capture_output=True, text=True, check=True).stdout)
    stream = probe["streams"][0]
    assert stream["channels"] == 1 and stream["sample_rate"] == "44100"
    assert 2.5 <= float(probe["format"]["duration"]) <= 3.6   # cow is 2.5 s; at most +1 s
    # leading silence removed and loudness evened out: loud right from the start
    level = subprocess.run(["ffmpeg", "-hide_banner", "-t", "0.2", "-i", str(out / "cow.mp3"),
                            "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
    mean = float(level.split("mean_volume:")[1].split("dB")[0])
    assert mean > -30
    text = credits.read_text(encoding="utf-8")
    assert "Intro." in text
    assert "| `cow` | [freesound.org/s/123](https://freesound.org/s/123/) | farmer | CC0 |" in text
