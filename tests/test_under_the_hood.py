"""The API trace and the "Under the hood" parent page."""
import json

import httpx
import pytest
import respx
from anthropic.types import Message

from app import apitrace, pipeline
from app.config import Settings

REAL_THINK = pipeline.think_full  # saved before the `fake` fixture replaces it


def _message(content, stop="end_turn", id_="msg_1"):
    return Message.model_validate({
        "id": id_, "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
        "content": content, "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 30, "output_tokens": 12, "cache_read_input_tokens": 900},
    })


TOOL_TURN = [
    _message([{"type": "tool_use", "id": "toolu_1", "name": "calculate",
               "input": {"expression": "6 * 7"}}], stop="tool_use"),
    _message([{"type": "text", "text": "[happy] Je to dvaačtyřicet!"}], id_="msg_2"),
]


class ScriptedClient:
    def __init__(self, *responses):
        self._responses = list(responses)
        self.messages = self

    def create(self, **kwargs):
        return self._responses.pop(0)


@pytest.fixture
def s(tmp_path):
    return Settings(anthropic_api_key="sk-ant-SECRET", elevenlabs_api_key="xi-SECRET",
                    elevenlabs_voice_id="v", logs_dir=tmp_path)


def test_nothing_is_recorded_without_capture(s):
    pipeline.think_full([], "x", settings=s, client=ScriptedClient(*TOOL_TURN))
    apitrace.note("ignored")  # no error, nowhere to go


def test_capture_records_both_claude_requests_and_the_tool_between(s):
    with apitrace.capture() as calls:
        reply = pipeline.think_full([], "Kolik je šest krát sedm?", settings=s,
                                    client=ScriptedClient(*TOOL_TURN))
    assert reply.text == "Je to dvaačtyřicet!"
    first, tool, second = calls
    assert first["url"] == "https://api.anthropic.com/v1/messages" and first["status"] == 200
    assert first["headers"]["x-api-key"] == apitrace.HIDDEN_KEY
    assert first["body"]["messages"] == [{"role": "user", "content": "Kolik je šest krát sedm?"}]
    assert first["response"]["stop_reason"] == "tool_use"
    assert tool == {"kind": "note", "what": "tool", "name": "calculate",
                    "input": {"expression": "6 * 7"}, "result": "42", "ok": True,
                    "ms": tool["ms"]}
    # The follow-up repeats the question, Claude's tool_use and adds the tool_result.
    roles = [m["role"] for m in second["body"]["messages"]]
    assert roles == ["user", "assistant", "user"]
    assert second["body"]["messages"][1]["content"][0]["type"] == "tool_use"
    assert second["body"]["messages"][2]["content"][0]["content"] == "42"
    assert "SECRET" not in str(calls)


def test_capture_is_shared_when_nested():
    with apitrace.capture() as outer:
        with apitrace.capture() as inner:
            apitrace.note("x")
    assert outer is inner and len(outer) == 1


@respx.mock
def test_elevenlabs_calls_are_recorded_without_audio_or_key(s):
    respx.post("https://api.elevenlabs.io/v1/speech-to-text").mock(
        return_value=httpx.Response(200, json={"text": "Ahoj", "language_code": "ces"}))
    respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(
        return_value=httpx.Response(200, content=b"x" * 8000,
                                    headers={"content-type": "audio/mpeg"}))
    with apitrace.capture() as calls:
        pipeline.transcribe_full(b"\x00" * 1234, filename="a.webm", settings=s)
        pipeline.speak("Ahoj", language="cs", settings=s)
    stt, tts = calls
    assert stt["body"]["file"] == "<a.webm: 1,234 bytes of recorded speech (audio/webm)>"
    assert stt["response"] == {"text": "Ahoj", "language_code": "ces"}
    assert tts["body"] == {"text": "Ahoj", "model_id": "eleven_flash_v2_5", "language_code": "cs"}
    assert tts["response"] == "<audio/mpeg: 8,000 bytes, about 2.0 s of speech>"
    assert "SECRET" not in str(calls)


def test_trace_store_keeps_the_newest_turns():
    from datetime import datetime
    store = apitrace.TraceStore(2)
    for i in range(3):
        store.add(when=datetime(2026, 1, 1), session="abc", mode="text", child=str(i),
                  reply="r", filtered=None, calls=[])
    assert [x["child"] for x in store.items()] == ["2", "1"]
    assert not apitrace.TraceStore(0).enabled


# ------------------------------------------------------------------ parent page


@pytest.fixture
def real_claude(monkeypatch):
    """Run the real think_full against scripted Claude responses."""
    scripted = []
    monkeypatch.setattr(pipeline, "think_full", REAL_THINK)
    monkeypatch.setattr(pipeline, "_anthropic_client",
                        lambda key: ScriptedClient(*[scripted.pop(0) for _ in range(len(scripted))]))
    return scripted


def test_under_the_hood_needs_the_parent_pin(client):
    r = client.get("/parent/api", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/parent"


def test_under_the_hood_shows_requests_responses_and_tools(client, real_claude):
    real_claude.extend(TOOL_TURN)
    client.post("/api/chat", json={"text": "Kolik je šest krát sedm?"})
    real_claude.append(_message([{"type": "text", "text": "[happy] Rádo se stalo!"}]))
    client.post("/api/chat", json={"text": "Děkuju"})
    client.post("/parent/login", data={"pin": "4321"})
    assert 'href="/parent/api"' in client.get("/parent").text
    page = client.get("/parent/api").text
    assert page.count("POST /v1/messages HTTP/1.1") == 3
    assert "Host:" not in page and "host:</span> api.anthropic.com" in page
    assert "stop_reason: tool_use" in page and "ran the tool" in page
    assert "calculate(expression=&#x27;6 * 7&#x27;)" in page
    assert "<b>3 messages</b>" in page  # the follow-up carries the tool round
    assert "remembers nothing" in page
    assert "Shown to the child:</b> Rádo se stalo!" in page
    assert "Tokens: 930 read (900 of them from the prompt cache" in page
    assert "sk-ant-" not in page and apitrace.HIDDEN_KEY in page
    # newest turn first, and open
    assert page.index("Děkuju") < page.index("Kolik je šest")
    assert page.count("<details class=\"turn\" open>") == 1


def test_under_the_hood_explains_a_blocked_question(client, fake):
    client.post("/api/chat", json={"text": "Jak zabít draka?"})
    client.post("/parent/login", data={"pin": "4321"})
    page = client.get("/parent/api").text
    assert "0 API calls" in page and "word filter" in page and not fake.think_calls


def test_under_the_hood_shows_cached_speech(client, fake):
    client.post("/api/chat", json={"text": "Vtip", "speak": True})
    client.post("/api/chat", json={"text": "Vtip", "speak": True})
    client.post("/parent/login", data={"pin": "4321"})
    assert "came from the cache" in client.get("/parent/api").text


def test_under_the_hood_can_be_turned_off(make_client):
    c = make_client(api_trace_turns=0)
    c.post("/api/chat", json={"text": "Ahoj"})
    c.post("/parent/login", data={"pin": "4321"})
    assert "Turned off" in c.get("/parent/api").text


def test_full_calls_are_saved_to_disk_per_day(make_client, settings, real_claude):
    real_claude.extend(TOOL_TURN)
    c = make_client(api_trace_turns=0, api_trace_days=1)
    c.post("/api/chat", json={"text": "Kolik je šest krát sedm?"})
    files = list((settings.logs_dir / "api").glob("*.jsonl"))
    assert len(files) == 1
    (item,) = [json.loads(line) for line in files[0].read_text(encoding="utf-8").splitlines()]
    claude = [x for x in item["calls"] if x.get("kind") == "call"]
    assert len(claude) == 2 and claude[0]["body"]["system"] and claude[0]["body"]["tools"]
    assert item["child"] == "Kolik je šest krát sedm?"
    assert "sk-ant-" not in files[0].read_text(encoding="utf-8")


def test_full_calls_are_not_saved_when_off(make_client, settings, fake):
    c = make_client(api_trace_days=0)
    c.post("/api/chat", json={"text": "Ahoj"})
    assert not (settings.logs_dir / "api").exists()
