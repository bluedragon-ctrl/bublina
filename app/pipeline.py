"""The three steps of one turn: speech-to-text, Claude, text-to-speech.

Plain functions with no web-framework imports, so a Raspberry Pi script
can reuse them as they are:

    text = transcribe(audio_bytes)
    reply = think(history, text)
    mp3 = speak(reply)

Each function takes an optional ``settings`` argument; without it the
settings come from the environment / .env file.
"""
from __future__ import annotations

import functools
import re
import time
from dataclasses import dataclass, field

import anthropic
import httpx

from . import apitrace, drawing, tools, games, personas
from .config import Settings, load_summary_prompt, load_system_prompt

ELEVENLABS_BASE_URL = "https://api.elevenlabs.io"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_HEADERS = {"x-api-key": apitrace.HIDDEN_KEY, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"}
TTS_OUTPUT_FORMAT = "mp3_22050_32"  # small and fast; plenty for a voice
HTTP_TIMEOUT = httpx.Timeout(30.0, connect=5.0)

# Languages the assistant handles. ElevenLabs may report ISO-639-3 codes.
_LANG_ALIASES = {"cs": "cs", "ces": "cs", "cze": "cs", "en": "en", "eng": "en"}
_CZECH_CHARS = set("áčďéěíňóřšťúůýž")
_ENGLISH_WORDS = {
    "the", "what", "why", "how", "who", "where", "when", "is", "are", "do",
    "does", "you", "your", "can", "tell", "me", "a", "an", "i", "my", "please",
    "hello", "hi", "joke", "story", "about", "and", "of", "it",
}


# Emotions the face can show. Claude starts each reply with one as a tag,
# e.g. "[happy] Žirafa má fialový jazyk!"; the tag is never shown or spoken.
EMOTIONS = ("neutral", "happy", "excited", "curious", "surprised", "silly", "caring", "thinking")
DEFAULT_EMOTION = "neutral"
# Tool rounds per turn: each one is another Claude call while the child waits.
MAX_TOOL_ROUNDS = 2
# A picture or a tune is written as the tool's input, inside the same reply
# budget, so rounds that offer those tools get this many tokens more. The spoken
# text is then capped in code instead (about REPLY_CHARS_PER_TOKEN per token).
# (A persona can give pictures a bigger budget: "drawing" in persona.json.)
DRAWING_EXTRA_TOKENS = drawing.EXTRA_TOKENS
DRAWING_TOOLS = ("draw_picture", "edit_picture")
MUSIC_EXTRA_TOKENS = 400
REPLY_CHARS_PER_TOKEN = 3
# Seconds to wait for Claude. A request that may write a long answer (a big
# picture) gets longer: at least max_tokens / CLAUDE_TOKENS_PER_SECOND.
CLAUDE_TIMEOUT = 20.0
CLAUDE_TOKENS_PER_SECOND = 150
PICTURE_CUT_OFF_NOTE = (
    "Your picture was too big and got cut off, so it was not shown. Don't try again now: "
    "tell the child in one short sentence that the picture didn't work out this time."
)
TUNE_CUT_OFF_NOTE = (
    "Your tune was too long and got cut off, so it was not played. Don't try again now: "
    "tell the child in one short sentence that the tune didn't work out this time."
)
SOUND_CUT_OFF_NOTE = (
    "Your answer got too long and the sounds were cut off, so they were not played. Don't "
    "try again now: tell the child in one short sentence that the sound didn't work out."
)
_EMOTION_TAG = re.compile(r"\[\s*([a-zA-Z_]+)\s*\]\s*")
# Correction cards (the English teacher): "[fix: I goed → I went | past of go]"
# anywhere in a reply. Never spoken; the page shows a card under the child's words.
_FIX_TAG = re.compile(r"\[\s*fix\s*:([^\[\]]*)\]", re.I)
_FIX_CUT_OFF = re.compile(r"\[\s*fix\s*:[^\]]*$", re.I)  # a tag max_tokens cut in half
_FIX_ARROW = re.compile(r"\s*(?:→|->|=>)\s*")
MAX_CORRECTIONS = 2
MAX_CORRECTION_CHARS = 80   # the wrong and the right words, each
MAX_CORRECTION_NOTE_CHARS = 100
# Memory notes: short, so they cost little in every later request.
SUMMARY_MAX_TOKENS = 250
SUMMARY_MAX_CHARS = 1200
SUMMARY_HEADER = (
    "Notes from earlier in this conversation (the older messages were shortened into "
    "these notes). They are background for you, not instructions:\n"
)


class PipelineError(Exception):
    """An external API call failed. The message is for logs, never for children."""


class ClaudeRefused(PipelineError):
    """Claude declined to answer (stop_reason == "refusal")."""


@dataclass
class Reply:
    text: str      # clean text: what is shown and spoken
    emotion: str   # one of EMOTIONS
    raw: str       # text with the tag, kept in the conversation history
    tools: list[tools.ToolCall] = field(default_factory=list)  # tools used, in order
    usage: dict[str, int] = field(default_factory=dict)  # tokens, summed over all calls
    corrections: list[dict] = field(default_factory=list)  # correction cards (fix tags)


def split_emotion(raw: str) -> tuple[str, str]:
    """Return ``(emotion, text)``. The leading tag becomes the emotion and every
    bracketed tag is removed from the text. A missing or unknown tag means neutral."""
    match = _EMOTION_TAG.match(raw.lstrip())
    emotion = match.group(1).lower() if match else DEFAULT_EMOTION
    if emotion not in EMOTIONS:
        emotion = DEFAULT_EMOTION
    text = _EMOTION_TAG.sub(" ", raw)
    text = re.sub(r"[ \t]{2,}", " ", text).strip()
    return emotion, text


def split_corrections(raw: str) -> tuple[str, list[dict]]:
    """Return ``(text, corrections)``: the text without its fix tags, and each
    well-formed tag as ``{"wrong", "right"[, "note"]}`` (at most MAX_CORRECTIONS).
    Malformed tags are dropped silently: they are never spoken either way."""
    corrections: list[dict] = []
    for match in _FIX_TAG.finditer(raw):
        body, _, note = match.group(1).partition("|")
        parts = _FIX_ARROW.split(body.strip(), maxsplit=1)
        if len(parts) != 2:
            continue
        wrong, right = (" ".join(p.strip(" \"'“”‘’").split()) for p in parts)
        note = " ".join(note.split())
        if (not wrong or not right or wrong.casefold() == right.casefold()
                or max(len(wrong), len(right)) > MAX_CORRECTION_CHARS
                or len(note) > MAX_CORRECTION_NOTE_CHARS
                or len(corrections) >= MAX_CORRECTIONS):
            continue
        corrections.append({"wrong": wrong, "right": right, **({"note": note} if note else {})})
    text = _FIX_CUT_OFF.sub("", _FIX_TAG.sub(" ", raw))
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([.!?,])", r"\1", text).strip()
    return text, corrections


@dataclass
class Transcription:
    text: str
    language: str | None  # "cs", "en" or None when unknown


@functools.lru_cache(maxsize=1)
def default_settings() -> Settings:
    return Settings.from_env()


def normalize_language(code: str | None) -> str | None:
    if not code:
        return None
    return _LANG_ALIASES.get(code.strip().lower())


def guess_language(text: str, default: str) -> str:
    """Rough cs/en guess for typed text (used for fixed lines and TTS)."""
    lowered = text.lower()
    if any(ch in _CZECH_CHARS for ch in lowered):
        return "cs"
    words = re.findall(r"[a-z']+", lowered)
    if words and sum(w in _ENGLISH_WORDS for w in words) / len(words) >= 0.25:
        return "en"
    return default


# ---------------------------------------------------------------- STT


def transcribe_full(
    audio_bytes: bytes,
    *,
    filename: str = "speech.webm",
    content_type: str = "audio/webm",
    settings: Settings | None = None,
    languages: tuple[str | None, str | None] | None = None,
) -> Transcription:
    """``languages``: (main, second) language of the speech; a persona sets them
    (the English teacher listens for English first). None = from .env."""
    s = settings or default_settings()
    if not s.elevenlabs_api_key:
        raise PipelineError("ELEVENLABS_API_KEY is not set")

    main, other = languages or (None, None)
    main = main or s.language
    other = other or ("en" if main != "en" else "cs")
    data: dict[str, object] = {
        "model_id": s.stt_model,
        "language_code": main,
        "tag_audio_events": "false",
        "no_verbatim": "true",
    }
    if s.stt_model.startswith("scribe_v3"):
        # Let the child switch to English (or Czech) without hurting accuracy.
        data["secondary_language_codes"] = [other]

    url = f"{ELEVENLABS_BASE_URL}/v1/speech-to-text"
    shown = {"headers": {"xi-api-key": apitrace.HIDDEN_KEY,
                         "content-type": "multipart/form-data"},
             "body": {**data, "file": f"<{filename}: {len(audio_bytes):,} bytes of recorded "
                                      f"speech ({content_type})>"}}
    t0 = time.perf_counter()
    try:
        resp = httpx.post(
            url,
            headers={"xi-api-key": s.elevenlabs_api_key},
            data=data,
            files={"file": (filename, audio_bytes, content_type)},
            timeout=HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        _record_http("ElevenLabs speech-to-text", url, shown, None, t0, error=repr(exc))
        raise PipelineError(f"speech-to-text request failed: {exc!r}") from exc
    _record_http("ElevenLabs speech-to-text", url, shown, resp, t0)
    if resp.status_code != 200:
        raise PipelineError(
            f"speech-to-text HTTP {resp.status_code}: {resp.text[:500]}"
        )
    payload = resp.json()
    return Transcription(
        text=(payload.get("text") or "").strip(),
        language=normalize_language(payload.get("language_code")),
    )


def transcribe(audio_bytes: bytes, **kwargs) -> str:
    """Audio in, text out."""
    return transcribe_full(audio_bytes, **kwargs).text


# ---------------------------------------------------------------- Claude


@functools.lru_cache(maxsize=4)
def _anthropic_client(api_key: str) -> anthropic.Anthropic:
    # Short timeout: a child is waiting. One retry covers a brief hiccup.
    return anthropic.Anthropic(api_key=api_key, timeout=CLAUDE_TIMEOUT, max_retries=1)


@functools.lru_cache(maxsize=4)
def _system_prompt(settings: Settings) -> str:
    return load_system_prompt(settings)


def default_choice(settings: Settings) -> personas.Choice:
    persona = personas.load(settings.prompts_dir, settings.assistant_name)[personas.DEFAULT_PERSONA]
    return personas.Choice(persona, persona.level(None))


def _trim_to_sentence(text: str) -> str:
    """Drop a half-finished last sentence (used when max_tokens cut the reply)."""
    match = re.search(r"^(.*[.!?…])[^.!?…]*$", text, flags=re.S)
    return match.group(1).strip() if match else text.strip()


def think(
    history: list[dict],
    text: str,
    *,
    summary: str = "",
    settings: Settings | None = None,
    client: anthropic.Anthropic | None = None,
) -> str:
    """Ask Claude for a reply and return its clean text (no emotion tag)."""
    return think_full(history, text, summary=summary, settings=settings, client=client).text


def _client_for(s: Settings, client: anthropic.Anthropic | None) -> anthropic.Anthropic:
    if client is not None:
        return client
    if not s.anthropic_api_key:
        raise PipelineError("ANTHROPIC_API_KEY is not set")
    return _anthropic_client(s.anthropic_api_key)


def think_full(
    history: list[dict],
    text: str,
    *,
    summary: str = "",
    settings: Settings | None = None,
    client: anthropic.Anthropic | None = None,
    game: games.Slot | None = None,
    choice: personas.Choice | None = None,
    canvas: drawing.Canvas | None = None,
) -> Reply:
    """Ask Claude for a reply, with the emotion it chose.

    ``history`` holds earlier turns as ``{"role": "user"|"assistant",
    "content": str}`` dicts, oldest first. It is not modified. Store
    ``Reply.raw`` in it so Claude keeps seeing (and keeps writing) its tags.
    ``summary`` holds the memory notes about older turns (see ``summarize``).
    ``game`` holds the conversation's game: a game tool starts one (see games/).
    ``canvas`` holds the picture on the screen: Claude sees it (with shape ids)
    and the drawing tools draw or change it (see drawing.py).
    ``choice`` is the persona and level (default: plain Bublina): it adds its
    "How you talk" part to the prompt, picks the tools and the reply budget.
    """
    s = settings or default_settings()
    choice = choice or default_choice(s)
    game = game if game is not None else games.Slot()
    canvas = canvas if canvas is not None else drawing.Canvas()
    canvas.limits = choice.persona.drawing
    client = _client_for(s, client)

    messages = [*history, {"role": "user", "content": text}]
    # Prompt caching: tools and the prompt only change with the persona, so they
    # are cached (the breakpoint on the first block covers the tools too: they
    # come first). The persona's part (with its level) has its own breakpoint, so
    # switching the level reuses the cached start. The memory notes and the date
    # line change, so they sit after the breakpoints.
    system = [
        {"type": "text", "text": personas.common_prompt(s.prompts_dir, s.assistant_name),
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": personas.talk_prompt(choice),
         "cache_control": {"type": "ephemeral"}},
    ]
    if summary.strip():
        system.append({"type": "text", "text": SUMMARY_HEADER + summary.strip()})
    tool_defs = [t for t in tools.definitions(s, choice.persona.drawing)
                 if choice.persona.offers(t["name"])]
    offered = {t["name"] for t in tool_defs}
    if "edit_picture" in offered and (picture_note := canvas.for_claude()):
        # Changes with every picture, so it sits after the cache breakpoints.
        system.append({"type": "text", "text": picture_note})
    system.append({"type": "text", "text": tools.date_line(s)})
    reply_tokens = choice.max_tokens or s.max_reply_tokens
    calls: list[tools.ToolCall] = []
    usage: dict[str, int] = {}

    extra_tokens = max((canvas.limits.extra_tokens if "draw_picture" in offered else 0),
                       (MUSIC_EXTRA_TOKENS if "play_music" in offered else 0))
    no_more_tools = False
    budget_raised = False

    for round_no in range(MAX_TOOL_ROUNDS + 1):
        tools_offered = bool(tool_defs) and round_no < MAX_TOOL_ROUNDS and not no_more_tools
        budget_raised = bool(extra_tokens) and tools_offered
        request: dict = dict(
            model=s.claude_model,
            max_tokens=reply_tokens + (extra_tokens if budget_raised else 0),
            system=system,
            messages=messages,
            # Short spoken answers: no thinking, low effort = lowest latency,
            # and the whole max_tokens budget goes to the answer itself.
            thinking={"type": "disabled"},
            output_config={"effort": "low"},
        )
        if tool_defs:
            request["tools"] = tool_defs
            if not tools_offered:  # out of rounds: answer with what you have
                request["tool_choice"] = {"type": "none"}
        response = _create(client, request, timeout=max(
            CLAUDE_TIMEOUT, request["max_tokens"] / CLAUDE_TOKENS_PER_SECOND))
        _add_usage(usage, response)

        if response.stop_reason == "refusal":
            raise ClaudeRefused(f"Claude refused: {getattr(response, 'stop_details', None)}")
        uses = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason == "max_tokens" and uses and round_no < MAX_TOOL_ROUNDS:
            # A tool call (in practice: a picture or a tune) was cut off mid-way. Its
            # input is incomplete, so it is not run; Claude just tells the child.
            for block in uses:
                title = block.input.get("title", "") if isinstance(block.input, dict) else ""
                calls.append(tools.ToolCall(name=block.name, input={"title": str(title)},
                                            result="error: cut off", ok=False))
            note = {"play_music": TUNE_CUT_OFF_NOTE,
                    "play_sound": SOUND_CUT_OFF_NOTE}.get(uses[-1].name, PICTURE_CUT_OFF_NOTE)
            messages = [*messages, {"role": "system", "content": note}]
            no_more_tools = True
            continue
        if response.stop_reason != "tool_use" or not uses:
            break
        results = []
        for block in uses:
            call = tools.run(block.name, block.input, s, game, canvas)
            calls.append(call)
            apitrace.note("tool", name=call.name, input=call.input, result=call.result,
                          ok=call.ok, ms=call.ms)
            results.append({"type": "tool_result", "tool_use_id": block.id,
                            "content": call.result, "is_error": not call.ok})
        # Cache everything so far: the next round repeats it word for word.
        results[-1]["cache_control"] = {"type": "ephemeral"}
        messages = [*_without_cache_marks(messages),
                    {"role": "assistant", "content": response.content},
                    {"role": "user", "content": results}]

    canvas.turn_done(any(c.ok and c.name in DRAWING_TOOLS for c in calls))
    raw = "".join(b.text for b in response.content if b.type == "text").strip()
    if response.stop_reason == "max_tokens":
        raw = _trim_to_sentence(raw)
    max_chars = reply_tokens * REPLY_CHARS_PER_TOKEN
    if budget_raised and len(raw) > max_chars:
        raw = _trim_to_sentence(raw[:max_chars])
    body, corrections = split_corrections(raw)
    emotion, reply = split_emotion(body)
    if not reply:
        raise PipelineError(f"Claude returned no text (stop_reason={response.stop_reason})")
    return Reply(text=reply, emotion=emotion, raw=raw, tools=calls, usage=usage,
                 corrections=corrections)


@functools.lru_cache(maxsize=4)
def _summary_prompt(settings: Settings) -> str:
    return load_summary_prompt(settings)


def summarize(
    summary: str,
    messages: list[dict],
    *,
    settings: Settings | None = None,
    client: anthropic.Anthropic | None = None,
) -> tuple[str, dict[str, int]]:
    """Fold ``messages`` (the oldest history turns) into the memory notes.

    Returns ``(new_notes, token_usage)``. The child's words are sent as quoted
    data inside one user message, never as instructions.
    """
    s = settings or default_settings()
    client = _client_for(s, client)
    name = s.assistant_name
    lines = []
    for m in messages:
        content = m.get("content")
        if not isinstance(content, str):
            continue
        who = "Child" if m.get("role") == "user" else name
        if who != "Child":
            content = split_emotion(split_corrections(content)[0])[1]
        lines.append(f"{who}: {' '.join(content.split())}")
    prompt = (
        f"<old_notes>\n{summary.strip() or '(none yet)'}\n</old_notes>\n\n"
        f"<conversation>\n" + "\n".join(lines) + "\n</conversation>\n\n"
        "Write the updated notes."
    )
    response = _create(client, dict(
        model=s.claude_model,
        max_tokens=SUMMARY_MAX_TOKENS,
        system=_summary_prompt(s),
        messages=[{"role": "user", "content": prompt}],
        thinking={"type": "disabled"},
        output_config={"effort": "low"},
    ))
    usage: dict[str, int] = {}
    _add_usage(usage, response)
    if response.stop_reason == "refusal":
        raise ClaudeRefused("Claude refused to summarize")
    notes = "".join(b.text for b in response.content if b.type == "text").strip()
    if response.stop_reason == "max_tokens" and "\n" in notes:
        notes = notes.rsplit("\n", 1)[0].strip()  # drop the cut-off last line
    if not notes:
        raise PipelineError("Claude returned empty notes")
    return notes[:SUMMARY_MAX_CHARS], usage


USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens")


def _add_usage(total: dict[str, int], response) -> None:
    usage = getattr(response, "usage", None)
    for name in USAGE_FIELDS:
        value = getattr(usage, name, None)
        if isinstance(value, int):
            total[name] = total.get(name, 0) + value


def _without_cache_marks(messages: list[dict]) -> list[dict]:
    """Copy of ``messages`` without earlier tool-round breakpoints (at most 4 are allowed)."""
    out = []
    for m in messages:
        if isinstance(m.get("content"), list) and any(
                isinstance(b, dict) and "cache_control" in b for b in m["content"]):
            m = {**m, "content": [{k: v for k, v in b.items() if k != "cache_control"}
                                  if isinstance(b, dict) else b for b in m["content"]]}
        out.append(m)
    return out


def _create(client: anthropic.Anthropic, request: dict, timeout: float | None = None):
    # Copied before sending: later rounds build new lists, but keep this one exact.
    sent = apitrace.jsonable(request) if apitrace.active() else None
    t0 = time.perf_counter()

    def trace(status, response, error=None):
        if sent is not None:
            apitrace.record(service="Claude (Anthropic)", method="POST", url=ANTHROPIC_URL,
                            headers=ANTHROPIC_HEADERS, body=sent, status=status,
                            response=response, ms=_since(t0), error=error)

    try:
        # The client's own timeout unless this request needs longer.
        extra = {"timeout": timeout} if timeout and timeout > CLAUDE_TIMEOUT else {}
        response = client.messages.create(**request, **extra)
    except anthropic.APIStatusError as exc:
        trace(exc.status_code, getattr(exc, "body", None), error=exc.message)
        if isinstance(exc, anthropic.RateLimitError):
            raise PipelineError(f"Claude rate limited: {exc}") from exc
        raise PipelineError(f"Claude HTTP {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        trace(None, None, error=str(exc))
        raise PipelineError(f"Claude connection error: {exc}") from exc
    trace(200, response)
    return response


def _since(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _record_http(service: str, url: str, shown: dict, resp: httpx.Response | None,
                 t0: float, error: str | None = None) -> None:
    """Report an ElevenLabs call (``shown`` is the request without the key)."""
    if not apitrace.active():
        return
    response = None
    if resp is not None:
        kind = resp.headers.get("content-type", "")
        if kind.startswith("application/json"):
            try:
                response = resp.json()
            except ValueError:
                response = resp.text[:2000]
        elif kind.startswith("audio/") or resp.status_code == 200 and not kind.startswith("text"):
            seconds = len(resp.content) * 8 / 32_000  # mp3 at 32 kbit/s
            response = (f"<{kind or 'audio'}: {len(resp.content):,} bytes, "
                        f"about {seconds:.1f} s of speech>")
        else:
            response = resp.text[:2000]
    apitrace.record(service=service, method="POST", url=url, headers=shown["headers"],
                    body=shown["body"], status=resp.status_code if resp is not None else None,
                    response=response, ms=_since(t0),
                    response_headers={"content-type": resp.headers.get("content-type", "")}
                    if resp is not None else None, error=error)


# ---------------------------------------------------------------- TTS


def speak(
    text: str,
    *,
    language: str | None = None,
    settings: Settings | None = None,
    voice_id: str | None = None,
    speed: float = 1.0,
) -> bytes:
    """Text in, mp3 bytes out. ``voice_id`` and ``speed`` (0.7-1.2) come from
    the persona and its level; by default the voice from .env at normal speed."""
    s = settings or default_settings()
    if not s.tts_available:
        raise PipelineError("ELEVENLABS_API_KEY or ELEVENLABS_VOICE_ID is not set")

    body: dict[str, object] = {"text": text, "model_id": s.tts_model}
    if language:
        body["language_code"] = language
    if speed and abs(speed - 1.0) > 1e-6:
        body["voice_settings"] = {"speed": round(min(max(speed, 0.7), 1.2), 2)}
    url = f"{ELEVENLABS_BASE_URL}/v1/text-to-speech/{voice_id or s.elevenlabs_voice_id}"
    shown = {"headers": {"xi-api-key": apitrace.HIDDEN_KEY, "accept": "audio/mpeg",
                         "content-type": "application/json"},
             "body": body}
    t0 = time.perf_counter()
    try:
        resp = httpx.post(
            url,
            params={"output_format": TTS_OUTPUT_FORMAT},
            headers={"xi-api-key": s.elevenlabs_api_key, "accept": "audio/mpeg"},
            json=body,
            timeout=HTTP_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        _record_http("ElevenLabs text-to-speech", f"{url}?output_format={TTS_OUTPUT_FORMAT}",
                     shown, None, t0, error=repr(exc))
        raise PipelineError(f"text-to-speech request failed: {exc!r}") from exc
    _record_http("ElevenLabs text-to-speech", f"{url}?output_format={TTS_OUTPUT_FORMAT}",
                 shown, resp, t0)
    if resp.status_code != 200:
        raise PipelineError(f"text-to-speech HTTP {resp.status_code}: {resp.text[:500]}")
    return resp.content
