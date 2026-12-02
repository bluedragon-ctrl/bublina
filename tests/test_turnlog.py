import json
from datetime import datetime, timedelta, timezone

from app.turnlog import TurnLog


def test_append_writes_jsonl_per_day(tmp_path):
    tl = TurnLog(tmp_path, "Europe/Prague")
    tl.append({"child": "Ahoj", "reply": "Čau", "counted": True})
    tl.append({"child": "x", "counted": False})
    path = tmp_path / f"{tl.today()}.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["reply"] == "Čau"  # utf-8, not \u escapes
    assert "Čau" in lines[0]
    assert tl.count_counted(tl.today()) == 1
    assert tl.days() == [tl.today()]


def test_retention_deletes_old_files(tmp_path):
    tl = TurnLog(tmp_path, "UTC", retention_days=7)
    old = (datetime.now().date() - timedelta(days=30)).isoformat()
    (tmp_path / f"{old}.jsonl").write_text("{}\n")
    (tmp_path / "notes.txt").write_text("keep me")
    assert tl.purge_old() == 1
    assert not (tmp_path / f"{old}.jsonl").exists()
    assert (tmp_path / "notes.txt").exists()


def test_retention_zero_keeps_everything(tmp_path):
    (tmp_path / "2000-01-01.jsonl").write_text("{}\n")
    assert TurnLog(tmp_path, "UTC", 0).purge_old() == 0


def test_unknown_timezone_falls_back_to_utc(tmp_path):
    assert TurnLog(tmp_path, "Mars/Olympus").tz == timezone.utc


def test_corrupt_lines_are_skipped(tmp_path):
    tl = TurnLog(tmp_path, "UTC")
    (tmp_path / f"{tl.today()}.jsonl").write_text('{"a":1}\nnot json\n')
    assert tl.read(tl.today()) == [{"a": 1}]
