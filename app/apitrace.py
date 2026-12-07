"""Record the API calls made during one turn, to show parents how a chatbot works.

``pipeline`` reports every request it sends (Claude, ElevenLabs) with ``record``
and every step that needs no call (a tool run on this server, an answer from the
cache) with ``note``. Nothing is recorded unless the caller wrapped the work in
``capture()``, so a Raspberry Pi script pays nothing for this.

API keys are never recorded: ``HIDDEN_KEY`` takes their place.
"""
from __future__ import annotations

import json
import threading
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Iterator

HIDDEN_KEY = "•••••• (secret key: stays on the server, hidden here)"
MAX_STRING = 20_000  # longer strings are cut (the system prompt is far shorter)

_current: ContextVar[list | None] = ContextVar("bublina_api_trace", default=None)


@contextmanager
def capture() -> Iterator[list[dict]]:
    """Collect calls made inside the block. Nested use shares the outer list."""
    outer = _current.get()
    if outer is not None:
        yield outer
        return
    calls: list[dict] = []
    token = _current.set(calls)
    try:
        yield calls
    finally:
        _current.reset(token)


def active() -> bool:
    return _current.get() is not None


def record(*, service: str, method: str, url: str, headers: dict, body,
           status: int | None, response, ms: int, response_headers: dict | None = None,
           error: str | None = None) -> None:
    calls = _current.get()
    if calls is None:
        return
    calls.append({
        "kind": "call", "service": service, "method": method, "url": url,
        "headers": headers, "body": jsonable(body), "status": status,
        "response_headers": response_headers or {}, "response": jsonable(response),
        "ms": ms, "error": error,
    })


def note(what: str, **details) -> None:
    """A step without an outside API call, e.g. a tool or a cache hit."""
    calls = _current.get()
    if calls is not None:
        calls.append({"kind": "note", "what": what, **jsonable(details)})


def jsonable(value):
    """A plain JSON copy of ``value`` (SDK objects included), taken now."""
    return json.loads(json.dumps(value, default=_default, ensure_ascii=False))


def _default(obj):
    if hasattr(obj, "model_dump"):  # SDK (pydantic) objects
        try:
            return obj.model_dump(mode="json", exclude_none=True)
        except TypeError:
            return obj.model_dump()
    if isinstance(obj, (bytes, bytearray)):
        return f"<{len(obj):,} bytes of binary data>"
    if hasattr(obj, "__dict__"):  # stand-ins used by tests
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    return repr(obj)


def shorten(value):
    if isinstance(value, str) and len(value) > MAX_STRING:
        return value[:MAX_STRING] + f"… [{len(value) - MAX_STRING:,} more characters]"
    if isinstance(value, list):
        return [shorten(v) for v in value]
    if isinstance(value, dict):
        return {k: shorten(v) for k, v in value.items()}
    return value


class TraceStore:
    """The newest turns' API calls, in memory, and optionally every turn's
    calls on disk too (``disk``: a TurnLog writing logs/api/YYYY-MM-DD.jsonl)."""

    def __init__(self, max_turns: int, disk=None):
        self.max_turns = max(max_turns, 0)
        self.disk = disk
        self._items: deque[dict] = deque(maxlen=self.max_turns or 1)
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.max_turns > 0

    def add(self, *, when: datetime, session: str, mode: str, child: str | None,
            reply: str | None, filtered: str | None, calls: list[dict]) -> None:
        if not self.enabled and self.disk is None:
            return
        item = {"time": when.isoformat(timespec="seconds"),
                "session": session[:8], "mode": mode, "child": child, "reply": reply,
                "filtered": filtered, "calls": shorten(calls)}
        if self.max_turns:
            with self._lock:
                self._items.append(item)
        if self.disk is not None:
            self.disk.append(item)

    def items(self) -> list[dict]:
        """Newest first (memory only)."""
        with self._lock:
            return list(reversed(self._items))
