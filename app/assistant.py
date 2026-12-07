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

from . import apitrace, drawing, pipeline, games, personas
from .config import Settings, load_lines
from .personas import Choice
from .safety import TurnLimiter
from .turnlog import TurnLog

log = logging.getLogger("bublina")

SESSION_TTL_SECONDS = 2 * 60 * 60
MAX_TEXT_CHARS = 500
TTS_CACHE_MAX_FILES = 500   # spoken replies kept on disk (~10-30 KB each)
SPEAKABLE_PER_SESSION = 20  # recent replies a page may ask to hear (read-aloud button)

# Face shown with each fixed line (Claude picks the emotion for its own replies).
LINE_EMOTIONS = {
    "not_heard": "curious",
    "error": "surprised",
    "redirect": "silly",
    "fallback": "silly",
    "goodbye": "caring",
    "game_won": "excited",
    "game_lost": "caring",
    "game_stopped": "happy",
}
# A game started from the menu ends with one of these lines instead of a Claude turn.
MENU_GAME_LINES = {games.WON: "game_won", games.LOST: "game_lost"}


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
    reply_id: str | None = None  # lets a text-only page ask for the audio later
    corrections: list[dict] = field(default_factory=list)  # cards under the child's words


@dataclass
class _Session:
    history: list[dict] = field(default_factory=list)
    summary: str = ""          # memory notes about turns no longer in ``history``
    summarizing: bool = False  # a summary is being written in the background
    last_seen: float = field(default_factory=time.monotonic)
    # reply_id -> (text, language, persona): only these may be spoken on request, so
    # the read-aloud endpoint can't be used to make ElevenLabs say anything else.
    speakable: dict[str, tuple[str, str, Choice | None]] = field(default_factory=dict)
    game: games.Slot = field(default_factory=games.Slot)  # the game in the window, if any
    canvas: drawing.Canvas = field(default_factory=drawing.Canvas)  # the picture on the screen
    persona: str = personas.DEFAULT_PERSONA  # who the child is talking to


class SessionStore:
    """Conversation history per browser session, in memory only.

    The newest ``max_turns`` exchanges are kept word for word. With
    ``summarize`` on, older ones are not just dropped: ``add_exchange`` hands
    them out to be folded into short memory notes (``finish_summary``).
    """

    def __init__(self, max_turns: int, ttl: float = SESSION_TTL_SECONDS,
                 summarize: bool = False):
        self.max_turns = max_turns
        self.ttl = ttl
        self.summarize = summarize and max_turns > 0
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

    def summary(self, sid: str) -> str:
        with self._lock:
            session = self._sessions.get(sid)
            return session.summary if session else ""

    def add_exchange(self, sid: str, user_text: str, reply: str
                     ) -> tuple[str, list[dict]] | None:
        """Store one exchange. Returns ``(notes, old_messages)`` when the oldest
        turns should now be summarized, else None."""
        with self._lock:
            session = self._sessions.setdefault(sid, _Session())
            session.history += [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": reply},
            ]
            session.last_seen = time.monotonic()
            keep = max(self.max_turns, 0) * 2
            if not self.summarize:
                session.history = session.history[-keep:] if keep else []
                return None
            # Safety net if summaries keep failing or lag behind.
            session.history = session.history[-2 * keep:]
            if len(session.history) <= keep or session.summarizing:
                return None
            # Fold everything except the newest half, so the next summary is
            # several turns away and the latest turns stay word for word.
            keep_after = max(self.max_turns // 2, 1) * 2
            session.summarizing = True
            return session.summary, list(session.history[:-keep_after])

    def finish_summary(self, sid: str, folded: list[dict], notes: str | None) -> None:
        """Replace the ``folded`` messages with ``notes`` (None: the summary
        failed, so keep only the newest turns, as if summaries were off)."""
        with self._lock:
            session = self._sessions.get(sid)
            if session is None:
                return  # conversation was reset or expired meanwhile
            session.summarizing = False
            if notes is None:  # forget the oldest turns, as without summaries
                session.history = session.history[-max(self.max_turns, 0) * 2:]
                return
            if session.history[:len(folded)] != folded:
                return  # history changed meanwhile (trimmed by the safety net)
            session.summary = notes
            session.history = session.history[len(folded):]

    def use_persona(self, sid: str, persona: str) -> bool:
        """Note who the child talks to. Another persona starts a new conversation
        (history, memory notes and game are forgotten). True when it did."""
        with self._lock:
            session = self._sessions.get(sid)
            if session is None:
                self._sessions[sid] = _Session(persona=persona)
                return False
            if session.persona == persona:
                return False
            self._sessions[sid] = _Session(persona=persona, speakable=session.speakable)
            return True

    def game(self, sid: str) -> games.Slot:
        """The session's game slot (one turn or move at a time changes it)."""
        with self._lock:
            return self._sessions.setdefault(sid, _Session()).game

    def canvas(self, sid: str) -> drawing.Canvas:
        """The session's picture, which Claude can draw again or change."""
        with self._lock:
            return self._sessions.setdefault(sid, _Session()).canvas

    def remember_reply(self, sid: str, text: str, language: str,
                       choice: Choice | None = None) -> str:
        reply_id = secrets.token_urlsafe(8)
        with self._lock:
            session = self._sessions.setdefault(sid, _Session())
            session.speakable[reply_id] = (text, language, choice)
            while len(session.speakable) > SPEAKABLE_PER_SESSION:
                session.speakable.pop(next(iter(session.speakable)))
        return reply_id

    def speakable(self, sid: str, reply_id: str) -> tuple[str, str, Choice | None] | None:
        with self._lock:
            session = self._sessions.get(sid)
            return session.speakable.get(reply_id) if session else None

    def clear(self, sid: str) -> None:
        with self._lock:
            self._sessions.pop(sid, None)


class Assistant:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.lines = load_lines(settings)
        # Who Bublina can be (prompts/personas/); the default comes first.
        self.personas = personas.load(settings.prompts_dir, settings.assistant_name)
        self.default_choice = self.choose(None, None)
        # The shared blocklist plus the personas' own (for their languages).
        self.blocklist = personas.blocklist(settings.prompts_dir)
        self.turn_log = TurnLog(settings.logs_dir, settings.timezone, settings.log_retention_days)
        today = self.turn_log.today()
        self.limiter = TurnLimiter(
            settings.max_turns_per_day, today, self.turn_log.count_counted(today)
        )
        self.sessions = SessionStore(settings.max_history_turns,
                                     summarize=settings.summarize_history)
        # The newest turns' API calls, for "Under the hood" on the parent page.
        trace_disk = (TurnLog(settings.logs_dir / "api", settings.timezone,
                              settings.api_trace_days)
                      if settings.api_trace_days > 0 else None)
        self.traces = apitrace.TraceStore(settings.api_trace_turns, trace_disk)
        # How background work (memory notes) is started; tests run it inline.
        self.run_in_background = lambda fn, *args: threading.Thread(
            target=fn, args=args, daemon=True).start()
        self.turn_log.purge_old()

    # ------------------------------------------------------------ helpers

    def choose(self, persona: str | None, level: str | None) -> Choice:
        """The persona and level the page asked for; unknown ones fall back to
        plain Bublina and the persona's first level."""
        found = self.personas.get(persona or "") or self.personas[personas.DEFAULT_PERSONA]
        return Choice(found, found.level(level))

    def enter(self, sid: str, persona: str | None, level: str | None) -> Choice:
        """``choose``, and start a new conversation when the persona changed."""
        choice = self.choose(persona, level)
        if self.sessions.use_persona(sid, choice.persona.id):
            log.info("persona switched to %s: new conversation", choice.persona.id)
        return choice

    def _voice(self, choice: Choice | None) -> tuple[str, float]:
        """(ElevenLabs voice id, speed) for a persona and level."""
        choice = choice or self.default_choice
        return choice.persona.voice_id(self.settings.elevenlabs_voice_id), choice.tts_speed

    def line(self, key: str, language: str | None = None) -> str:
        lang = language if language in self.lines else self.settings.language
        table = self.lines.get(lang) or self.lines.get("en") or {}
        return table.get(key, "")

    def line_audio(self, key: str, language: str | None = None,
                   choice: Choice | None = None) -> bytes | None:
        """Spoken version of a fixed line, cached on disk so it still works
        when ElevenLabs is down (after it was generated once)."""
        text = self.line(key, language)
        if not text:
            return None
        voice, speed = self._voice(choice)
        extra = f"|{speed:g}" if speed != 1.0 else ""  # old names stay valid at normal speed
        digest = hashlib.sha1(
            f"{voice}|{self.settings.tts_model}|{text}{extra}".encode()
        ).hexdigest()[:16]
        path = self.settings.cache_dir / f"line-{key}-{digest}.mp3"
        if path.exists():
            apitrace.note("cached_line", text=text)
            return path.read_bytes()
        if not self.settings.tts_available:
            return None
        try:
            audio = pipeline.speak(text, language=language, settings=self.settings,
                                   voice_id=voice, speed=speed)
        except pipeline.PipelineError as exc:
            log.error("TTS for fixed line %r failed: %s", key, exc)
            return None
        try:
            self.settings.cache_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(audio)
        except OSError as exc:
            log.warning("could not cache line audio: %s", exc)
        return audio

    def speak_cached(self, text: str, language: str | None,
                     choice: Choice | None = None) -> tuple[bytes, bool]:
        """Spoken reply, reusing an earlier recording of the same words.

        Returns ``(mp3, from_cache)``. Repeated jokes, riddles and replays cost
        no ElevenLabs characters. The oldest files go beyond TTS_CACHE_MAX_FILES.
        """
        s = self.settings
        voice, speed = self._voice(choice)
        extra = f"|{speed:g}" if speed != 1.0 else ""  # old names stay valid at normal speed
        digest = hashlib.sha1(
            f"{voice}|{s.tts_model}|{language}|{text}{extra}".encode()
        ).hexdigest()[:20]
        folder = s.cache_dir / "tts"
        path = folder / f"{digest}.mp3"
        try:
            audio = path.read_bytes()
            path.touch()  # recently used: keep it longer
            apitrace.note("cached_speech", text=text)
            return audio, True
        except OSError:
            pass
        audio = pipeline.speak(text, language=language, settings=s, voice_id=voice, speed=speed)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(audio)
            files = sorted(folder.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
            for old in files[:-TTS_CACHE_MAX_FILES]:
                old.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("could not cache reply audio: %s", exc)
        return audio, False

    def speak_reply(self, sid: str, reply_id: str) -> bytes | None:
        """Audio for an earlier reply of this session (the read-aloud button)."""
        found = self.sessions.speakable(sid, reply_id)
        if not found or not self.settings.tts_available:
            return None
        text, lang, choice = found
        t0 = time.perf_counter()
        with apitrace.capture() as calls:
            try:
                audio, cached = self.speak_cached(text, lang, choice)
            except pipeline.PipelineError as exc:
                log.error("read-aloud failed: %s", exc)
                audio = None
        self._keep_trace(sid, "read_aloud", None, text, "error" if audio is None else None, calls)
        if audio is None:
            return None
        entry = {"session": sid[:8], "input_mode": "read_aloud", "reply_mode": "spoken",
                 "reply": text, "language": lang, **(choice or self.default_choice).log_fields(),
                 "counted": False, "tts_chars": 0 if cached else len(text),
                 "timings_ms": {"tts": _ms(t0)}}
        try:
            self.turn_log.append(entry)
        except OSError as exc:
            log.error("could not write log: %s", exc)
        return audio

    def _summarize(self, sid: str, notes: str, folded: list[dict]) -> None:
        """Fold old turns into the memory notes (runs after the reply was sent)."""
        t0 = time.perf_counter()
        with apitrace.capture() as calls:
            try:
                new_notes, usage = pipeline.summarize(notes, folded, settings=self.settings)
            except pipeline.PipelineError as exc:
                new_notes, usage = None, {}
                log.error("summary failed, older turns forgotten: %s", exc)
        self._keep_trace(sid, "memory", None, new_notes, None if new_notes else "error", calls)
        if new_notes is None:
            self.sessions.finish_summary(sid, folded, None)
            return
        self.sessions.finish_summary(sid, folded, new_notes)
        # Logged so parents can see what Bublina remembers, and what it cost.
        entry = {"session": sid[:8], "input_mode": "memory", "reply_mode": "notes",
                 "reply": new_notes, "counted": False, "usage": usage,
                 "timings_ms": {"summary": _ms(t0)}}
        try:
            self.turn_log.append(entry)
        except OSError as exc:
            log.error("could not write log: %s", exc)

    def warm_line_cache(self) -> None:
        """Pre-generate the fixed lines (best effort, call in the background)."""
        for lang in self.lines:
            for key in self.lines[lang]:
                self.line_audio(key, lang)

    def _language_of(self, text: str, detected: str | None) -> str:
        return detected or pipeline.guess_language(text, self.settings.language)

    def _log(self, sid: str, input_mode: str, child_text: str | None, result: TurnResult,
             counted: bool, speak: bool, error: str | None = None,
             usage: dict | None = None, tts_chars: int = 0,
             choice: Choice | None = None) -> None:
        entry = {
            "session": sid[:8],
            "input_mode": input_mode,
            "reply_mode": "spoken" if speak else "text",
            "language": result.language,
            **(choice or self.default_choice).log_fields(),
            "child": child_text,
            "reply": result.reply,
            "emotion": result.emotion,
            "filtered": result.filtered or False,
            "counted": counted,
            "timings_ms": result.timings_ms,
        }
        if result.tools:
            entry["tools"] = result.tools
        if result.corrections:
            entry["corrections"] = result.corrections
        if usage:
            entry["usage"] = usage  # Claude tokens, for the cost estimate on /parent
        if tts_chars:
            entry["tts_chars"] = tts_chars  # characters ElevenLabs billed (cache hits: 0)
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

    def _keep_trace(self, sid: str, mode: str, child: str | None, reply: str | None,
                    filtered: str | None, calls: list[dict]) -> None:
        try:
            self.traces.add(when=self.turn_log.now(), session=sid, mode=mode, child=child,
                            reply=reply, filtered=filtered, calls=calls)
        except Exception:  # showing the calls must never break a turn
            log.exception("could not keep the API trace")

    def handle_voice(self, sid: str, audio: bytes, *, filename: str, content_type: str,
                     speak: bool, choice: Choice | None = None) -> TurnResult:
        """One spoken turn. ``choice`` is the persona and level (see ``enter``)."""
        choice = choice or self.default_choice
        with apitrace.capture() as calls:
            result = self._handle_voice(sid, audio, filename=filename,
                                        content_type=content_type, speak=speak, choice=choice)
        self._keep_trace(sid, "voice", result.transcript, result.reply, result.filtered, calls)
        return result

    def handle_text(self, sid: str, text: str, *, speak: bool, input_mode: str = "text",
                    detected_language: str | None = None,
                    timings: dict[str, int] | None = None,
                    choice: Choice | None = None) -> TurnResult:
        choice = choice or self.default_choice
        with apitrace.capture() as calls:
            result = self._handle_text(sid, text, speak=speak, input_mode=input_mode,
                                       detected_language=detected_language, timings=timings,
                                       choice=choice)
        self._keep_trace(sid, input_mode, result.transcript, result.reply, result.filtered,
                         calls)
        return result

    def _handle_voice(self, sid: str, audio: bytes, *, filename: str, content_type: str,
                      speak: bool, choice: Choice) -> TurnResult:
        timings: dict[str, int] = {}
        persona = choice.persona
        lang = persona.language or self.settings.language

        if self.limit_reached():  # don't spend STT credits once the day is over
            return self._finish_fixed(sid, "voice", None, "goodbye", "limit", lang, speak, timings,
                                      choice=choice)

        t0 = time.perf_counter()
        try:
            heard = pipeline.transcribe_full(
                audio, filename=filename, content_type=content_type, settings=self.settings,
                languages=(persona.stt_primary, persona.stt_secondary),
            )
        except pipeline.PipelineError as exc:
            log.error("speech-to-text failed: %s", exc)
            timings["stt"] = _ms(t0)
            self._print_timings(timings)
            return self._finish_fixed(sid, "voice", None, "error", "error", lang, speak,
                                      timings, error=str(exc), choice=choice)
        timings["stt"] = _ms(t0)

        if not heard.text:
            self._print_timings(timings)
            result = TurnResult(reply=self.line("not_heard", lang), transcript="",
                                filtered="empty", language=lang,
                                emotion=LINE_EMOTIONS["not_heard"], timings_ms=timings)
            if speak:
                result.audio = self.line_audio("not_heard", lang, choice)
            return result  # nothing said: not logged, not counted

        return self._handle_text(sid, heard.text, speak=speak, input_mode="voice",
                                detected_language=heard.language, timings=timings,
                                choice=choice)

    def _handle_text(self, sid: str, text: str, *, speak: bool, input_mode: str = "text",
                     detected_language: str | None = None,
                     timings: dict[str, int] | None = None,
                     choice: Choice) -> TurnResult:
        timings = timings if timings is not None else {}
        text = (text or "").strip()[:MAX_TEXT_CHARS]
        # A persona with its own language (the English teacher) always answers in it.
        lang = choice.persona.language or self._language_of(text, detected_language)

        if not text:
            return TurnResult(reply=self.line("not_heard", lang), transcript="",
                              filtered="empty", language=lang,
                              emotion=LINE_EMOTIONS["not_heard"], timings_ms=timings)

        if self.limit_reached():
            return self._finish_fixed(sid, input_mode, text, "goodbye", "limit", lang, speak, timings,
                                      choice=choice)

        # Input filter: skip Claude entirely.
        if hit := self.blocklist.find(text):
            log.info("input blocked (matched %r)", hit)
            counted = self.settings.count_blocked_turns and self._countable(speak)
            return self._finish_fixed(sid, input_mode, text, "redirect", "input", lang, speak,
                                      timings, counted=counted, choice=choice)

        history = self.sessions.history(sid)
        summary = self.sessions.summary(sid)
        filtered: str | None = None
        tool_calls: list[dict] = []
        corrections: list[dict] = []
        usage: dict = {}
        canvas = self.sessions.canvas(sid)
        # A picture the child never gets to see (an error, a blocked reply) must not
        # become the one Claude changes next time.
        before = canvas.snapshot()
        t0 = time.perf_counter()
        try:
            answer = pipeline.think_full(history, text, summary=summary,
                                         settings=self.settings,
                                         game=self.sessions.game(sid), choice=choice,
                                         canvas=canvas)
            reply, emotion, raw = answer.text, answer.emotion, answer.raw
            tool_calls = [call.as_dict() for call in answer.tools]
            corrections = list(getattr(answer, "corrections", None) or [])
            usage = dict(getattr(answer, "usage", None) or {})
        except pipeline.ClaudeRefused as exc:
            log.warning("%s", exc)
            reply, filtered = self.line("fallback", lang), "refusal"
            raw, emotion = reply, LINE_EMOTIONS["fallback"]
        except pipeline.PipelineError as exc:
            log.error("Claude failed: %s", exc)
            canvas.restore(before)
            timings["claude"] = _ms(t0)
            self._print_timings(timings)
            return self._finish_fixed(sid, input_mode, text, "error", "error", lang, speak,
                                      timings, error=str(exc), choice=choice)
        timings["claude"] = _ms(t0)
        if tool_calls:
            # Claude's time includes the tools; show both so slow ones stand out.
            timings["tools"] = sum(int(c.get("ms", 0)) for c in tool_calls)

        # Output filter (tool inputs and results are shown on the page too).
        shown = " ".join([reply, *(f"{c['input']} {c['result']}" for c in tool_calls),
                          *(" ".join(c.values()) for c in corrections)])
        if filtered is None and (hit := self.blocklist.find(shown)):
            log.warning("reply blocked (matched %r): %r", hit, reply)
            reply, filtered = self.line("fallback", lang), "output"
            raw, emotion = reply, LINE_EMOTIONS["fallback"]
        if filtered:
            corrections = []
            canvas.restore(before)

        if to_fold := self.sessions.add_exchange(sid, text, raw):
            self.run_in_background(self._summarize, sid, *to_fold)
        result = TurnResult(reply=reply, transcript=text, filtered=filtered,
                            language=lang, emotion=emotion, timings_ms=timings,
                            tools=tool_calls, corrections=corrections)

        error = None
        tts_chars = 0
        if speak:
            t0 = time.perf_counter()
            try:
                if filtered:
                    result.audio = self.line_audio("fallback", lang, choice)
                else:
                    result.audio, cached = self.speak_cached(reply, lang, choice)
                    tts_chars = 0 if cached else len(reply)
            except pipeline.PipelineError as exc:
                # The text reply is still shown; the child just doesn't hear it.
                log.error("text-to-speech failed: %s", exc)
                error = f"tts: {exc}"
            timings["tts"] = _ms(t0)

        elif not filtered and self.settings.tts_available:
            result.reply_id = self.sessions.remember_reply(sid, reply, lang, choice)

        self._print_timings(timings)
        counted = self._countable(speak)
        if counted:
            self.limiter.add(self.turn_log.today())
        self._log(sid, input_mode, text, result, counted, speak, error,
                  usage=usage, tts_chars=tts_chars, choice=choice)
        return result

    def _countable(self, speak: bool) -> bool:
        return speak or self.settings.count_text_only_turns

    def _finish_fixed(self, sid: str, input_mode: str, child_text: str | None, line_key: str,
                      filtered: str | None, lang: str, speak: bool, timings: dict[str, int],
                      *, counted: bool = False, error: str | None = None,
                      choice: Choice | None = None) -> TurnResult:
        result = TurnResult(reply=self.line(line_key, lang), transcript=child_text,
                            filtered=filtered, language=lang,
                            emotion=LINE_EMOTIONS.get(line_key, pipeline.DEFAULT_EMOTION),
                            timings_ms=timings)
        if speak:
            result.audio = self.line_audio(line_key, lang, choice)
        if counted:
            self.limiter.add(self.turn_log.today())
        self._log(sid, input_mode, child_text, result, counted, speak, error, choice=choice)
        return result

    def game_move(self, sid: str, data: dict) -> dict | None:
        """One move in the session's game window. No Claude call, no turn.

        Returns what the page draws, or None when no game is going on.
        Raises games.GameError for a move the game doesn't accept.
        """
        return self.sessions.game(sid).move(data)

    def game_start(self, sid: str, kind: str, options, language: str | None = None) -> dict:
        """The child picked a game in the menu: start it without Claude (no turn).
        Returns what the page draws. Raises games.GameError."""
        lang = language if language in self.lines else self.settings.language
        return games.start_from_menu(kind, options, lang, self.settings, self.sessions.game(sid))

    def game_end(self, sid: str, *, speak: bool, language: str | None = None,
                 choice: Choice | None = None) -> TurnResult | None:
        """The game window closed: tell Claude how it went, so Bublina can comment.
        A game from the menu gets a fixed line instead, so it never calls Claude.

        A game still going on counts as given up. None when there is no game.
        """
        slot = self.sessions.game(sid)
        game, menu = slot.game, slot.menu
        note = slot.end()
        if note is None:
            return None
        choice = choice or self.default_choice
        if menu:
            lang = choice.persona.language or (
                language if language in self.lines else self.settings.language)
            key = MENU_GAME_LINES.get(game.status, "game_stopped")
            return self._finish_fixed(sid, "game", note, key, None, lang, speak, {},
                                      choice=choice)
        return self.handle_text(sid, note, speak=speak, input_mode="game",
                                detected_language=language, choice=choice)

    def picture(self, sid: str) -> dict:
        """The picture on the session's screen, for the page's easel."""
        return self.sessions.canvas(sid).for_page()

    def picture_undo(self, sid: str) -> dict:
        """The child pressed undo on the easel: the picture before the last drawing
        or change. No Claude call; Claude hears of it on the next turn.
        Raises drawing.PictureError when there is nothing to undo."""
        return self.sessions.canvas(sid).undo()

    def reset(self, sid: str) -> None:
        self.sessions.clear(sid)


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
