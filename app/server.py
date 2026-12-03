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
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .assistant import LINE_EMOTIONS, Assistant, TurnResult
from .config import ROOT, Settings
from .sky import sky_state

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
        body["tools"] = [{k: call.get(k) for k in ("name", "input", "result", "ok")}
                         for call in result.tools]
    if result.audio:
        body["audio_base64"] = base64.b64encode(result.audio).decode("ascii")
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
            result = assistant.handle_text(sid, body.text, speak=speak, input_mode="text")
        except Exception:
            log.exception("chat turn failed")
            return friendly_error(speak=speak)
        return _result_json(result)

    @app.post("/api/voice")
    def api_voice(
        request: Request,
        response: Response,
        audio: UploadFile = File(...),
        speak: bool = Form(True),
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
            )
        except Exception:
            log.exception("voice turn failed")
            return friendly_error(speak=speak)
        return _result_json(result)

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
 .muted{{color:#777;font-size:.85em}} input,button,select{{font-size:1rem;padding:.4rem}}
</style></head><body>{body}</body></html>"""


def _login_page(error: bool = False) -> str:
    msg = '<p style="color:#c00">Wrong PIN.</p>' if error else ""
    return _page("Parent login", f"""<h1>Parent page</h1>{msg}
<form method="post" action="/parent/login">
 <input type="password" name="pin" inputmode="numeric" autocomplete="current-password"
  placeholder="PIN" autofocus> <button>Open</button></form>""")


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
            f' → {e(str(c.get("result")))}</span>'
            for c in item.get("tools") or [] if isinstance(c, dict)
        )
        rows.append(
            f'<tr class="{"f" if filtered else ""}">'
            f'<td>{e(str(item.get("timestamp", ""))[11:19])}</td>'
            f'<td>{e(str(item.get("input_mode", "")))} → {e(str(item.get("reply_mode", "")))}</td>'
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
<form method="post" action="/parent/logout" style="display:inline;float:right">
 <button>Log out</button></form>
<p class="muted">Turns used today: {used} / {settings.max_turns_per_day or "∞"}.
 {len(entries)} entries on {e(day)}.</p>
{table}""")


app = create_app()
