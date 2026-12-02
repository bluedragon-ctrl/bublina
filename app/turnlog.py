"""Append-only JSON-lines log, one file per day: logs/YYYY-MM-DD.jsonl."""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime, timedelta, timezone as dt_timezone
from pathlib import Path
from zoneinfo import ZoneInfo

_DAY_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.jsonl$")


class TurnLog:
    def __init__(self, directory: Path, timezone: str = "UTC", retention_days: int = 0):
        self.directory = Path(directory)
        try:
            self.tz = ZoneInfo(timezone)
        except Exception:  # unknown zone or no tz database -> UTC rather than crash
            print(f"Time zone {timezone!r} not found, using UTC. On Windows: pip install tzdata")
            self.tz = dt_timezone.utc
        self.retention_days = retention_days
        self._lock = threading.Lock()
        self._last_purge: str | None = None

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def today(self) -> str:
        return self.now().date().isoformat()

    def _path(self, day: str) -> Path:
        date.fromisoformat(day)  # validates, raises ValueError
        return self.directory / f"{day}.jsonl"

    def append(self, entry: dict) -> dict:
        entry = {"timestamp": self.now().isoformat(timespec="seconds"), **entry}
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            with self._path(self.today()).open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        self.purge_old()
        return entry

    def read(self, day: str) -> list[dict]:
        path = self._path(day)
        if not path.exists():
            return []
        entries = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return entries

    def days(self) -> list[str]:
        if not self.directory.exists():
            return []
        found = [m.group(1) for p in self.directory.iterdir() if (m := _DAY_FILE.match(p.name))]
        return sorted(found, reverse=True)

    def count_counted(self, day: str) -> int:
        return sum(1 for e in self.read(day) if e.get("counted"))

    def purge_old(self) -> int:
        """Delete files older than retention_days (once per day). Returns files removed."""
        if self.retention_days <= 0:
            return 0
        today = self.today()
        if self._last_purge == today:
            return 0
        self._last_purge = today
        cutoff = (self.now().date() - timedelta(days=self.retention_days)).isoformat()
        removed = 0
        for day in self.days():
            if day < cutoff:
                self._path(day).unlink(missing_ok=True)
                removed += 1
        return removed
