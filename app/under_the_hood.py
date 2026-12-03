"""The "Under the hood" parent page: the real API requests and responses of the
newest turns, with short plain-language notes, for showing adults how a chatbot works.
"""
from __future__ import annotations

import html
import json
import re
from http import HTTPStatus
from urllib.parse import urlsplit

from .config import Settings

e = html.escape

STYLE = """<style>
 .intro{background:#f4f4f8;border-radius:8px;padding:.6rem 1.2rem;line-height:1.5}
 .intro li{margin:.3rem 0}
 details.turn{border:1px solid #ddd;border-radius:8px;margin:.8rem 0;padding:.4rem .8rem}
 details.turn>summary{cursor:pointer;font-weight:600;padding:.3rem 0}
 .call{border-left:4px solid #6b6bd6;margin:1rem 0;padding:.2rem 0 .2rem .8rem}
 .call.eleven{border-color:#2a9d8f} .call.err{border-color:#c00}
 .call h3{font-size:1rem;margin:.3rem 0}
 .note{background:#fff8d6;border-radius:6px;padding:.5rem .8rem;margin:.8rem 0}
 .why{margin:.3rem 0;color:#333}
 .pair{display:grid;grid-template-columns:1fr 1fr;gap:.8rem}
 @media (max-width:900px){.pair{grid-template-columns:1fr}}
 .pair h4{margin:.4rem 0 .2rem;font-size:.9rem;color:#555}
 pre.http{background:#1e1e2e;color:#e4e4ef;border-radius:6px;padding:.7rem;margin:0;
  font-size:.8rem;line-height:1.35;white-space:pre-wrap;word-break:break-word;
  max-height:34rem;overflow:auto}
 pre.http .start{color:#ffd479;font-weight:600} pre.http .hd{color:#9ecbff}
 pre.http .k{color:#c3a6ff} pre.http .k.hot{color:#1e1e2e;background:#ffd479;
  border-radius:3px;padding:0 2px} pre.http .s{color:#a8e6a3}
 .chip{display:inline-block;background:#eef;border-radius:10px;padding:0 .5rem;
  font-size:.8rem;margin-left:.3rem;font-weight:400}
</style>"""

# Keys worth pointing at when explaining a Claude call.
HOT_KEYS = {"system", "messages", "tools", "content", "stop_reason", "usage", "tool_use",
            "tool_result", "role", "text", "model"}

STOP_REASONS = {
    "end_turn": "Claude finished its answer.",
    "tool_use": ("Claude has not answered yet. It asks Bublina's server to run a tool "
                 "(<code>tool_use</code>) and waits for the result."),
    "max_tokens": "The answer reached the length limit (<code>max_tokens</code>) and was cut.",
    "refusal": "Claude declined to answer.",
}

MODES = {"text": "typed question", "voice": "spoken question", "read_aloud": "read-aloud button",
         "memory": "memory notes (older turns shortened)",
         "game": "word game result (sent by the game window)"}

NO_CALLS = {
    "input": "The word filter on Bublina's server blocked the question, so nothing was "
             "sent to any API. Bublina answered with a fixed line.",
    "limit": "The daily limit was reached, so nothing was sent to any API.",
    "empty": "Nothing was heard or typed, so nothing was sent to Claude.",
}


def render(items: list[dict], settings: Settings, enabled: bool) -> str:
    name = e(settings.assistant_name)
    head = f"""{STYLE}
<h1>{name} – under the hood</h1>
<p><a href="/parent">← Conversation log</a> · <a href="/parent/api">↻ Refresh</a></p>
{_intro(name)}"""
    if not enabled:
        return head + "<p>Turned off. Set <code>API_TRACE_TURNS</code> above 0 in "\
                      "<code>.env</code> and restart the server.</p>"
    if not items:
        return head + (f"<p>No turns yet since the server started. Ask {name} something, "
                       "then refresh this page.</p>")
    turns = "".join(_turn(item, i == 0) for i, item in enumerate(items))
    return head + (f'<p class="muted">The newest {settings.api_trace_turns} turns are kept in '
                   "memory only, newest first. They are gone after a restart.</p>") + turns


def _intro(name: str) -> str:
    return f"""<div class="intro"><p><b>How a chatbot works</b>, shown with real data.
Each turn below lists every message {name}'s server sent over the internet
(<b>request</b>) and what came back (<b>response</b>), exactly as they were sent,
as <a href="https://en.wikipedia.org/wiki/JSON">JSON</a> text.</p><ul>
<li><b>The AI model has no memory.</b> Every request to Claude carries everything again:
the instructions (<code>system</code>), the tools it may ask for (<code>tools</code>) and the
whole conversation so far (<code>messages</code>). Open two turns and watch
<code>messages</code> grow.</li>
<li><b>The answer</b> is in <code>content</code>. <code>stop_reason</code> says why Claude
stopped, and <code>usage</code> counts the <i>tokens</i> (pieces of words) it read and wrote:
that is what is paid for.</li>
<li><b>Tools:</b> the model cannot calculate, look things up or check the weather by itself.
It replies with a <code>tool_use</code> request; {name}'s server runs the tool and sends a
second request that contains the <code>tool_result</code>.</li>
<li><b>Voice</b> is two separate services (ElevenLabs): speech-to-text before Claude and
text-to-speech after it. Claude only ever sees text.</li>
<li>The secret key that pays for all this travels in the request <i>headers</i>. It is hidden
here and never leaves the server.</li>
</ul></div>"""


def _turn(item: dict, open_: bool) -> str:
    calls = item.get("calls") or []
    real = [c for c in calls if c.get("kind") == "call"]
    claude = sum(1 for c in real if "anthropic" in c.get("url", ""))
    child = item.get("child")
    what = f"“{e(_clip(child, 70))}”" if child else e(MODES.get(item.get("mode"), ""))
    chips = f'<span class="chip">{len(real)} API call{"" if len(real) == 1 else "s"}</span>'
    if claude:
        chips += f'<span class="chip">Claude ×{claude}</span>'
    if item.get("filtered"):
        chips += f'<span class="chip">filtered: {e(str(item["filtered"]))}</span>'
    body = []
    if item.get("mode") in MODES and child:
        body.append(f'<p class="muted">{e(MODES[item["mode"]])}</p>')
    number = 0
    for call in calls:
        if call.get("kind") == "call":
            number += 1
            body.append(_call(call, number))
        else:
            body.append(_note(call))
    if not real:
        body.append(f'<div class="note">{NO_CALLS.get(item.get("filtered"), "No API call was needed.")}</div>')
    if item.get("reply"):
        body.append(f'<p><b>Shown to the child:</b> {e(item["reply"])}</p>')
    return (f'<details class="turn"{" open" if open_ else ""}><summary>'
            f'{e(str(item.get("time", ""))[11:19])} · {what}{chips}</summary>'
            + "".join(body) + "</details>")


def _call(call: dict, number: int) -> str:
    url = call.get("url", "")
    status = call.get("status")
    eleven = "elevenlabs" in url
    cls = "call" + (" eleven" if eleven else "") + (" err" if call.get("error") else "")
    status_text = (f"{status} {_reason(status)}" if status else "no answer")
    title = (f'{number}. {e(call.get("service", ""))} · <code>{e(call.get("method", ""))} '
             f'{e(urlsplit(url).path)}</code> · {e(status_text)} · {call.get("ms", 0)} ms')
    why = "".join(f'<p class="why">{line}</p>' for line in _explain(call))
    return f"""<div class="{cls}"><h3>{title}</h3>{why}<div class="pair">
<div><h4>Request – sent by Bublina's server</h4>{_request_pre(call)}</div>
<div><h4>Response – what came back</h4>{_response_pre(call)}</div></div></div>"""


def _explain(call: dict) -> list[str]:
    url, body, resp = call.get("url", ""), call.get("body"), call.get("response")
    out: list[str] = []
    if call.get("error"):
        out.append(f"<b>This call failed:</b> {e(str(call['error']))}")
    if "speech-to-text" in url:
        out.append("The child's recording goes to a speech-to-text service. Only the written "
                   "words (<code>text</code>) from the answer are passed on to Claude. The "
                   "recording is sent as a file upload (a form, not JSON); its fields are "
                   "listed below, the audio itself is left out.")
    elif "text-to-speech" in url:
        out.append("The finished answer goes to a text-to-speech service with the chosen "
                   "voice. An mp3 file comes back and plays in the browser.")
    elif isinstance(body, dict) and "messages" in body:
        msgs = body.get("messages") or []
        system = body.get("system")
        chars = (sum(len(b.get("text", "")) for b in system if isinstance(b, dict))
                 if isinstance(system, list) else len(system or ""))
        tools = len(body.get("tools") or [])
        line = (f"Sends the instructions ({chars:,} characters)"
                + (f", the descriptions of {tools} tools" if tools else "")
                + f" and the conversation: <b>{len(msgs)} message"
                + ("" if len(msgs) == 1 else "s") + "</b>.")
        if len(msgs) > 1:
            line += (" The earlier messages are sent again because the model remembers "
                     "nothing between requests.")
        out.append(line)
        if isinstance(resp, dict):
            reason = resp.get("stop_reason")
            if reason in STOP_REASONS:
                out.append(f"<code>stop_reason: {e(reason)}</code> – {STOP_REASONS[reason]}")
            usage = resp.get("usage") or {}
            if usage:
                cached = int(usage.get("cache_read_input_tokens") or 0)
                read = (int(usage.get("input_tokens") or 0) + cached
                        + int(usage.get("cache_creation_input_tokens") or 0))
                note = f" ({cached:,} of them from the prompt cache, 10× cheaper)" if cached else ""
                out.append(f"Tokens: {read:,} read{note}, "
                           f"{int(usage.get('output_tokens') or 0):,} written.")
    return out


def _note(note: dict) -> str:
    what = note.get("what")
    if what == "tool":
        args = ", ".join(f"{k}={v!r}" for k, v in (note.get("input") or {}).items())
        return (f'<div class="note">🔧 <b>Bublina\'s server ran the tool</b> '
                f'<code>{e(str(note.get("name")))}({e(args)})</code> → '
                f'<code>{e(_clip(str(note.get("result")), 300))}</code> '
                f'({note.get("ms", 0)} ms). This runs on our own computer, not at the AI '
                "company. The result goes back to Claude in the next request.</div>")
    if what == "cached_speech":
        return ('<div class="note">🔊 This exact answer was spoken before, so its audio came '
                "from the cache on the server: no text-to-speech call, no cost.</div>")
    if what == "cached_line":
        return ('<div class="note">🔊 A fixed line (not written by the AI); its audio came from '
                "the cache on the server.</div>")
    return f'<div class="note">{e(str(what))}</div>'


def _request_pre(call: dict) -> str:
    parts = urlsplit(call.get("url", ""))
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    lines = [f'<span class="start">{e(call.get("method", ""))} {e(target)} HTTP/1.1</span>',
             _header("host", parts.netloc)]
    lines += [_header(k, v) for k, v in (call.get("headers") or {}).items()]
    return _pre(lines, call.get("body"))


def _response_pre(call: dict) -> str:
    status = call.get("status")
    if not status:
        return _pre(['<span class="start">(no response: the connection failed)</span>'], None)
    lines = [f'<span class="start">HTTP/1.1 {status} {e(_reason(status))}</span>']
    headers = call.get("response_headers") or {}
    if not headers and isinstance(call.get("response"), dict):
        headers = {"content-type": "application/json"}
    lines += [_header(k, v) for k, v in headers.items() if v]
    return _pre(lines, call.get("response"))


def _header(name: str, value) -> str:
    return f'<span class="hd">{e(name)}:</span> {e(str(value))}'


def _pre(lines: list[str], body) -> str:
    text = "\n".join(lines)
    if body is not None:
        if isinstance(body, (dict, list)):
            text += "\n\n" + _json_html(body)
        else:
            text += "\n\n" + e(str(body))
    return f'<pre class="http">{text}</pre>'


_KEY = re.compile(r'^(\s*)(&quot;(.*?)&quot;)(:)', re.M)
_STRING = re.compile(r'(:\s|^\s*)(&quot;.*&quot;)(,?)$', re.M)


def _json_html(value) -> str:
    """Pretty JSON with keys and strings coloured (input is escaped first)."""
    text = e(json.dumps(value, indent=2, ensure_ascii=False))

    def key(m: re.Match) -> str:
        hot = " hot" if m.group(3) in HOT_KEYS else ""
        return f'{m.group(1)}<span class="k{hot}">{m.group(2)}</span>{m.group(4)}'

    text = _KEY.sub(key, text)  # keys first: their lines then no longer start with a quote
    return _STRING.sub(r'\1<span class="s">\2</span>\3', text)


def _reason(status) -> str:
    try:
        return HTTPStatus(int(status)).phrase
    except (TypeError, ValueError):
        return ""


def _clip(text: str, n: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"
