"""FastAPI routes, browser sessions and the parent page.

Run:  uvicorn app.server:app --reload
"""
from __future__ import annotations

import base64
import hmac
import html
import logging
import secrets
import threading
import time
from collections import Counter
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .assistant import LINE_EMOTIONS, Assistant, TurnResult
from . import drawing, games
from .config import ROOT, Settings
from .sky import sky_state
from .under_the_hood import render as render_under_the_hood

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bublina")

SESSION_COOKIE = "bublina_sid"
PARENT_COOKIE = "bublina_parent"
MAX_AUDIO_BYTES = 2 * 1024 * 1024  # ~30 s of compressed speech is far below this
STATIC_DIR = ROOT / "static"
INDEX_HTML = STATIC_DIR / "index.html"


class NoCacheStaticFiles(StaticFiles):
    """The page's CSS and JS. "no-cache" makes the browser check for a newer
    copy every time, so a tablet never keeps running old code after an update."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class ChatRequest(BaseModel):
    text: str = ""
    speak: bool = False
    persona: str = ""  # who the child talks to (prompts/personas/); "" = Bublina
    level: str = ""    # the persona's level, if it has levels


class MoveRequest(BaseModel):
    move: dict = {}


class GameStartRequest(BaseModel):
    kind: str = ""
    options: dict = {}
    language: str = ""
    persona: str = ""
    level: str = ""


class GameEndRequest(BaseModel):
    speak: bool = False
    language: str = ""
    persona: str = ""
    level: str = ""


class SpeakRequest(BaseModel):
    reply_id: str = ""


def _picture_html(svg) -> str:
    """A drawing from the log as a small image. As an <img>, an SVG cannot run
    anything; it was also cleaned (tools.clean_svg) before it was logged."""
    if not isinstance(svg, str) or not svg.startswith("<svg"):
        return ""
    return (f'<br><img class="pic" alt="" width="96" height="96" '
            f'src="data:image/svg+xml,{quote(svg, safe="")}">')


def _result_json(result: TurnResult) -> dict:
    body: dict = {
        "reply": result.reply,
        "transcript": result.transcript,
        "filtered": result.filtered,
        "language": result.language,
        "emotion": result.emotion,
    }
    if result.tools and not result.filtered:
        # Shown to the child as "tool cards": how bigger chatbots work, too.
        body["tools"] = [{k: call.get(k) for k in ("name", "input", "result", "ok", "picture",
                                                    "music", "sound", "game")
                          if k in call}
                         for call in result.tools]
    if result.corrections and not result.filtered:
        # Correction cards (the English teacher): shown under the child's words, never spoken.
        body["corrections"] = result.corrections
    if result.audio:
        body["audio_base64"] = base64.b64encode(result.audio).decode("ascii")
    if result.reply_id:
        body["reply_id"] = result.reply_id  # text-only reply: "read aloud" button
    return body


def create_app(settings: Settings | None = None, *, warm_cache: bool = True) -> FastAPI:
    settings = settings or Settings.from_env()
    assistant = Assistant(settings)
    parent_tokens: set[str] = set()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Runs on real server start only (not on import), so tests never spend credits.
        if warm_cache and settings.tts_available:
            threading.Thread(target=assistant.warm_line_cache, daemon=True).start()
        yield

    app = FastAPI(title=f"{settings.assistant_name} voice assistant", docs_url=None,
                  redoc_url=None, lifespan=lifespan)
    app.state.assistant = assistant
    app.state.settings = settings

    if not settings.anthropic_api_key:
        log.warning("ANTHROPIC_API_KEY is not set: every reply will be the 'oops' line")
    if not settings.tts_available:
        log.warning("ElevenLabs key/voice not set: voice input and spoken replies are off")

    # ------------------------------------------------------------ sessions

    def session_id(request: Request, response: Response) -> str:
        sid = request.cookies.get(SESSION_COOKIE)
        if not sid or len(sid) > 64:
            sid = assistant.sessions.new_id()
            response.set_cookie(
                SESSION_COOKIE, sid, httponly=True, samesite="lax",
                secure=request.url.scheme == "https",
            )
        return sid

    def friendly_error(lang: str | None = None, speak: bool = False) -> dict:
        result = TurnResult(reply=assistant.line("error", lang), filtered="error",
                            language=lang or settings.language,
                            emotion=LINE_EMOTIONS["error"])
        if speak:
            result.audio = assistant.line_audio("error", lang)
        return _result_json(result)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):  # never show raw errors
        log.exception("unhandled error on %s", request.url.path)
        if request.url.path.startswith("/api/"):
            return JSONResponse(friendly_error())
        return HTMLResponse("Something went wrong.", status_code=500)

    # ------------------------------------------------------------ child UI

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(INDEX_HTML, headers={"Cache-Control": "no-cache"})

    app.mount("/static", NoCacheStaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/api/config")
    def api_config():
        return {
            "assistant_name": settings.assistant_name,
            "language": settings.language,
            "default_input": settings.default_input,
            "default_reply": settings.default_reply,
            "voice_available": settings.stt_available,
            "speech_available": settings.tts_available,
            "games": games.menu_games(settings),  # the page's game menu
            # Who Bublina can be (the persona menu); the first one is the default.
            "personas": [p.for_page() for p in assistant.personas.values()],
        }

    @app.get("/api/sky")
    def api_sky():
        # The page's background: time of day and weather. No AI call, no keys;
        # the weather comes from the weather tool's cache.
        return sky_state(settings)

    @app.post("/api/chat")
    def api_chat(body: ChatRequest, request: Request, response: Response):
        sid = session_id(request, response)
        speak = body.speak and settings.tts_available
        try:
            choice = assistant.enter(sid, body.persona[:40], body.level[:40])
            result = assistant.handle_text(sid, body.text, speak=speak, input_mode="text",
                                           choice=choice)
        except Exception:
            log.exception("chat turn failed")
            return friendly_error(speak=speak)
        return _result_json(result)

    # Games in a window: moves are handled without Claude (see games/base.py).
    # The game menu: the child starts a game without asking Claude.
    @app.post("/api/game/start")
    def api_game_start(body: GameStartRequest, request: Request, response: Response):
        sid = session_id(request, response)
        try:
            choice = assistant.enter(sid, body.persona[:40], body.level[:40])
            game = assistant.game_start(sid, body.kind, body.options,
                                        choice.persona.language or body.language)
        except games.GameError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return {"game": game}

    @app.post("/api/game/move")
    def api_game_move(body: MoveRequest, request: Request, response: Response):
        try:
            game = assistant.game_move(session_id(request, response), body.move)
        except games.GameError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        if game is None:
            return JSONResponse({"error": "no game"}, status_code=409)
        return {"game": game}

    @app.post("/api/game/end")
    def api_game_end(body: GameEndRequest, request: Request, response: Response):
        sid = session_id(request, response)
        speak = body.speak and settings.tts_available
        language = body.language if body.language in assistant.lines else None
        try:
            choice = assistant.choose(body.persona[:40], body.level[:40])
            result = assistant.game_end(sid, speak=speak, language=language, choice=choice)
        except Exception:
            log.exception("game end turn failed")
            return friendly_error(speak=speak)
        if result is None:
            return JSONResponse({"error": "no game"}, status_code=409)
        return _result_json(result)

    # The painter's easel: the picture on the screen, and undo (no Claude call).
    @app.get("/api/picture")
    def api_picture(request: Request, response: Response):
        return assistant.picture(session_id(request, response))

    @app.post("/api/picture/undo")
    def api_picture_undo(request: Request, response: Response):
        try:
            return assistant.picture_undo(session_id(request, response))
        except drawing.PictureError as exc:
            return JSONResponse({"error": str(exc)}, status_code=409)

    @app.post("/api/voice")
    def api_voice(
        request: Request,
        response: Response,
        audio: UploadFile = File(...),
        speak: bool = Form(True),
        persona: str = Form(""),
        level: str = Form(""),
    ):
        sid = session_id(request, response)
        speak = speak and settings.tts_available
        data = audio.file.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            log.warning("audio upload too large (%d bytes)", len(data))
            return friendly_error(speak=speak)
        try:
            result = assistant.handle_voice(
                sid, data,
                filename=audio.filename or "speech.webm",
                content_type=audio.content_type or "application/octet-stream",
                speak=speak,
                choice=assistant.enter(sid, persona[:40], level[:40]),
            )
        except Exception:
            log.exception("voice turn failed")
            return friendly_error(speak=speak)
        return _result_json(result)

    @app.post("/api/speak")
    def api_speak(body: SpeakRequest, request: Request, response: Response):
        """Audio for an earlier text-only reply of this browser (read-aloud button)."""
        audio = assistant.speak_reply(session_id(request, response), body.reply_id[:40])
        if not audio:
            return JSONResponse({"ok": False}, status_code=404)
        return {"ok": True, "audio_base64": base64.b64encode(audio).decode("ascii")}

    @app.post("/api/reset")
    def api_reset(request: Request, response: Response):
        assistant.reset(session_id(request, response))
        return {"ok": True}

    # ------------------------------------------------------------ parent page

    def parent_enabled() -> bool:
        return bool(settings.parent_pin) and settings.parent_pin != "change-me"

    def is_parent(request: Request) -> bool:
        token = request.cookies.get(PARENT_COOKIE)
        return bool(token) and token in parent_tokens

    @app.get("/parent", response_class=HTMLResponse)
    def parent(request: Request, day: str | None = None):
        if not parent_enabled():
            return HTMLResponse(_page("Parent page", "<p>Set <code>PARENT_PIN</code> in "
                                      "<code>.env</code> and restart the server.</p>"))
        if not is_parent(request):
            return HTMLResponse(_login_page())
        tl = assistant.turn_log
        day = day or tl.today()
        try:
            entries = tl.read(day)
        except ValueError:
            day, entries = tl.today(), tl.read(tl.today())
        return HTMLResponse(_log_page(day, entries, tl.days(), assistant, settings))

    @app.get("/parent/api", response_class=HTMLResponse)
    def parent_api(request: Request):
        """Under the hood: the real API requests and responses of recent turns."""
        if not parent_enabled() or not is_parent(request):
            return RedirectResponse("/parent", status_code=303)
        body = render_under_the_hood(assistant.traces.items(), settings,
                                     assistant.traces.enabled)
        return HTMLResponse(_page(f"{settings.assistant_name} – under the hood", body))

    @app.post("/parent/login")
    def parent_login(request: Request, pin: str = Form("")):
        if parent_enabled() and hmac.compare_digest(pin.encode(), settings.parent_pin.encode()):
            token = secrets.token_urlsafe(24)
            parent_tokens.add(token)
            resp = RedirectResponse("/parent", status_code=303)
            resp.set_cookie(PARENT_COOKIE, token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=12 * 3600)
            return resp
        time.sleep(1.0)  # slow down guessing
        return HTMLResponse(_login_page(error=True), status_code=401)

    @app.post("/parent/logout")
    def parent_logout(request: Request):
        parent_tokens.discard(request.cookies.get(PARENT_COOKIE, ""))
        resp = RedirectResponse("/parent", status_code=303)
        resp.delete_cookie(PARENT_COOKIE)
        return resp

    return app


# ---------------------------------------------------------------- HTML


def _page(title: str, body: str) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<style>
 body{{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#222}}
 table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid #ddd;padding:.4rem;
 text-align:left;vertical-align:top}} th{{background:#f4f4f8}} .f{{background:#fff3e0}}
 .muted{{color:#777;font-size:.85em}}
 .pic{{border:1px solid #ddd;border-radius:6px;background:#fff;margin-top:4px}}
 .stats{{background:#f4f4f8;border-radius:8px;padding:.7rem 1rem;margin:1rem 0;line-height:1.6}} input,button,select{{font-size:1rem;padding:.4rem}}
</style></head><body>{body}</body></html>"""


def _login_page(error: bool = False) -> str:
    msg = '<p style="color:#c00">Wrong PIN.</p>' if error else ""
    return _page("Parent login", f"""<h1>Parent page</h1>{msg}
<form method="post" action="/parent/login">
 <input type="password" name="pin" inputmode="numeric" autocomplete="current-password"
  placeholder="PIN" autofocus> <button>Open</button></form>""")


def _persona_html(item: dict, assistant: Assistant) -> str:
    """Who Bublina was in a logged turn, unless she was just herself."""
    pid = item.get("persona")
    if not pid or pid == "bublina":
        return ""
    persona = assistant.personas.get(str(pid))
    name = f"{persona.icon} {persona.title.get('en', pid)}" if persona else str(pid)
    level = item.get("level")
    level_title = next((lv.title for lv in persona.levels if lv.id == level), level) \
        if persona and level else level
    return (f'<br><span class="muted">{html.escape(name)}'
            f'{" · " + html.escape(str(level_title)) if level_title else ""}</span>')


def _log_page(day: str, entries: list[dict], days: list[str], assistant: Assistant,
              settings: Settings) -> str:
    e = html.escape
    options = "".join(
        f'<option value="{e(d)}"{" selected" if d == day else ""}>{e(d)}</option>'
        for d in (days if day in days else [day, *days])
    )
    rows = []
    for item in entries:
        filtered = item.get("filtered")
        emotion = item.get("emotion")
        mood = f' <span class="muted">({e(str(emotion))})</span>' if emotion else ""
        timings = item.get("timings_ms") or {}
        tools_html = "".join(
            f'<br><span class="muted">🔧 {e(str(c.get("name")))}('
            f'{e(", ".join(f"{k}={v!r}" for k, v in (c.get("input") or {}).items()))})'
            f' → {e(str(c.get("result")))}</span>{_picture_html(c.get("picture"))}'
            for c in item.get("tools") or [] if isinstance(c, dict)
        )
        tools_html += "".join(
            f'<br><span class="muted">✏️ {e(str(c.get("wrong")))} → {e(str(c.get("right")))}'
            f'{" (" + e(str(c["note"])) + ")" if c.get("note") else ""}</span>'
            for c in item.get("corrections") or [] if isinstance(c, dict)
        )
        rows.append(
            f'<tr class="{"f" if filtered else ""}">'
            f'<td>{e(str(item.get("timestamp", ""))[11:19])}</td>'
            f'<td>{e(str(item.get("input_mode", "")))} → {e(str(item.get("reply_mode", "")))}'
            f'{_persona_html(item, assistant)}</td>'
            f'<td>{e(str(item.get("child") or ""))}</td>'
            f'<td>{e(str(item.get("reply") or ""))}{mood}{tools_html}</td>'
            f'<td>{e(str(filtered or ""))}</td>'
            f'<td class="muted">{e(" ".join(f"{k}:{v}" for k, v in timings.items()))}</td></tr>'
        )
    table = ("<table><tr><th>Time</th><th>Mode</th><th>Child</th><th>Reply</th>"
             "<th>Filtered</th><th>ms</th></tr>" + "".join(rows) + "</table>"
             if rows else "<p>No conversations on this day.</p>")
    today = assistant.turn_log.today()
    used = assistant.limiter.used(today)
    return _page(f"{settings.assistant_name} – log {day}", f"""
<h1>{e(settings.assistant_name)} – conversation log</h1>
<form method="get" action="/parent" style="display:inline">
 <select name="day" onchange="this.form.submit()">{options}</select></form>
<a href="/parent/api" style="margin-left:1rem">Under the hood: see the real API calls →</a>
<form method="post" action="/parent/logout" style="display:inline;float:right">
 <button>Log out</button></form>
<p class="muted">Turns used today: {used} / {settings.max_turns_per_day or "∞"}.
 {len(entries)} entries on {e(day)}.</p>
{_stats_html(entries, settings)}
{table}""")


def day_stats(entries: list[dict], settings: Settings) -> dict:
    """Numbers for the summary box on the parent page."""
    turns = [x for x in entries if x.get("input_mode") not in ("read_aloud", "memory")]
    filtered = Counter(str(x.get("filtered")) for x in turns if x.get("filtered"))
    tools = Counter(str(c.get("name")) for x in turns for c in x.get("tools") or []
                    if isinstance(c, dict))
    tokens = Counter()
    for x in entries:
        for k, v in (x.get("usage") or {}).items():
            if isinstance(v, int):
                tokens[k] += v
    tts_chars = sum(int(x.get("tts_chars") or 0) for x in entries)
    claude_cost = (tokens["input_tokens"] * settings.claude_price_input
                   + tokens["output_tokens"] * settings.claude_price_output
                   + tokens["cache_read_input_tokens"] * settings.claude_price_input * 0.1
                   + tokens["cache_creation_input_tokens"] * settings.claude_price_input * 1.25
                   ) / 1_000_000
    return {
        "turns": len(turns),
        "voice": sum(1 for x in turns if x.get("input_mode") == "voice"),
        "counted": sum(1 for x in turns if x.get("counted")),
        "filtered": dict(filtered),
        "tools": dict(tools.most_common()),
        "tokens": dict(tokens),
        "claude_cost": claude_cost,
        "tts_chars": tts_chars,
        "tts_cost": tts_chars / 1000 * settings.tts_price_per_1k_chars,
        "read_aloud": sum(1 for x in entries if x.get("input_mode") == "read_aloud"),
        "memory": sum(1 for x in entries if x.get("input_mode") == "memory"),
    }


def _stats_html(entries: list[dict], settings: Settings) -> str:
    if not entries:
        return ""
    e = html.escape
    st = day_stats(entries, settings)
    names = {"input": "blocked question", "output": "blocked reply", "refusal": "Claude declined",
             "limit": "over the limit", "error": "error"}
    filtered = ", ".join(f"{n} {names.get(k, k)}" for k, n in st["filtered"].items()) or "none"
    tools = ", ".join(f"{e(k)} {n}×" for k, n in st["tools"].items()) or "none"
    t = st["tokens"]
    cache_read = t.get("cache_read_input_tokens", 0)
    all_in = t.get("input_tokens", 0) + cache_read + t.get("cache_creation_input_tokens", 0)
    cache = f" ({cache_read * 100 // all_in}% read from the prompt cache)" if all_in else ""
    tts = f"{st['tts_chars']:,} characters"
    if settings.tts_price_per_1k_chars:
        tts += f" ≈ ${st['tts_cost']:.3f}"
    elif st["tts_chars"]:
        tts += ' <span class="muted">(set TTS_PRICE_PER_1K_CHARS for a price)</span>'
    return f"""<div class="stats">
 <b>{st["turns"]}</b> turns ({st["voice"]} asked by voice, {st["counted"]} counted toward the limit)
 · filtered: {filtered}{f' · read aloud: {st["read_aloud"]}' if st["read_aloud"] else ""}{f' · memory notes: {st["memory"]}' if st["memory"] else ""}<br>
 Tools: {tools}<br>
 Claude: {all_in:,} tokens in{cache}, {t.get("output_tokens", 0):,} out ≈ <b>${st["claude_cost"]:.4f}</b>
 · Speech: {tts}
</div>"""


app = create_app()
