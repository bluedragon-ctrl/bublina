"""Input/output filtering and the daily turn limit.

This runs in addition to the safety rules in the system prompt.
No web-framework imports.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path


def normalize(text: str) -> str:
    """Lowercase, strip diacritics and collapse punctuation to single spaces.

    "Zabít!!  Nůž" -> "zabit nuz"
    """
    decomposed = unicodedata.normalize("NFKD", text.lower())
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[\W_]+", " ", no_marks).strip()


def _entry_to_pattern(entry: str) -> str | None:
    words = normalize(entry.replace("*", " qqstarqq ")).split()
    parts: list[str] = []
    for word in words:
        if word == "qqstarqq":
            if parts:
                parts[-1] += r"\w*"
            continue
        parts.append(re.escape(word))
    if not parts:
        return None
    return r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)"


@dataclass
class Blocklist:
    entries: list[str]

    def __post_init__(self) -> None:
        patterns = [p for p in (_entry_to_pattern(e) for e in self.entries) if p]
        self._regex = re.compile("|".join(patterns)) if patterns else None

    @classmethod
    def from_file(cls, path: str | Path) -> "Blocklist":
        path = Path(path)
        if not path.exists():
            return cls([])
        entries = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                entries.append(line)
        return cls(entries)

    def find(self, text: str) -> str | None:
        """Return the first matching (normalized) fragment, or None."""
        if not self._regex or not text:
            return None
        match = self._regex.search(normalize(text))
        return match.group(0) if match else None

    def matches(self, text: str) -> bool:
        return self.find(text) is not None


class TurnLimiter:
    """Counts turns per day. Thread-safe; the day key comes from the caller.

    The server seeds it from today's log at startup, so a restart does not
    reset the count.
    """

    def __init__(self, max_per_day: int, day: str = "", used: int = 0) -> None:
        self.max_per_day = max_per_day
        self._day = day
        self._used = used
        self._lock = threading.Lock()

    def _roll(self, day: str) -> None:
        if day != self._day:
            self._day, self._used = day, 0

    def used(self, day: str) -> int:
        with self._lock:
            self._roll(day)
            return self._used

    def reached(self, day: str) -> bool:
        if self.max_per_day <= 0:  # 0 or negative = no limit
            return False
        return self.used(day) >= self.max_per_day

    def add(self, day: str) -> int:
        with self._lock:
            self._roll(day)
            self._used += 1
            return self._used
