"""Draw the same subjects with the drawing tool and show them side by side.

Use it to see what a change to the drawing prompt or limits does. Each subject
is asked for like a child would ("Nakresli mi slona."), through the real
pipeline (prompt, persona, tools, reply budget), so the pictures are what the
page would show. The script prints, per picture, the number of shapes, the SVG
characters, the output tokens and the time, and writes an HTML sheet.

    python scripts/draw_samples.py                      # the 12 default subjects
    python scripts/draw_samples.py slon drak            # only these
    python scripts/draw_samples.py --compare main       # before (main) | after (this checkout)
    python scripts/draw_samples.py --compare main --repeat 2
    python scripts/draw_samples.py --persona bublina --persona painter   # side by side

``--compare REF`` checks REF out into a temporary git worktree and draws the
same subjects with its code and prompts too, so both columns differ only by the
change. ``--persona ID`` draws as that persona (its prompt and drawing limits);
given more than once, each persona gets its own column. The sheet goes to logs/drawing-samples/<time>/index.html (and
sheet.png when Python Playwright is installed: pip install playwright).

It uses ANTHROPIC_API_KEY (and CLAUDE_MODEL) from .env. Every picture is a
normal Claude call, a few tenths of a cent each.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
SUBJECTS = ["jabloň", "motýla", "auto", "psa", "draka", "slona", "rybu", "žirafu", "dům",
            "pirátskou loď", "raketu", "sluníčko"]


# ---------------------------------------------------------------- worker
# Runs in a child process whose app/ is either this checkout or the worktree.

def _draw_one(subject: str, persona_id: str | None = None) -> dict:
    from app import personas, pipeline

    started = time.perf_counter()
    row = {"subject": subject}
    try:
        choice = None
        if persona_id:
            s = pipeline.default_settings()
            persona = personas.load(s.prompts_dir, s.assistant_name)[persona_id]
            choice = personas.Choice(persona, persona.level(None))
        reply = pipeline.think_full([], f"Nakresli mi {subject}.", choice=choice)
    except Exception as exc:  # noqa: BLE001 - a failed sample is shown, not fatal
        return {**row, "error": f"{type(exc).__name__}: {exc}",
                "seconds": round(time.perf_counter() - started, 1)}
    pictures = [c.picture for c in reply.tools if c.name == "draw_picture" and c.picture]
    failed = [c.result for c in reply.tools if c.name == "draw_picture" and not c.ok]
    svg = pictures[-1] if pictures else None
    row.update(seconds=round(time.perf_counter() - started, 1),
               output_tokens=reply.usage.get("output_tokens", 0), text=reply.text, svg=svg)
    if svg:
        row.update(shapes=svg.count("/>"), chars=len(svg))
    else:
        row["error"] = failed[-1] if failed else "no picture drawn"
    return row


def worker(subjects: list[str], repeat: int, jobs: int, out: Path,
           persona: str | None = None) -> None:
    sys.path.insert(0, os.getcwd())  # the app/ to test is the working directory
    work = [s for s in subjects for _ in range(repeat)]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        rows = list(pool.map(lambda subject: _draw_one(subject, persona), work))
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- driver

def _run(app_dir: Path, label: str, args, out_dir: Path,
         persona: str | None = None) -> list[dict]:
    out = out_dir / f"{label.replace(' ', '_')}.json"
    print(f"drawing {len(args.subjects) * args.repeat} pictures with {label} ...", flush=True)
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", str(out),
                    "--repeat", str(args.repeat), "--jobs", str(args.jobs),
                    *(["--persona", persona] if persona else []), *args.subjects],
                   cwd=app_dir, check=True)
    rows = json.loads(out.read_text(encoding="utf-8"))
    for row in rows:
        if row.get("svg"):
            print(f"  {row['subject']:<15} {row['shapes']:>3} shapes {row['chars']:>5} ch "
                  f"{row['output_tokens']:>5} tok {row['seconds']:>5} s")
        else:
            print(f"  {row['subject']:<15} FAILED: {row.get('error')}")
    return rows


def _summary(rows: list[dict]) -> dict:
    ok = [r for r in rows if r.get("svg")]

    def mean(key):
        return round(statistics.mean(r[key] for r in ok), 1) if ok else 0

    return {"pictures": f"{len(ok)}/{len(rows)}", "shapes": mean("shapes"),
            "chars": mean("chars"), "output tokens": mean("output_tokens"),
            "seconds": mean("seconds")}


def _cell(row: dict | None, label: str, after: bool) -> str:
    if row is None:
        return "<div class=cell></div>"
    if row.get("svg"):
        image = f'<img src="data:image/svg+xml;charset=utf-8,{quote(row["svg"])}">'
        stats = (f'{row["shapes"]} sh · {row["chars"]} ch · {row["output_tokens"]} tok · '
                 f'{row["seconds"]} s')
    else:
        image = f'<div class=err>{html.escape(str(row.get("error")))}</div>'
        stats = f'{row.get("seconds", "?")} s'
    return (f'<div class="cell{" after" if after else ""}">{image}<p><b>'
            f'{html.escape(row["subject"])}</b> {label}<br>{stats}</p>'
            f'<p class=said>{html.escape(row.get("text", ""))}</p></div>')


def write_sheet(columns: list[tuple[str, list[dict]]], out_dir: Path) -> Path:
    width = len(columns)
    cells = []
    for i in range(max(len(rows) for _, rows in columns)):
        for n, (label, rows) in enumerate(columns):
            cells.append(_cell(rows[i] if i < len(rows) else None, label,
                               after=width > 1 and n == width - 1))
    table = "".join(
        f"<tr><th>{html.escape(label)}</th>"
        + "".join(f"<td>{v}</td>" for v in _summary(rows).values()) + "</tr>"
        for label, rows in columns)
    heads = "".join(f"<th>{k}</th>" for k in _summary([]))
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Drawing samples</title>
<style>
body {{ font-family: system-ui, sans-serif; background: #eeeefa; margin: 16px; }}
table {{ border-collapse: collapse; margin-bottom: 14px; background: #fff; }}
th, td {{ padding: 4px 12px; border: 1px solid #ccd; text-align: right; }}
.grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; }}
.cell {{ background: #fff; border-radius: 10px; padding: 8px; border: 3px solid transparent; }}
.cell.after {{ border-color: #6c6; }}
.cell img {{ width: 100%; aspect-ratio: 1; display: block; }}
.cell p {{ margin: 4px 0 0; font-size: 12px; text-align: center; }}
.cell .said {{ color: #666; font-size: 11px; }}
.err {{ aspect-ratio: 1; display: grid; place-items: center; color: #b00; font-size: 12px; }}
</style></head><body>
<table><tr><th></th>{heads}</tr>{table}</table>
<div class=grid>{"".join(cells)}</div></body></html>"""
    sheet = out_dir / "index.html"
    sheet.write_text(page, encoding="utf-8")
    return sheet


def screenshot(sheet: Path) -> Path | None:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    png = sheet.with_name("sheet.png")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1400, "height": 800})
        page.goto(sheet.as_uri())
        page.screenshot(path=str(png), full_page=True)
        browser.close()
    return png


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("subjects", nargs="*", default=SUBJECTS,
                        help="what to draw, as in 'Nakresli mi ...' (default: 12 subjects)")
    parser.add_argument("--compare", metavar="REF",
                        help="also draw with this git ref (branch, tag, commit) as 'before'")
    parser.add_argument("--repeat", type=int, default=1, help="pictures per subject")
    parser.add_argument("--jobs", type=int, default=4, help="pictures drawn at once")
    parser.add_argument("--persona", action="append", metavar="ID",
                        help="draw as this persona (e.g. painter); repeat it for more columns")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.worker:
        worker(args.subjects, args.repeat, args.jobs, args.worker,
               args.persona[0] if args.persona else None)
        return

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")  # the worktree has no .env: pass the settings on
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set (in .env or the environment)")

    out_dir = ROOT / "logs" / "drawing-samples" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out_dir.mkdir(parents=True)
    columns = []
    for persona in args.persona or [None]:
        name = f" {persona}" if persona else ""
        if args.compare:
            with tempfile.TemporaryDirectory() as tmp:
                tree = Path(tmp) / "before"
                subprocess.run(["git", "worktree", "add", "--detach", str(tree), args.compare],
                               cwd=ROOT, check=True, capture_output=True)
                try:
                    label = f"before ({args.compare}){name}"
                    columns.append((label, _run(tree, label, args, out_dir, persona)))
                finally:
                    subprocess.run(["git", "worktree", "remove", "--force", str(tree)],
                                   cwd=ROOT, check=False, capture_output=True)
        label = ("after" if args.compare else "now") + name
        columns.append((label, _run(ROOT, label, args, out_dir, persona)))
    print()
    for label, rows in columns:
        print(f"{label:<20}", "  ".join(f"{k}: {v}" for k, v in _summary(rows).items()))
    sheet = write_sheet(columns, out_dir)
    png = screenshot(sheet)
    print(f"\nsheet: {sheet}" + (f"\n       {png}" if png else ""))


if __name__ == "__main__":
    main()
