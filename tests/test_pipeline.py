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
    # the drawing tool is offered, so the budget has room for a picture
    assert kw["max_tokens"] == 300 + pipeline.DRAWING_EXTRA_TOKENS
    assert kw["messages"][-1] == {"role": "user", "content": "Kdo jsi?"}
    assert kw["messages"][:2] == history
    assert kw["thinking"] == {"type": "disabled"}
    assert kw["output_config"] == {"effort": "low"}
    assert "temperature" not in kw
    base, talk, date = kw["system"]
    assert base["text"].startswith("You are Bublina,")
    assert talk["text"].startswith("How you talk:")
    assert "{ASSISTANT_NAME}" not in base["text"] + talk["text"]
    # tools + prompt are cached; the per-minute date line comes after the breakpoints
    assert base["cache_control"] == {"type": "ephemeral"} == talk["cache_control"]
    assert "cache_control" not in date
    assert len(history) == 2  # not mutated


def test_think_puts_memory_notes_between_prompt_and_date(s):
    client = FakeClient(_msg(_text("Ahoj!")))
    pipeline.think([], "x", summary="- Child is Ema.", settings=s, client=client)
    base, talk, notes, date = client.kwargs["system"]
    assert "cache_control" in base and "cache_control" in talk and "cache_control" not in notes
    assert notes["text"].startswith(pipeline.SUMMARY_HEADER)
    assert notes["text"].endswith("- Child is Ema.")
    assert date["text"] == client.kwargs["system"][-1]["text"]


def test_summarize_sends_old_notes_and_quoted_conversation(s):
    client = FakeClient(_msg(_text("- Child is Ema.\n- Likes cats.")))
    messages = [{"role": "user", "content": "Jsem Ema"},
                {"role": "assistant", "content": "[happy] Ahoj Emo!"}]
    notes, usage = pipeline.summarize("- Old note.", messages, settings=s, client=client)
    assert notes == "- Child is Ema.\n- Likes cats."
    kw = client.kwargs
    assert kw["max_tokens"] == pipeline.SUMMARY_MAX_TOKENS
    assert "memory notes for Bublina" in kw["system"]
    assert "{ASSISTANT_NAME}" not in kw["system"]
    prompt = kw["messages"][0]["content"]
    assert "- Old note." in prompt
    assert "Child: Jsem Ema" in prompt and "Bublina: Ahoj Emo!" in prompt
    assert "[happy]" not in prompt
    assert len(messages) == 2


def test_summarize_drops_cut_off_line_and_rejects_empty(s):
    client = FakeClient(_msg(_text("- One.\n- Tw"), stop="max_tokens"))
    assert pipeline.summarize("", [], settings=s, client=client)[0] == "- One."
    with pytest.raises(pipeline.PipelineError):
        pipeline.summarize("", [], settings=s, client=FakeClient(_msg(_text("  "))))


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


# ------------------------------------------------------------------ tools


def _tool_use(name, tool_input, id_="tu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=tool_input, id=id_)


class ScriptedClient:
    """Returns the given responses in order and records every request."""

    def __init__(self, *responses):
        self.requests, self._responses = [], list(responses)
        self.messages = self

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self._responses.pop(0)


def test_think_runs_calculator_and_returns_tool_calls(s):
    client = ScriptedClient(
        _msg(_tool_use("calculate", {"expression": "347 * 28"}), stop="tool_use"),
        _msg(_text("[excited] To je devět tisíc sedm set šestnáct!")),
    )
    reply = pipeline.think_full([], "Kolik je 347 krát 28?", settings=s, client=client)
    assert reply.text == "To je devět tisíc sedm set šestnáct!" and reply.emotion == "excited"
    [call] = reply.tools
    assert (call.name, call.input, call.result, call.ok) == (
        "calculate", {"expression": "347 * 28"}, "9716", True)

    first, second = client.requests
    # no weather configured
    assert [t["name"] for t in first["tools"]] == [
        "calculate", "lookup_encyclopedia", "draw_picture", "edit_picture", "play_music", "play_sound", "word_game", "memory_game", "pong"]
    assert "tool_choice" not in first
    assistant_turn, results_turn = second["messages"][-2:]
    assert assistant_turn["role"] == "assistant"
    assert results_turn == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "tu_1", "content": "9716", "is_error": False,
         "cache_control": {"type": "ephemeral"}}]}
    assert len(first["messages"]) == 1  # the request list itself was not mutated


def test_think_sends_tool_errors_back_to_claude(s):
    client = ScriptedClient(
        _msg(_tool_use("calculate", {"expression": "1/0"}), stop="tool_use"),
        _msg(_text("[thinking] Nulou dělit nejde!")),
    )
    reply = pipeline.think_full([], "x", settings=s, client=client)
    assert reply.tools[0].ok is False
    result = client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True and result["content"].startswith("error:")


def test_think_stops_offering_tools_after_max_rounds(s):
    loop = [_msg(_tool_use("calculate", {"expression": "1+1"}, f"tu_{i}"), stop="tool_use")
            for i in range(pipeline.MAX_TOOL_ROUNDS)]
    client = ScriptedClient(*loop, _msg(_text("[happy] Dva!")))
    reply = pipeline.think_full([], "x", settings=s, client=client)
    assert reply.text == "Dva!" and len(reply.tools) == pipeline.MAX_TOOL_ROUNDS
    assert len(client.requests) == pipeline.MAX_TOOL_ROUNDS + 1
    assert client.requests[-1]["tool_choice"] == {"type": "none"}
    assert all("tool_choice" not in r for r in client.requests[:-1])


def test_think_offers_weather_when_configured(s):
    import dataclasses
    s2 = dataclasses.replace(s, weather_place="Brno", weather_latitude=49.2, weather_longitude=16.6)
    client = FakeClient(_msg(_text("[happy] Ahoj!")))
    reply = pipeline.think_full([], "x", settings=s2, client=client)
    assert reply.tools == []
    assert [t["name"] for t in client.kwargs["tools"]] == [
        "calculate", "get_weather", "lookup_encyclopedia", "draw_picture", "edit_picture", "play_music", "play_sound", "word_game", "memory_game", "pong"]


def test_system_prompt_ends_with_date_line(s):
    client = FakeClient(_msg(_text("Ahoj!")))
    pipeline.think([], "Jaký je dnes den?", settings=s, client=client)
    assert client.kwargs["system"][-1]["text"].startswith("Right now it is ")


def test_think_sums_token_usage_over_tool_rounds(s):
    def usage(i, o, r, w):
        return SimpleNamespace(input_tokens=i, output_tokens=o, cache_read_input_tokens=r,
                               cache_creation_input_tokens=w)
    first = _msg(_tool_use("calculate", {"expression": "2+2"}), stop="tool_use")
    first.usage = usage(100, 20, 0, 1500)
    second = _msg(_text("[happy] Čtyři!"))
    second.usage = usage(30, 10, 1600, 0)
    reply = pipeline.think_full([], "x", settings=s, client=ScriptedClient(first, second))
    assert reply.usage == {"input_tokens": 130, "output_tokens": 30,
                           "cache_read_input_tokens": 1600, "cache_creation_input_tokens": 1500}


def test_tool_rounds_keep_at_most_one_message_breakpoint(s):
    loop = [_msg(_tool_use("calculate", {"expression": "1+1"}, f"tu_{i}"), stop="tool_use")
            for i in range(pipeline.MAX_TOOL_ROUNDS)]
    client = ScriptedClient(*loop, _msg(_text("[happy] Dva!")))
    pipeline.think_full([], "x", settings=s, client=client)
    last = client.requests[-1]["messages"]
    marks = [b for m in last if isinstance(m["content"], list) for b in m["content"]
             if isinstance(b, dict) and "cache_control" in b]
    assert len(marks) == 1 and marks[0] is last[-1]["content"][-1]


# ------------------------------------------------------------------ drawing

CAT = ('<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="30" fill="orange" '
       'stroke="#333" stroke-width="2"/></svg>')


def test_think_draws_a_picture(s):
    client = ScriptedClient(
        _msg(_tool_use("draw_picture", {"title": "kočka", "svg": CAT}), stop="tool_use"),
        _msg(_text("[happy] Tady je kočička!")),
    )
    reply = pipeline.think_full([], "Nakresli kočku", settings=s, client=client)
    assert reply.text == "Tady je kočička!"
    [call] = reply.tools
    assert call.ok and call.input == {"title": "kočka"}
    assert call.picture.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert '<circle cx="50" cy="50" r="30" fill="orange"' in call.picture
    # The last round offers no tools, so it gets the normal reply budget again.
    first, second = client.requests
    assert first["max_tokens"] == second["max_tokens"] == 300 + pipeline.DRAWING_EXTRA_TOKENS


def test_picture_can_be_changed_in_a_later_turn(s):
    from app import drawing
    canvas = drawing.Canvas()
    first = ScriptedClient(
        _msg(_tool_use("draw_picture", {"title": "kočka", "svg": CAT}), stop="tool_use"),
        _msg(_text("[happy] Tady je kočička!")),
    )
    pipeline.think_full([], "Nakresli kočku", settings=s, client=first, canvas=canvas)
    # Before there was a picture, Claude was not told about one.
    assert not any("screen now" in block["text"] for block in first.requests[0]["system"])

    second = ScriptedClient(
        _msg(_tool_use("edit_picture", {"change": [{"id": "s1", "fill": "royalblue"}]}),
             stop="tool_use"),
        _msg(_text("[happy] Teď je modrá!")),
    )
    reply = pipeline.think_full([], "Ať je modrá", settings=s, client=second, canvas=canvas)
    system = second.requests[0]["system"]
    note = next(block for block in system if "screen now" in block["text"])
    assert '<circle id="s1" cx="50" cy="50" r="30" fill="orange"' in note["text"]
    # after the cached part (it changes with every picture), before the date line
    assert "cache_control" not in note and system.index(note) == len(system) - 2
    [call] = reply.tools
    assert call.ok and call.input == {"title": "kočka", "changed": ["s1"]}
    assert 'fill="royalblue"' in call.picture and 'fill="royalblue"' in canvas.svg()


def test_picture_is_not_shown_to_a_persona_without_the_edit_tool(s):
    import dataclasses
    from app import drawing
    canvas = drawing.Canvas()
    canvas.draw(CAT, "kočka")
    choice = pipeline.default_choice(s)
    painterless = dataclasses.replace(choice, persona=dataclasses.replace(
        choice.persona, tools=("calculate",)))
    client = FakeClient(_msg(_text("[happy] Ahoj!")))
    pipeline.think_full([], "x", settings=s, client=client, canvas=canvas, choice=painterless)
    assert not any("screen now" in block["text"] for block in client.kwargs["system"])


def test_last_round_uses_normal_budget(s):
    loop = [_msg(_tool_use("calculate", {"expression": "1+1"}, f"tu_{i}"), stop="tool_use")
            for i in range(pipeline.MAX_TOOL_ROUNDS)]
    client = ScriptedClient(*loop, _msg(_text("[happy] Dva!")))
    pipeline.think_full([], "x", settings=s, client=client)
    assert client.requests[-1]["max_tokens"] == 300


def test_cut_off_picture_is_not_drawn_and_claude_explains(s):
    client = ScriptedClient(
        _msg(_tool_use("draw_picture", {"title": "drak"}), stop="max_tokens"),
        _msg(_text("[caring] Obrázek se mi tentokrát nepovedl.")),
    )
    reply = pipeline.think_full([], "Nakresli draka", settings=s, client=client)
    assert reply.text == "Obrázek se mi tentokrát nepovedl."
    [call] = reply.tools
    assert (call.name, call.ok, call.picture) == ("draw_picture", False, None)
    second = client.requests[1]
    assert second["tool_choice"] == {"type": "none"}
    assert second["max_tokens"] == 300
    assert second["messages"][-1] == {"role": "system", "content": pipeline.PICTURE_CUT_OFF_NOTE}
    assert second["messages"][-2] == {"role": "user", "content": "Nakresli draka"}


def test_long_text_is_capped_when_budget_was_raised(s):
    long = "[happy] " + "Ahoj kamaráde. " * 200
    client = FakeClient(_msg(_text(long)))
    reply = pipeline.think_full([], "x", settings=s, client=client)
    assert len(reply.text) <= 300 * pipeline.REPLY_CHARS_PER_TOKEN
    assert reply.text.endswith(".")


def test_think_plays_a_tune(s):
    client = ScriptedClient(
        _msg(_tool_use("play_music", {"title": "Rolničky", "song": "jingle-bells"}),
             stop="tool_use"),
        _msg(_text("[happy] Cinky linky!")),
    )
    reply = pipeline.think_full([], "Zahraj Rolničky", settings=s, client=client)
    [call] = reply.tools
    assert call.ok and call.music["tempo"] == 120 and call.music["notes"]


def test_music_alone_raises_the_budget_less(s):
    import dataclasses
    only_music = dataclasses.replace(s, drawing_enabled=False)
    client = FakeClient(_msg(_text("[happy] Ahoj!")))
    pipeline.think_full([], "x", settings=only_music, client=client)
    assert client.kwargs["max_tokens"] == 300 + pipeline.MUSIC_EXTRA_TOKENS


def test_cut_off_tune_is_not_played_and_claude_explains(s):
    client = ScriptedClient(
        _msg(_tool_use("play_music", {"title": "písnička"}), stop="max_tokens"),
        _msg(_text("[caring] Písnička se mi nepovedla.")),
    )
    reply = pipeline.think_full([], "Zahraj něco", settings=s, client=client)
    [call] = reply.tools
    assert (call.name, call.ok, call.music) == ("play_music", False, None)
    assert client.requests[1]["messages"][-1] == {"role": "system",
                                                  "content": pipeline.TUNE_CUT_OFF_NOTE}


def test_cut_off_sound_gets_its_own_note(s):
    client = ScriptedClient(
        _msg(_tool_use("play_sound", {"sounds": ["cow"]}), stop="max_tokens"),
        _msg(_text("[caring] Zvuk se nepovedl.")),
    )
    reply = pipeline.think_full([], "Jak dělá kráva?", settings=s, client=client)
    assert [(c.name, c.ok) for c in reply.tools] == [("play_sound", False)]
    assert client.requests[1]["messages"][-1]["content"] == pipeline.SOUND_CUT_OFF_NOTE


def test_sounds_alone_do_not_raise_the_budget(s):
    import dataclasses
    only_sounds = dataclasses.replace(s, drawing_enabled=False, music_enabled=False)
    client = FakeClient(_msg(_text("[happy] Ahoj!")))
    pipeline.think_full([], "x", settings=only_sounds, client=client)
    assert "play_sound" in [t["name"] for t in client.kwargs["tools"]]
    assert client.kwargs["max_tokens"] == 300


def test_drawing_can_be_turned_off(s):
    import dataclasses
    off = dataclasses.replace(s, drawing_enabled=False, music_enabled=False)
    client = FakeClient(_msg(_text("[happy] Ahoj!")))
    pipeline.think_full([], "x", settings=off, client=client)
    assert "draw_picture" not in [t["name"] for t in client.kwargs["tools"]]
    assert "edit_picture" not in [t["name"] for t in client.kwargs["tools"]]
    assert client.kwargs["max_tokens"] == 300



def test_word_game_tool_starts_the_conversations_game(s):
    from app import games
    slot = games.Slot()
    client = ScriptedClient(
        _msg(_tool_use("word_game", {"word": "kočka", "hint": "zvíře"}), stop="tool_use"),
        _msg(_text("[silly] Hádej, je to zvíře!")),
    )
    reply = pipeline.think_full([], "Zahrajem šibenici", settings=s, client=client, game=slot)
    assert reply.tools[0].game["board"] == [None] * 5 and slot.game.word == "KOČKA"
