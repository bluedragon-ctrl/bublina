import dataclasses
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import pipeline
from app.config import PROMPTS_DIR, Settings
from app.server import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        anthropic_api_key="test-anthropic",
        elevenlabs_api_key="test-eleven",
        elevenlabs_voice_id="voice123",
        parent_pin="4321",
        max_turns_per_day=5,
        max_history_turns=2,
        timezone="Europe/Prague",
        logs_dir=tmp_path / "logs",
        cache_dir=tmp_path / "cache",
        prompts_dir=PROMPTS_DIR,
    )


class FakeAPIs:
    """Records calls and stands in for ElevenLabs and Claude."""

    def __init__(self):
        self.think_calls = []
        self.speak_calls = []
        self.transcribe_calls = 0
        self.reply = "Pavouk má osm nohou. Chceš hádanku?"
        self.heard = pipeline.Transcription("Kolik nohou má pavouk?", "cs")
        self.fail_think = None
        self.fail_speak = False
        self.fail_stt = False
        self.tools = []  # ToolCall objects Claude "used"
        self.usage = {}  # token counts Claude "reported"
        self.summaries = []  # (old notes, folded messages) per summarize() call
        self.fail_summary = None
        self.summary_text = "- Child is called Ema and likes cats."
        self.summary_seen = []  # notes passed to each think_full call
        self.games_seen = []  # word game slots passed to each think_full call
        self.choices_seen = []  # persona choices passed to each think_full call
        self.canvases_seen = []  # picture canvases passed to each think_full call
        self.on_think = None  # called with the canvas, e.g. to draw on it like a tool would
        self.speak_voices = []  # (voice_id, speed) per speak() call
        self.stt_languages = []  # languages passed to each transcribe_full call

    def think_full(self, history, text, summary="", settings=None, client=None, game=None,
                   choice=None, canvas=None):
        self.think_calls.append((list(history), text))
        self.choices_seen.append(choice)
        self.canvases_seen.append(canvas)
        if self.on_think:
            self.on_think(canvas)
        self.games_seen.append(game)
        self.summary_seen.append(summary)
        if self.fail_think:
            raise self.fail_think
        body, corrections = pipeline.split_corrections(self.reply)
        emotion, clean = pipeline.split_emotion(body)
        return pipeline.Reply(text=clean, emotion=emotion, raw=self.reply, tools=list(self.tools),
                               usage=dict(self.usage), corrections=corrections)

    def summarize(self, summary, messages, settings=None, client=None):
        self.summaries.append((summary, list(messages)))
        if self.fail_summary:
            raise self.fail_summary
        return self.summary_text, {"input_tokens": 100, "output_tokens": 20}

    def speak(self, text, language=None, settings=None, voice_id=None, speed=1.0):
        self.speak_calls.append((text, language))
        self.speak_voices.append((voice_id, speed))
        if self.fail_speak:
            raise pipeline.PipelineError("tts down")
        return b"ID3-fake-mp3"

    def transcribe_full(self, audio, **kwargs):
        self.transcribe_calls += 1
        self.stt_languages.append(kwargs.get("languages"))
        if self.fail_stt:
            raise pipeline.PipelineError("stt down")
        return self.heard


@pytest.fixture
def fake(monkeypatch) -> FakeAPIs:
    f = FakeAPIs()
    monkeypatch.setattr(pipeline, "think_full", f.think_full)
    monkeypatch.setattr(pipeline, "summarize", f.summarize)
    monkeypatch.setattr(pipeline, "speak", f.speak)
    monkeypatch.setattr(pipeline, "transcribe_full", f.transcribe_full)
    return f


@pytest.fixture
def make_client(settings, fake):
    def _make(**overrides) -> TestClient:
        s = dataclasses.replace(settings, **overrides)
        client = TestClient(create_app(s, warm_cache=False))
        # Memory notes run inline in tests, so results don't depend on timing.
        client.app.state.assistant.run_in_background = lambda fn, *args: fn(*args)
        return client
    return _make


@pytest.fixture
def client(make_client) -> TestClient:
    return make_client()
