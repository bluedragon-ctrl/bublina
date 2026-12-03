"""Find CC0 recordings for the sound tool on Freesound and turn the chosen ones into sounds.

Bublina synthesizes every sound in app/sounds.json in the browser, and the
animals sound fake. This script fetches real recordings from freesound.org,
**CC0 only**, in three steps:

    python scripts/fetch_freesound.py              # 1. search all sounds, download 3 candidates each
    python scripts/fetch_freesound.py cow dog      #    ... or only these sounds (again)
    #  2. open candidates/index.html in a browser, listen, choose, "Save choices"
    python scripts/fetch_freesound.py --process choices.json   # 3. make static/sounds/<id>.mp3

Step 1 saves the candidates' MP3 previews in candidates/<id>/<n>.mp3 (the
folder is git-ignored), lists them in candidates/candidates.json and writes
the listening page candidates/index.html. Step 3 cuts each chosen recording
from its start time to about the sound's length, removes leading silence,
fades it in and out, evens out its loudness (ffmpeg loudnorm), saves it as a
mono 44.1 kHz MP3 in static/sounds/ and credits it in static/sounds/README.md.

It uses FREESOUND_API_KEY from .env (get a key at
https://freesound.org/apiv2/apply). Freesound allows about 60 requests a
minute and 2000 a day; one sound takes one search request.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import sounds  # noqa: E402

ROOT = sounds.ROOT
CANDIDATES_DIR = ROOT / "candidates"
CREDITS_FILE = sounds.RECORDINGS_DIR / "README.md"
SEARCH_URL = "https://freesound.org/apiv2/search/text/"
FIELDS = "id,name,tags,username,license,duration,previews,url,avg_rating,num_ratings,num_downloads"
CC0 = "creativecommons.org/publicdomain/zero/"
KEEP = 3                  # candidates per sound
MIN_INTERVAL = 1.1        # seconds between API requests (Freesound: ~60 a minute)
TIMEOUT = httpx.Timeout(60.0, connect=10.0)

# Search phrases where "<en> + <word>" would find the wrong thing.
QUERIES = {
    "cow": "cow moo", "pig": "pig oink", "sheep": "sheep baa", "goat": "goat bleat",
    "horse": "horse neigh", "donkey": "donkey bray", "rooster": "rooster crow",
    "hen": "hen clucking", "duck": "duck quack", "dog": "dog bark", "cat": "cat meow",
    "frog": "frog croak", "owl": "owl hoot", "cuckoo": "cuckoo bird call",
    "songbird": "songbird singing", "bee": "bee buzzing", "cricket": "cricket chirping",
    "lion": "lion roar", "elephant": "elephant trumpet", "wolf": "wolf howl",
    "monkey": "monkey chatter", "snake": "snake hiss",
    "rain": "rain on leaves", "thunder": "thunder rumble", "wind": "wind blowing",
    "sea": "sea waves beach", "fire": "campfire crackling", "car-horn": "car horn beep",
    "train": "steam train whistle", "fire-engine": "fire truck siren",
    "airplane": "jet airplane flyby", "helicopter": "helicopter flyby",
    "bicycle-bell": "bicycle bell", "ship-horn": "ship horn", "doorbell": "doorbell ding dong",
    "knock": "knocking on wooden door", "clock": "clock ticking", "alarm-clock": "alarm clock bell ringing",
    "phone": "old telephone ring", "church-bell": "church bell", "whistle": "referee whistle",
    "applause": "small crowd applause", "fanfare": "trumpet fanfare short", "drum-roll": "snare drum roll cymbal",
    "boing": "cartoon boing spring", "pop": "bubble pop", "magic": "magic wand sparkle chime",
    "slide-whistle": "slide whistle", "snore": "snoring", "sneeze": "sneeze", "laugh": "cartoon laugh",
}
ANIMALS = {"cow", "pig", "sheep", "goat", "horse", "donkey", "rooster", "hen", "duck", "dog", "cat",
           "frog", "owl", "cuckoo", "songbird", "bee", "cricket", "lion", "elephant", "wolf",
           "monkey", "snake"}
# Words in a result's name or tags that rule it out.
NOT_SOUND_EFFECT = {"loop", "loops", "loopable", "music", "musical", "melody", "song", "beat", "beats",
                    "bpm", "ambience", "ambient", "atmosphere", "soundscape", "background", "remix"}
NOT_FOR_CHILDREN = {"scream", "screaming", "screams", "horror", "scary", "creepy", "terror", "death",
                    "dying", "dead", "kill", "killed", "blood", "gore", "pain", "hurt", "injured",
                    "fight", "fighting", "attack", "gun", "gunshot", "explosion", "slaughter",
                    "fart", "burp", "vomit", "puke", "monster", "demon", "zombie", "evil"}
# For animals: people imitating them, or voices over them.
NOT_ANIMAL = {"imitation", "imitating", "imitate", "impression", "mimic", "mimicking", "voice", "vocal",
              "vocals", "human", "man", "woman", "boy", "girl", "kid", "child", "children",
              "person", "people", "talking", "speech", "mouth", "toy", "cartoon", "fake",
              "synth", "synthesized", "synthesizer"}
MAX_DURATION = 15         # seconds; longer results are mostly ambient beds


def api_key() -> str:
    load_dotenv(ROOT / ".env", override=False)
    return os.environ.get("FREESOUND_API_KEY", "").strip()


def query_for(sound: sounds.Sound) -> str:
    return QUERIES.get(sound.id, sound.en)


def _words(result: dict) -> set[str]:
    text = " ".join([str(result.get("name", ""))] + [str(t) for t in result.get("tags") or []])
    return set(re.findall(r"[a-z]+", text.lower().replace("_", " ").replace("-", " ")))


def suitable(sound: sounds.Sound, result: dict) -> bool:
    """Whether a search result may become a candidate: CC0, a sound effect, child-friendly."""
    if CC0 not in str(result.get("license", "")):
        return False
    if not (result.get("previews") or {}).get("preview-hq-mp3"):
        return False
    words = _words(result)
    banned = NOT_SOUND_EFFECT | NOT_FOR_CHILDREN | (NOT_ANIMAL if sound.id in ANIMALS else set())
    return not (words & banned)


class Api:
    """Freesound search with token auth, spaced out to stay under the rate limit."""

    def __init__(self, client: httpx.Client, key: str, interval: float = MIN_INTERVAL):
        self.client, self.key, self.interval = client, key, interval
        self.last = 0.0

    def search(self, query: str) -> list[dict]:
        params = {"query": query, "filter": f'license:"Creative Commons 0" duration:[0.5 TO {MAX_DURATION}]',
                  "sort": "rating_desc", "fields": FIELDS, "page_size": 8}
        for attempt in range(4):
            wait = self.last + self.interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            res = self.client.get(SEARCH_URL, params=params, headers={"Authorization": f"Token {self.key}"})
            if res.status_code == 429 and attempt < 3:
                delay = float(res.headers.get("Retry-After") or 60)
                print(f"  rate limited, waiting {delay:.0f} s", file=sys.stderr)
                time.sleep(delay)
                continue
            res.raise_for_status()
            return res.json().get("results") or []
        return []


def fetch(sound: sounds.Sound, api: Api, client: httpx.Client, folder: Path) -> dict:
    """Search for a sound, download its best candidates' previews and describe them."""
    query = query_for(sound)
    results = [r for r in api.search(query) if suitable(sound, r)][:KEEP]
    target = folder / sound.id
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    found = []
    for n, r in enumerate(results, start=1):
        res = client.get(r["previews"]["preview-hq-mp3"], follow_redirects=True)
        res.raise_for_status()
        (target / f"{n}.mp3").write_bytes(res.content)
        found.append({"n": n, "file": f"{sound.id}/{n}.mp3", "freesound_id": r["id"],
                      "name": r.get("name", ""), "url": r.get("url", ""), "author": r.get("username", ""),
                      "license": r.get("license", ""), "duration": round(float(r.get("duration") or 0), 2),
                      "avg_rating": r.get("avg_rating"), "num_ratings": r.get("num_ratings"),
                      "num_downloads": r.get("num_downloads")})
    return {"query": query, "candidates": found}


def load_candidates(folder: Path) -> dict:
    file = folder / "candidates.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


def save_candidates(data: dict, folder: Path) -> None:
    order = list(sounds.catalogue())
    data = {k: data[k] for k in sorted(data, key=lambda k: order.index(k) if k in order else len(order))}
    (folder / "candidates.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "index.html").write_text(listening_page(data), encoding="utf-8")


# --- listening page ---------------------------------------------------------

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Bublina – choose sound recordings</title>
<style>
 body { font: 15px/1.4 system-ui, sans-serif; margin: 1.5em; color: #222; }
 table { border-collapse: collapse; width: 100%; }
 td, th { border-bottom: 1px solid #ddd; padding: .5em; vertical-align: top; text-align: left; }
 .emoji { font-size: 2em; }
 .cand { display: inline-block; margin: 0 1.2em .4em 0; min-width: 15em; }
 .cand small { color: #666; display: block; }
 label { cursor: pointer; }
 input[type=number] { width: 5em; }
 .bar { position: sticky; top: 0; background: #fff; padding: .6em 0; border-bottom: 2px solid #888; z-index: 1; }
 button { font-size: 1em; padding: .3em .8em; }
 .none { color: #999; }
</style></head><body>
<div class="bar">
 <b>Listen, choose one recording per sound (or keep the synthesized one), then</b>
 <button id="save">Save choices</button> → <code>choices.json</code>.
 <span id="count"></span><br>
 <small>Trim start: where the cut begins, in seconds; the cut lasts about the sound's length.
 "▶ cut" plays the chosen candidate from there for that long. Choices are kept in this browser
 until you save them. Only CC0 recordings are listed.</small>
</div>
<table><thead><tr><th></th><th>Sound</th><th>Candidates</th><th>Trim start</th></tr></thead>
<tbody>
__ROWS__
</tbody></table>
<script>
const KEY = "bublina-sound-choices";
const saved = JSON.parse(localStorage.getItem(KEY) || "{}");
const rows = [...document.querySelectorAll("tr[data-id]")];
function collect() {
  const out = {};
  for (const row of rows) {
    const id = row.dataset.id;
    const pick = row.querySelector("input[type=radio]:checked");
    const n = pick ? Number(pick.value) : 0;
    const start = Number(row.querySelector("input[type=number]").value) || 0;
    out[id] = n ? {candidate: n, start: start} : null;
  }
  return out;
}
function remember() {
  const c = collect();
  localStorage.setItem(KEY, JSON.stringify(c));
  const chosen = Object.values(c).filter(Boolean).length;
  document.getElementById("count").textContent = `${chosen} of ${rows.length} chosen`;
}
for (const row of rows) {
  const c = saved[row.dataset.id];
  if (c) {
    const r = row.querySelector(`input[type=radio][value="${c.candidate}"]`);
    if (r) r.checked = true;
    row.querySelector("input[type=number]").value = c.start || 0;
  }
  row.addEventListener("change", remember);
  row.querySelector(".cut").addEventListener("click", () => {
    const pick = row.querySelector("input[type=radio]:checked");
    if (!pick || pick.value === "0") return;
    document.querySelectorAll("audio").forEach(a => a.pause());
    const audio = row.querySelector(`audio[data-n="${pick.value}"]`);
    const start = Number(row.querySelector("input[type=number]").value) || 0;
    const length = Number(row.dataset.seconds) + 0.5;
    audio.currentTime = start;
    audio.play();
    clearTimeout(audio._stop);
    audio._stop = setTimeout(() => audio.pause(), length * 1000);
  });
}
document.addEventListener("play", e => {
  document.querySelectorAll("audio").forEach(a => { if (a !== e.target) a.pause(); });
}, true);
document.getElementById("save").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(collect(), null, 2) + "\\n"], {type: "application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "choices.json";
  a.click();
});
remember();
</script>
</body></html>
"""


def listening_page(data: dict) -> str:
    catalogue = sounds.catalogue()
    rows = []
    for sid, entry in data.items():
        sound = catalogue.get(sid)
        if sound is None:
            continue
        e = html.escape
        cands = []
        for c in entry.get("candidates", []):
            rating = f"★{c['avg_rating']:.1f} ({c['num_ratings']})" if c.get("num_ratings") else "not rated"
            cands.append(
                f'<div class="cand"><label><input type="radio" name="{e(sid)}" value="{c["n"]}"> '
                f'<b>{c["n"]}</b> {e(c["name"])}</label>'
                f'<small>{c["duration"]:.1f} s · {e(c["author"])} · {rating} · '
                f'<a href="{e(c["url"])}" target="_blank" rel="noopener">freesound</a></small>'
                f'<audio controls preload="none" data-n="{c["n"]}" src="{e(c["file"])}"></audio></div>')
        if not cands:
            cands.append('<span class="none">no CC0 recording found</span>')
        rows.append(
            f'<tr data-id="{e(sid)}" data-seconds="{sound.seconds}">'
            f'<td class="emoji">{e(sound.emoji)}</td>'
            f'<td><b>{e(sound.cs)}</b><br>{e(sound.en)}<br><small><code>{e(sid)}</code> · {sound.seconds:g} s'
            f'<br>search: “{e(entry.get("query", ""))}”</small></td>'
            f'<td><label><input type="radio" name="{e(sid)}" value="0" checked> keep synthesized</label><br>'
            + "".join(cands) + "</td>"
            f'<td><input type="number" min="0" step="0.1" value="0"> s<br>'
            f'<button type="button" class="cut">▶ cut</button></td></tr>')
    return PAGE.replace("__ROWS__", "\n".join(rows))


# --- processing the chosen recordings ---------------------------------------

def _ffmpeg(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", *args],
                          capture_output=True, text=True, check=True)


def process_one(source: Path, target: Path, start: float, seconds: float) -> None:
    """Cut, clean up and even out one recording into a mono 44.1 kHz MP3."""
    length = seconds + 0.5    # the brief: about `seconds`, at most `seconds` + 1
    shape = (f"silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.03,"
             f"atrim=0:{length:.2f},asetpts=PTS-STARTPTS,"
             f"afade=t=in:d=0.03,areverse,afade=t=in:d=0.4,areverse")
    # Two-pass loudnorm: measure first, then correct linearly, so short clips aren't pumped.
    measure = _ffmpeg("-ss", f"{start:.2f}", "-i", str(source), "-ac", "1",
                      "-af", shape + ",loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-")
    found = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", measure.stderr)
    norm = "loudnorm=I=-16:TP=-1.5:LRA=11"
    if found:
        m = json.loads(found.group(0))
        if all(m.get(k) not in (None, "-inf", "inf") for k in ("input_i", "input_tp", "input_lra", "input_thresh")):
            norm += (f":measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
                     f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.mp3"
        _ffmpeg("-ss", f"{start:.2f}", "-i", str(source), "-ac", "1", "-af", f"{shape},{norm}",
                "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "96k", "-map_metadata", "-1", str(out))
        target.parent.mkdir(parents=True, exist_ok=True)
        for old in target.parent.glob(f"{target.stem}.*"):
            if old.suffix in sounds.FORMATS:
                old.unlink()  # only one recording per sound
        shutil.copyfile(out, target)


def update_credits(credits: dict[str, dict], file: Path = CREDITS_FILE) -> None:
    """Put one row per recording in the table of static/sounds/README.md."""
    text = file.read_text(encoding="utf-8") if file.is_file() else "# Sound effect recordings\n\n"
    head, _, _ = text.partition("| Sound |")
    rows: dict[str, str] = {}
    for line in text.splitlines():
        m = re.match(r"\|\s*`?([a-z][a-z0-9-]*)`?\s*\|", line)
        if m and m.group(1) != "Sound":
            rows[m.group(1)] = line
    for sid, c in credits.items():
        rows[sid] = (f"| `{sid}` | [freesound.org/s/{c['freesound_id']}]({c['url']}) | "
                     f"{c['author'].replace('|', '/')} | CC0 |")
    order = list(sounds.catalogue())
    ordered = sorted(rows, key=lambda k: order.index(k) if k in order else len(order))
    table = ["| Sound | Source | Author | Licence |", "|---|---|---|---|"] + [rows[k] for k in ordered]
    file.write_text(head.rstrip() + "\n\n" + "\n".join(table) + "\n", encoding="utf-8")


def process(choices_file: Path, folder: Path = CANDIDATES_DIR, out_dir: Path = sounds.RECORDINGS_DIR,
            credits_file: Path = CREDITS_FILE) -> int:
    if not shutil.which("ffmpeg"):
        print("ffmpeg is not installed (https://ffmpeg.org/download.html).", file=sys.stderr)
        return 2
    choices = json.loads(choices_file.read_text(encoding="utf-8"))
    data = load_candidates(folder)
    catalogue = sounds.catalogue()
    credits, failed = {}, 0
    for sid, choice in choices.items():
        if not choice:
            continue
        sound = catalogue.get(sid)
        cand = next((c for c in data.get(sid, {}).get("candidates", []) if c["n"] == choice.get("candidate")), None)
        if sound is None or cand is None:
            failed += 1
            print(f"  {sid}: unknown sound or candidate", file=sys.stderr)
            continue
        if CC0 not in cand["license"]:
            failed += 1
            print(f"  {sid}: not CC0, skipped", file=sys.stderr)
            continue
        target = out_dir / f"{sid}.mp3"
        try:
            process_one(folder / cand["file"], target, float(choice.get("start") or 0), sound.seconds)
        except (subprocess.CalledProcessError, OSError) as exc:
            failed += 1
            detail = getattr(exc, "stderr", "") or str(exc)
            print(f"  {sid}: ffmpeg failed: {detail.strip().splitlines()[-1:]}", file=sys.stderr)
            continue
        credits[sid] = cand
        print(f"  {sid}: {target.stat().st_size // 1024} kB  ← {cand['url']} by {cand['author']}")
    if credits:
        update_credits(credits, credits_file)
    total = sum(f.stat().st_size for f in out_dir.glob("*") if f.suffix in sounds.FORMATS)
    print(f"{len(credits)} recording(s) made; static/sounds/ holds {total / 1e6:.1f} MB of recordings.")
    return 1 if failed else 0


# --- command line -------------------------------------------------------------

def main(argv: list[str] | None = None, client: httpx.Client | None = None,
         folder: Path = CANDIDATES_DIR, key: str | None = None, interval: float = MIN_INTERVAL) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("ids", nargs="*", help="sounds to search for; default: all")
    parser.add_argument("--process", metavar="CHOICES", type=Path,
                        help="make static/sounds/<id>.mp3 from the choices saved on the listening page")
    args = parser.parse_args(argv)
    if args.process:
        return process(args.process, folder)

    catalogue = sounds.catalogue()
    unknown = [i for i in args.ids if i not in catalogue]
    if unknown:
        parser.error("unknown sound(s): " + ", ".join(unknown))
    # Animals first, so they're done if the daily limit runs out.
    todo = [catalogue[i] for i in args.ids] or sorted(catalogue.values(), key=lambda s: s.id not in ANIMALS)
    key = key if key is not None else api_key()
    if not key:
        print("FREESOUND_API_KEY is not set (in .env). Get one at https://freesound.org/apiv2/apply",
              file=sys.stderr)
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    data = load_candidates(folder)
    failed = 0
    with client or httpx.Client(timeout=TIMEOUT) as http:
        api = Api(http, key, interval)
        for sound in todo:
            try:
                data[sound.id] = fetch(sound, api, http, folder)
            except (httpx.HTTPError, ValueError) as exc:
                failed += 1
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
                print(f"  {sound.id}: failed ({status})", file=sys.stderr)
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403):
                    print("  the API key was refused; check FREESOUND_API_KEY", file=sys.stderr)
                    break
                continue
            n = len(data[sound.id]["candidates"])
            print(f"  {sound.id}: {n} candidate(s) for “{data[sound.id]['query']}”")
            save_candidates(data, folder)  # after each sound, so an interrupted run keeps its work
    save_candidates(data, folder)
    print(f"Now open {folder / 'index.html'} in a browser, choose, save choices.json, then run:\n"
          f"  python scripts/fetch_freesound.py --process choices.json")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
