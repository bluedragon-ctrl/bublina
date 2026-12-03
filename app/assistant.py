"""One conversation turn: limits, safety, Claude, speech, history and logging.

Shared by every input/reply mode and free of web-framework imports.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import time
from dataclasses import dataclass, field

from . import pipeline
from .config import Settings, load_lines
from .safety import Blocklist, TurnLimiter
from .turnlog import TurnLog

log = logging.getLogger("bublina")

SESSION_TTL_SECONDS = 2 * 60 * 60
MAX_TEXT_CHARS = 500

# Face shown with each fixed line (Claude picks the emotion for its own replies).
LINE_EMOTIONS = {
    "not_heard": "curious",
    "error": "surprised",
    "redirect": "silly",
    "fallback": "silly",
    "goodbye": "caring",
}


@dataclass
class TurnResult:
    reply: str
    transcript: str | None = None
    audio: bytes | None = None
    filtered: str | None = None  # None | input | output | refusal | limit | error | empty
    language: str = "cs"
    emotion: str = pipeline.DEFAULT_EMOTION
    timings_ms: dict[str, int] = field(default_factory=dict)
    tools: list[dict] = field(default_factory=list)  # tools Claude used (shown on the page)


@dataclass
class _Session:
    history: list[dict] = field(default_factory=list)
    last_seen: float = field(default_factory=time.monotonic)


class SessionStore:
    """Conversation history per browser session, in memory only."""

    def __init__(self, max_turns: int, ttl: float = SESSION_TTL_SECONDS):
        self.max_turns = max_turns
        self.ttl = ttl
        self._sessions: dict[str, _Session] = {}
        self._lock = threading.Lock()

    @staticmethod
    def new_id() -> str:
        return secrets.token_urlsafe(24)

    def _prune(self) -> None:
        cutoff = time.monotonic() - self.ttl
        for sid in [k for k, v in self._sessions.items() if v.last_seen < cutoff]:
            del self._sessions[sid]

    def history(self, sid: str) -> list[dict]:
        with self._lock:
            self._prune()
            session = self._sessions.setdefault(sid, _Session())
            session.last_seen = time.monotonic()
            return list(session.history)

    def add_exchange(self, sid: str, user_text: str, reply: str) -> None:
        with self._lock:
            session = self._sessions.setdefault(sid, _Session())
            session.history += [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": reply},
            ]
            keep = max(self.max_turns, 0) * 2
            session.history = session.history[-keep:] if keep else []
            session.last_seen = time.monotonic()

    def clear(self, sid: str) -> None:
        with self._lock:
            self._sessions.pop(sid, None)


class Assistant:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lines = load_lines(settings)
        self.blocklist = Blocklist.from_file(settings.prompts_dir / "blocklist.txt")
        self.turn_log = TurnLog(settings.logs_dir, settings.timezone, settings.log_retention_days)
        today = self.turn_log.today()
        self.limiter = TurnLimiter(
            settings.max_turns_per_day, today, self.turn_log.count_counted(today)
        )
        self.sessions = SessionStore(settings.max_history_turns)
        self.turn_log.purge_old()

    # ------------------------------------------------------------ helpers

    def line(self, key: str, language: str | None = None) -> str:
        lang = language if language in self.lines else self.settings.language
        table = self.lines.get(lang) or self.lines.get("en") or {}
        return table.get(key, "")

    def line_audio(self, key: str, language: str | None = None) -> bytes | None:
        """Spoken version of a fixed line, cached on disk so it still works
        when ElevenLabs is down (after it was generated once)."""
        text = self.line(key, language)
        if not text:
            return None
        digest = hashlib.sha1(
            f"{self.settings.elevenlabs_voice_id}|{self.settings.tts_model}|{text}".encode()
        ).hexdigest()[:16]
        path = self.settings.cache_dir / f"line-{key}-{digest}.mp3"
        if path.exists():
            return path.read_bytes()
        if not self.settings.tts_available:
            return None
        try:
            audio = pipeline.speak(text, language=language, settings=self.settings)
        except pipeline.PipelineError as exc:
            log.error("TTS for fixed line %r failed: %s", key, exc)
            return None
        try:
            self.settings.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(audio)
        except OSError as exc:
            log.warning("could not cache line audio: %s", exc)
        return audio

    def warm_line_cache(self) -> None:
        """Pre-generate the fixed lines (best effort, call in the background)."""
        for lang in self.lines:
            for key in self.lines[lang]:
                self.line_audio(key, lang)

    def _language_of(self, text: str, detected: str | None) -> str:
        return detected or pipeline.guess_language(text, self.settings.language)

    def _log(self, sid: str, input_mode: str, child_text: str | None, result: TurnResult,
             counted: bool, speak: bool, error: str | None = None) -> None:
        entry = {
            "session": sid[:8],
            "input_mode": input_mode,
            "reply_mode": "spoken" if speak else "text",
            "language": result.language,
            "child": child_text,
            "reply": result.reply,
            "emotion": result.emotion,
            "filtered": result.filtered or False,
            "counted": counted,
            "timings_ms": result.timings_ms,
        }
        if result.tools:
            entry["tools"] = result.tools
        if error:
            entry["error"] = error
        try:
            self.turn_log.append(entry)
        except OSError as exc:
            log.error("could not write log: %s", exc)

    def _print_timings(self, timings: dict[str, int]) -> None:
        if timings:
            parts = "  ".join(f"{k}={v}ms" for k, v in timings.items())
            log.info("latency  %s", parts)
            print(f"[latency] {parts}", flush=True)

    # ------------------------------------------------------------ turns

    def limit_reached(self) -> bool:
        return self.limiter.reached(self.turn_log.today())

    def handle_voice(self, sid: str, audio: bytes, *, filename: str, content_type: str,
                     speak: bool) -> TurnResult:
        timings: dict[str, int] = {}
        lang = self.settings.language

        if self.limit_reached():  # don't spend STT credits once the day is over
            return self._finish_fixed(sid, "voice", None, "goodbye", "limit", lang, speak, timings)

        t0 = time.perf_counter()
        try:
            heard = pipeline.transcribe_full(
                audio, filename=filename, content_type=content_type, settings=self.settings
            )
        except pipeline.PipelineError as exc:
            log.error("speech-to-text failed: %s", exc)
            timings["stt"] = _ms(t0)
            self._print_timings(timings)
            return self._finish_fixed(sid, "voice", None, "error", "error", lang, speak,
                                      timings, error=str(exc))
        timings["stt"] = _ms(t0)

        if not heard.text:
            self._print_timings(timings)
            result = TurnResult(reply=self.line("not_heard", lang), transcript="",
                                filtered="empty", language=lang,
                                emotion=LINE_EMOTIONS["not_heard"], timings_ms=timings)
            if speak:
                result.audio = self.line_audio("not_heard", lang)
            return result  # nothing said: not logged, not counted

        return self.handle_text(sid, heard.text, speak=speak, input_mode="voice",
                                detected_language=heard.language, timings=timings)

    def handle_text(self, sid: str, text: str, *, speak: bool, input_mode: str = "text",
                    detected_language: str | None = None,
                    timings: dict[str, int] | None = None) -> TurnResult:
        timings = timings if timings is not None else {}
        text = (text or "").strip()[:MAX_TEXT_CHARS]
        lang = self._language_of(text, detected_language)

        if not text:
            return TurnResult(reply=self.line("not_heard", lang), transcript="",
                              filtered="empty", language=lang,
                              emotion=LINE_EMOTIONS["not_heard"], timings_ms=timings)

        if self.limit_reached():
            return self._finish_fixed(sid, input_mode, text, "goodbye", "limit", lang, speak, timings)

        # Input filter: skip Claude entirely.
        if hit := self.blocklist.find(text):
            log.info("input blocked (matched %r)", hit)
            counted = self.settings.count_blocked_turns and self._countable(speak)
            return self._finish_fixed(sid, input_mode, text, "redirect", "input", lang, speak,
                                      timings, counted=counted)

        history = self.sessions.history(sid)
        filtered: str | None = None
        tool_calls: list[dict] = []
        t0 = time.perf_counter()
        try:
            answer = pipeline.think_full(history, text, settings=self.settings)
            reply, emotion, raw = answer.text, answer.emotion, answer.raw
            tool_calls = [call.as_dict() for call in answer.tools]
        except pipeline.ClaudeRefused as exc:
            log.warning("%s", exc)
            reply, filtered = self.line("fallback", lang), "refusal"
            raw, emotion = reply, LINE_EMOTIONS["fallback"]
        except pipeline.PipelineError as exc:
            log.error("Claude failed: %s", exc)
            timings["claude"] = _ms(t0)
            self._print_timings(timings)
            return self._finish_fixed(sid, input_mode, text, "error", "error", lang, speak,
                                      timings, error=str(exc))
        timings["claude"] = _ms(t0)
        if tool_calls:
            # Claude's time includes the tools; show both so slow ones stand out.
            timings["tools"] = sum(int(c.get("ms", 0)) for c in tool_calls)

        # Output filter (tool inputs and results are shown on the page too).
        shown = " ".join([reply, *(f"{c['input']} {c['result']}" for c in tool_calls)])
        if filtered is None and (hit := self.blocklist.find(shown)):
            log.warning("reply blocked (matched %r): %r", hit, reply)
            reply, filtered = self.line("fallback", lang), "output"
            raw, emotion = reply, LINE_EMOTIONS["fallback"]

        self.sessions.add_exchange(sid, text, raw)
        result = TurnResult(reply=reply, transcript=text, filtered=filtered,
                            language=lang, emotion=emotion, timings_ms=timings,
                            tools=tool_calls)

        error = None
        if speak:
            t0 = time.perf_counter()
            try:
                if filtered:
                    result.audio = self.line_audio("fallback", lang)
                else:
                    result.audio = pipeline.speak(reply, language=lang, settings=self.settings)
            except pipeline.PipelineError as exc:
                # The text reply is still shown; the child just doesn't hear it.
                log.error("text-to-speech failed: %s", exc)
                error = f"tts: {exc}"
            timings["tts"] = _ms(t0)

        self._print_timings(timings)
        counted = self._countable(speak)
        if counted:
            self.limiter.add(self.turn_log.today())
        self._log(sid, input_mode, text, result, counted, speak, error)
        return result

    def _countable(self, speak: bool) -> bool:
        return speak or self.settings.count_text_only_turns

    def _finish_fixed(self, sid: str, input_mode: str, child_text: str | None, line_key: str,
                      filtered: str, lang: str, speak: bool, timings: dict[str, int],
                      *, counted: bool = False, error: str | None = None) -> TurnResult:
        result = TurnResult(reply=self.line(line_key, lang), transcript=child_text,
                            filtered=filtered, language=lang,
                            emotion=LINE_EMOTIONS.get(line_key, pipeline.DEFAULT_EMOTION),
                            timings_ms=timings)
        if speak:
            result.audio = self.line_audio(line_key, lang)
        if counted:
            self.limiter.add(self.turn_log.today())
        self._log(sid, input_mode, child_text, result, counted, speak, error)
        return result

    def reset(self, sid: str) -> None:
        self.sessions.clear(sid)


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
