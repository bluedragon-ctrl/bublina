from types import SimpleNamespace

import anthropic
import httpx
import pytest
import respx

from app import pipeline
from app.config import Settings


def _msg(*blocks, stop="end_turn"):
    return SimpleNamespace(content=list(blocks), stop_reason=stop, stop_details=None)


def _text(t):
    return SimpleNamespace(type="text", text=t)


class FakeClient:
    def __init__(self, response=None, error=None):
        self.kwargs = None
        self._response, self._error = response, error
        self.messages = self

    def create(self, **kwargs):
        self.kwargs = kwargs
        if self._error:
            raise self._error
        return self._response


@pytest.fixture
def s(tmp_path):
    return Settings(anthropic_api_key="k", elevenlabs_api_key="e", elevenlabs_voice_id="v",
                    assistant_name="Bublina", max_reply_tokens=300)


# ------------------------------------------------------------------ think


def test_think_sends_history_prompt_and_low_latency_settings(s):
    client = FakeClient(_msg(_text("Ahoj!")))
    history = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}]
    assert pipeline.think(history, "Kdo jsi?", settings=s, client=client) == "Ahoj!"
    kw = client.kwargs
    assert kw["model"] == "claude-haiku-5-5"
    assert kw["max_tokens"] == 300
    assert kw["messages"][-1] == {"role": "user", "content": "Kdo jsi?"}
    assert kw["messages"][:2] == history
    assert kw["thinking"] == {"type": "disabled"}
    assert kw["output_config"] == {"effort": "low"}
    assert "temperature" not in kw
    assert kw["system"].startswith("You are Bublina,")
    assert "{ASSISTANT_NAME}" not in kw["system"]
    assert len(history) == 2  # not mutated


def test_think_reads_text_blocks_by_type(s):
    thinking = SimpleNamespace(type="thinking", thinking="", signature="x")
    client = FakeClient(_msg(thinking, _text("Jedna. "), _text("Dvě.")))
    assert pipeline.think([], "x", settings=s, client=client) == "Jedna. Dvě."


def test_think_trims_cut_off_sentence(s):
    client = FakeClient(_msg(_text("Slon je velký. Má dlouhý cho"), stop="max_tokens"))
    assert pipeline.think([], "x", settings=s, client=client) == "Slon je velký."


def test_think_refusal_raises(s):
    with pytest.raises(pipeline.ClaudeRefused):
        pipeline.think([], "x", settings=s, client=FakeClient(_msg(stop="refusal")))


def test_think_empty_reply_raises(s):
    with pytest.raises(pipeline.PipelineError):
        pipeline.think([], "x", settings=s, client=FakeClient(_msg()))


def test_think_api_errors_become_pipeline_errors(s):
    req = httpx2_request()
    err = anthropic.APIConnectionError(request=req)
    with pytest.raises(pipeline.PipelineError):
        pipeline.think([], "x", settings=s, client=FakeClient(error=err))


def test_think_without_key_raises(s):
    import dataclasses
    with pytest.raises(pipeline.PipelineError):
        pipeline.think([], "x", settings=dataclasses.replace(s, anthropic_api_key=""))


def httpx2_request():
    import httpx2
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


# ------------------------------------------------------------------ ElevenLabs


@respx.mock
def test_transcribe_posts_model_language_and_secondary_language(s):
    route = respx.post("https://api.elevenlabs.io/v1/speech-to-text").mock(
        return_value=httpx.Response(200, json={"text": " Ahoj ", "language_code": "ces"})
    )
    result = pipeline.transcribe_full(b"audio", filename="a.webm", content_type="audio/webm", settings=s)
    assert result.text == "Ahoj"
    assert result.language == "cs"
    req = route.calls.last.request
    assert req.headers["xi-api-key"] == "e"
    body = req.content.decode("latin-1")
    for expected in ['name="model_id"', "scribe_v3", 'name="language_code"', 'name="secondary_language_codes"',
                     'name="file"; filename="a.webm"']:
        assert expected in body


@respx.mock
def test_transcribe_returns_plain_text(s):
    respx.post("https://api.elevenlabs.io/v1/speech-to-text").mock(
        return_value=httpx.Response(200, json={"text": "Hello", "language_code": "eng"})
    )
    assert pipeline.transcribe(b"a", settings=s) == "Hello"


@respx.mock
def test_transcribe_http_error(s):
    respx.post("https://api.elevenlabs.io/v1/speech-to-text").mock(return_value=httpx.Response(401, text="bad key"))
    with pytest.raises(pipeline.PipelineError):
        pipeline.transcribe(b"a", settings=s)


@respx.mock
def test_speak_calls_tts_with_model_and_format(s):
    route = respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(
        return_value=httpx.Response(200, content=b"MP3")
    )
    assert pipeline.speak("Ahoj", language="cs", settings=s) == b"MP3"
    req = route.calls.last.request
    assert req.url.params["output_format"] == pipeline.TTS_OUTPUT_FORMAT
    assert b'"model_id":"eleven_flash_v2_5"' in req.content.replace(b" ", b"")
    assert b'"language_code":"cs"' in req.content.replace(b" ", b"")


@respx.mock
def test_speak_network_error(s):
    respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(pipeline.PipelineError):
        pipeline.speak("Ahoj", settings=s)


def test_language_helpers():
    assert pipeline.normalize_language("eng") == "en"
    assert pipeline.normalize_language("ces") == "cs"
    assert pipeline.normalize_language("deu") is None
    assert pipeline.guess_language("Why is the sky blue?", "cs") == "en"
    assert pipeline.guess_language("Proč je nebe modré?", "cs") == "cs"
    assert pipeline.guess_language("Ahoj", "cs") == "cs"


# ------------------------------------------------------------------ emotions


@pytest.mark.parametrize("raw, emotion, text", [
    ("[happy] Ahoj!", "happy", "Ahoj!"),
    ("  [Excited]Wow, to je super!", "excited", "Wow, to je super!"),
    ("[ caring ] To mě mrzí.", "caring", "To mě mrzí."),
    ("Bez značky.", "neutral", "Bez značky."),
    ("[angry] Neznámá značka.", "neutral", "Neznámá značka."),
    ("[silly] Ha! [happy] Hádanka.", "silly", "Ha! Hádanka."),
])
def test_split_emotion(raw, emotion, text):
    assert pipeline.split_emotion(raw) == (emotion, text)


def test_think_full_returns_emotion_and_raw(s):
    client = FakeClient(_msg(_text("[curious] Víš, proč je nebe modré?")))
    reply = pipeline.think_full([], "x", settings=s, client=client)
    assert reply.emotion == "curious"
    assert reply.text == "Víš, proč je nebe modré?"
    assert reply.raw == "[curious] Víš, proč je nebe modré?"
    assert pipeline.think([], "x", settings=s, client=client) == "Víš, proč je nebe modré?"


def test_think_trims_cut_off_sentence_after_tag(s):
    client = FakeClient(_msg(_text("[excited] Slon je velký. Má dlouhý cho"), stop="max_tokens"))
    reply = pipeline.think_full([], "x", settings=s, client=client)
    assert (reply.emotion, reply.text) == ("excited", "Slon je velký.")


def test_think_tag_only_reply_raises(s):
    with pytest.raises(pipeline.PipelineError):
        pipeline.think([], "x", settings=s, client=FakeClient(_msg(_text("[happy]"))))


def test_system_prompt_lists_every_emotion(s):
    prompt = pipeline._system_prompt(s)
    for emotion in pipeline.EMOTIONS:
        assert f"[{emotion}]" in prompt
