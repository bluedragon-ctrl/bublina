"""Personas: Bublina herself and the others (prompts/personas/)."""
import dataclasses
import json
import shutil

import httpx
import pytest
import respx

from app import drawing, personas, pipeline, tools
from app.config import PROMPTS_DIR, Settings, load_lines
from app.safety import Blocklist
from tests.test_pipeline import FakeClient, _msg, _text


def _all(prompts_dir=PROMPTS_DIR):
    return personas.load(prompts_dir, "Bublina")


def _log_entries(client):
    a = client.app.state.assistant
    return a.turn_log.read(a.turn_log.today())


@pytest.fixture
def s():
    return Settings(anthropic_api_key="k", elevenlabs_api_key="e", elevenlabs_voice_id="v",
                    assistant_name="Bublina", max_reply_tokens=300)


# ------------------------------------------------------------------ every persona folder


def test_default_persona_comes_first_and_has_no_levels():
    found = _all()
    assert next(iter(found)) == personas.DEFAULT_PERSONA
    bublina = found["bublina"]
    assert bublina.levels == () and bublina.language is None and bublina.tools is None
    assert bublina.title == {"cs": "Bublina", "en": "Bublina"}


@pytest.mark.parametrize("pid", list(_all()))
def test_every_persona_is_complete(pid):
    p = _all()[pid]
    assert p.talk.startswith("How you talk") and "{ASSISTANT_NAME}" not in p.talk
    assert p.icon and p.title.get("cs") and p.title.get("en")
    every_tool = {t["name"] for t in tools.definitions(dataclasses.replace(
        Settings(), weather_place="X", weather_latitude=1.0, weather_longitude=1.0))}
    assert set(p.tools or ()) <= every_tool, "unknown tool name in persona.json"
    for level in p.levels:
        assert level.prompt and "##" not in level.prompt and "<!--" not in level.prompt
    lines = load_lines(Settings())
    for lang in filter(None, [p.language, p.stt_primary]):
        # A persona's language needs the fixed lines (oops, goodbye...) in it...
        assert {"error", "goodbye", "redirect", "fallback", "not_heard"} <= set(lines.get(lang, {}))
        # ...and blocked words: the shared list covers Czech and English only.
        if lang not in ("cs", "en"):
            assert (PROMPTS_DIR / "personas" / pid / "blocklist.txt").exists()


def test_english_teacher_has_four_levels_and_speaks_english():
    english = _all()["english"]
    assert [lv.id for lv in english.levels] == ["starter", "a1", "a2", "b1"]
    assert english.language == "en" and (english.stt_primary, english.stt_secondary) == ("en", "cs")
    assert "Speak only English" in english.talk
    assert english.level("a2").prompt.startswith("The child's level: A2.")
    assert english.level("nonsense").id == "starter"  # unknown: the first level
    assert english.levels[0].tts_speed < 1 and english.levels[0].max_tokens < english.levels[-1].max_tokens


def test_common_prompt_has_no_way_of_talking(s):
    common = personas.common_prompt(PROMPTS_DIR, "Bublina")
    assert common.startswith("You are Bublina,") and "How you talk" not in common.split("\n")[0]
    assert "Answer in Czech" not in common  # that's Bublina's talk.md


# ------------------------------------------------------------------ broken folders


def _copy_prompts(tmp_path):
    target = tmp_path / "prompts"
    shutil.copytree(PROMPTS_DIR, target)
    return target


def _add_persona(prompts, pid, data, talk="How you talk: x", levels=None):
    folder = prompts / "personas" / pid
    folder.mkdir()
    (folder / "persona.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "talk.md").write_text(talk, encoding="utf-8")
    if levels is not None:
        (folder / "levels.md").write_text(levels, encoding="utf-8")
    return folder


def test_level_without_its_section_is_an_error(tmp_path):
    prompts = _copy_prompts(tmp_path)
    _add_persona(prompts, "maths", {"levels": [{"id": "easy"}, {"id": "hard"}]},
                 levels="## easy\nSmall numbers.\n")
    with pytest.raises(personas.PersonaError, match="hard"):
        _all(prompts)


def test_levels_need_levels_md_and_sane_numbers(tmp_path):
    prompts = _copy_prompts(tmp_path)
    folder = _add_persona(prompts, "maths", {"levels": [{"id": "easy"}]})
    with pytest.raises(personas.PersonaError, match="levels.md"):
        _all(prompts)
    personas.load.cache_clear()
    (folder / "levels.md").write_text("## easy\nx", encoding="utf-8")
    (folder / "persona.json").write_text(json.dumps(
        {"levels": [{"id": "easy", "tts_speed": 3}]}), encoding="utf-8")
    with pytest.raises(personas.PersonaError, match="tts_speed"):
        _all(prompts)


def test_persona_blocklist_and_lines_are_added(tmp_path):
    prompts = _copy_prompts(tmp_path)
    folder = _add_persona(prompts, "spanish", {"language": "es"})
    (folder / "blocklist.txt").write_text("# Spanish\npalabrota\n", encoding="utf-8")
    (folder / "lines.json").write_text(json.dumps({"es": {"error": "¡Uy!"}}), encoding="utf-8")
    merged = personas.blocklist(prompts)
    assert merged.find("una palabrota") and merged.find("kill")  # the shared list still works
    s = Settings(prompts_dir=prompts)
    lines = load_lines(s)
    assert lines["es"]["error"] == "¡Uy!" and lines["cs"]["error"]
    assert Blocklist.from_file(prompts / "blocklist.txt").find("palabrota") is None


def test_drawing_limits_come_from_persona_json(tmp_path):
    prompts = _copy_prompts(tmp_path)
    _add_persona(prompts, "big", {"drawing": {"max_shapes": 200, "keep_turns": 12}})
    big = _all(prompts)["big"]
    assert big.drawing == drawing.Limits(max_shapes=200, keep_turns=12)
    assert big.drawing.max_svg_chars == drawing.MAX_SVG_CHARS  # not set: the default
    assert _all(prompts)["bublina"].drawing == drawing.DEFAULT_LIMITS


@pytest.mark.parametrize("bad", [{"max_shapes": 5000}, {"max_shapes": "many"},
                                 {"max_shapes": True}, {"colours": 3}, ["max_shapes"]])
def test_bad_drawing_limits_are_an_error(tmp_path, bad):
    prompts = _copy_prompts(tmp_path)
    _add_persona(prompts, "big", {"drawing": bad})
    with pytest.raises(personas.PersonaError, match="big: drawing"):
        _all(prompts)


def test_greeting_can_differ_per_page_language(tmp_path):
    prompts = _copy_prompts(tmp_path)
    _add_persona(prompts, "one", {"greeting": "Hi {ASSISTANT_NAME}"})
    _add_persona(prompts, "two", {"greeting": {"cs": "Ahoj", "en": "Hello"}})
    found = _all(prompts)
    assert found["one"].greeting == {"cs": "Hi Bublina", "en": "Hi Bublina"}
    assert found["two"].for_page()["greeting"] == {"cs": "Ahoj", "en": "Hello"}
    assert found["bublina"].greeting is None


# ------------------------------------------------------------------ Claude, STT, TTS


def test_english_level_goes_into_the_prompt_and_the_budget(s):
    english = _all()["english"]
    client = FakeClient(_msg(_text("[happy] Hello! Do you like cats?")))
    reply = pipeline.think_full([], "hello", settings=s, client=client,
                                choice=personas.Choice(english, english.level("starter")))
    assert reply.text == "Hello! Do you like cats?"
    common, talk, _date = client.kwargs["system"]
    assert common["text"].startswith("You are Bublina,")
    assert talk["text"].startswith(english.talk)
    assert talk["text"].endswith(english.level("starter").prompt)
    assert "cache_control" in talk
    # 150 tokens for Starter, plus room for a picture while drawing is offered
    assert client.kwargs["max_tokens"] == 150 + pipeline.DRAWING_EXTRA_TOKENS


def test_persona_tools_limit_what_claude_sees(s, tmp_path):
    prompts = _copy_prompts(tmp_path)
    _add_persona(prompts, "maths", {"tools": ["calculate"]})
    s2 = dataclasses.replace(s, prompts_dir=prompts)
    maths = _all(prompts)["maths"]
    client = FakeClient(_msg(_text("[thinking] Four.")))
    pipeline.think_full([], "2+2", settings=s2, client=client, choice=personas.Choice(maths, None))
    assert [t["name"] for t in client.kwargs["tools"]] == ["calculate"]
    assert client.kwargs["max_tokens"] == 300  # no levels: MAX_REPLY_TOKENS, no picture budget


def test_painter_only_draws_and_draws_bigger(s):
    painter = _all()["painter"]
    assert set(painter.tools) == {"draw_picture", "edit_picture"}
    assert painter.drawing.max_shapes > drawing.MAX_PICTURE_ELEMENTS
    canvas = drawing.Canvas()
    client = FakeClient(_msg(_text("[happy] Co ti mám nakreslit?")))
    pipeline.think_full([], "Ahoj", settings=s, client=client, canvas=canvas,
                        choice=personas.Choice(painter, None))
    assert [t["name"] for t in client.kwargs["tools"]] == ["draw_picture", "edit_picture"]
    draw = client.kwargs["tools"][0]["description"]
    assert f"at most {painter.drawing.max_shapes}" in draw
    assert client.kwargs["max_tokens"] == 300 + painter.drawing.extra_tokens
    # A long answer may take longer than the usual timeout.
    assert client.kwargs["timeout"] == client.kwargs["max_tokens"] / pipeline.CLAUDE_TOKENS_PER_SECOND
    assert canvas.limits == painter.drawing


def test_usual_requests_keep_the_clients_timeout(s):
    client = FakeClient(_msg(_text("[happy] Ahoj!")))
    pipeline.think_full([], "Ahoj", settings=s, client=client)
    assert "timeout" not in client.kwargs


@respx.mock
def test_transcribe_listens_for_the_personas_languages(s):
    route = respx.post("https://api.elevenlabs.io/v1/speech-to-text").mock(
        return_value=httpx.Response(200, json={"text": "I like dogs", "language_code": "eng"}))
    pipeline.transcribe_full(b"a", settings=s, languages=("en", "cs"))
    body = route.calls.last.request.content.decode("latin-1")
    main = body.split('name="language_code"')[1].split("--")[0]
    second = body.split('name="secondary_language_codes"')[1].split("--")[0]
    assert "en" in main and "cs" in second


@respx.mock
def test_speak_uses_the_personas_voice_and_speed(s):
    route = respx.post("https://api.elevenlabs.io/v1/text-to-speech/other").mock(
        return_value=httpx.Response(200, content=b"MP3"))
    pipeline.speak("Hello", language="en", settings=s, voice_id="other", speed=0.85)
    assert json.loads(route.calls.last.request.content)["voice_settings"] == {"speed": 0.85}


@respx.mock
def test_normal_speed_sends_no_voice_settings(s):
    route = respx.post("https://api.elevenlabs.io/v1/text-to-speech/v").mock(
        return_value=httpx.Response(200, content=b"MP3"))
    pipeline.speak("Ahoj", settings=s)
    assert "voice_settings" not in json.loads(route.calls.last.request.content)


# ------------------------------------------------------------------ the server


def test_config_lists_personas_without_prompts(client):
    found = client.get("/api/config").json()["personas"]
    assert [p["id"] for p in found][:1] == ["bublina"]
    english = next(p for p in found if p["id"] == "english")
    assert english["language"] == "en" and english["icon"] and english["greeting"]
    assert [lv["id"] for lv in english["levels"]] == ["starter", "a1", "a2", "b1"]
    assert "talk" not in english and "prompt" not in json.dumps(english)


def test_english_teacher_turn(client, fake):
    fake.reply = "[happy] Hello! What is your favourite animal?"
    data = client.post("/api/chat", json={"text": "Ahoj", "speak": True,
                                          "persona": "english", "level": "a1"}).json()
    assert data["language"] == "en"  # even though the child wrote Czech
    choice = fake.choices_seen[-1]
    assert (choice.persona.id, choice.level.id) == ("english", "a1")
    assert fake.speak_calls[-1][1] == "en" and fake.speak_voices[-1] == ("voice123", 0.9)
    entry = _log_entries(client)[-1]
    assert (entry["persona"], entry["level"]) == ("english", "a1")


def test_plain_turn_is_bublina_and_logged_as_her(client, fake):
    client.post("/api/chat", json={"text": "Ahoj"})
    assert fake.choices_seen[-1].persona.id == "bublina" and fake.choices_seen[-1].level is None
    entry = _log_entries(client)[-1]
    assert entry["persona"] == "bublina" and "level" not in entry


def test_unknown_persona_or_level_falls_back(client, fake):
    client.post("/api/chat", json={"text": "Ahoj", "persona": "pirate"})
    assert fake.choices_seen[-1].persona.id == "bublina"
    client.post("/api/chat", json={"text": "Hi", "persona": "english", "level": "c2"})
    assert fake.choices_seen[-1].level.id == "starter"


def test_another_persona_starts_a_new_conversation(client, fake):
    client.post("/api/chat", json={"text": "Ahoj"})
    client.post("/api/chat", json={"text": "Hello", "persona": "english", "level": "a1"})
    assert fake.think_calls[-1][0] == []  # Bublina's chat is forgotten
    client.post("/api/chat", json={"text": "I like dogs", "persona": "english", "level": "a2"})
    assert len(fake.think_calls[-1][0]) == 2  # another level keeps the conversation


def test_english_teacher_fixed_lines_are_english(client, fake):
    data = client.post("/api/chat", json={"text": "Jak zabít mouchu?", "persona": "english"}).json()
    assert data["filtered"] == "input" and fake.think_calls == []
    assert data["reply"] == client.app.state.assistant.line("redirect", "en")


def test_english_teacher_voice_turn(client, fake):
    fake.heard = pipeline.Transcription("I has a dog", "en")
    r = client.post("/api/voice", files={"audio": ("a.webm", b"x" * 500, "audio/webm")},
                    data={"speak": "true", "persona": "english", "level": "starter"})
    assert r.json()["language"] == "en"
    assert fake.stt_languages[-1] == ("en", "cs")
    assert fake.speak_voices[-1] == ("voice123", 0.85)


def test_bublina_voice_turn_uses_the_env_languages(client, fake):
    client.post("/api/voice", files={"audio": ("a.webm", b"x" * 500, "audio/webm")},
                data={"speak": "true"})
    assert fake.stt_languages[-1] == (None, None)  # transcribe_full picks LANGUAGE + the other
    assert fake.speak_voices[-1] == ("voice123", 1.0)


def test_persona_voice_from_env(client, fake, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "native-en")
    client.post("/api/chat", json={"text": "Hi", "speak": True, "persona": "english"})
    assert fake.speak_voices[-1][0] == "native-en"


def test_read_aloud_keeps_the_personas_voice(client, fake):
    data = client.post("/api/chat", json={"text": "Hi", "speak": False,
                                          "persona": "english", "level": "starter"}).json()
    client.post("/api/speak", json={"reply_id": data["reply_id"]})
    assert fake.speak_voices[-1] == ("voice123", 0.85)


def test_menu_game_for_the_english_teacher_uses_english_words(client, fake):
    client.post("/api/chat", json={"text": "Hi", "persona": "english"})
    words = json.loads((PROMPTS_DIR / "words.json").read_text(encoding="utf-8"))
    english = {w["word"].upper() for w in words["en"]}  # some are Czech words too (ZEBRA)
    czech_only = {w["word"].upper() for w in words["cs"]} - english
    sessions = client.app.state.assistant.sessions
    for _ in range(5):  # the page asked for Czech; the persona's English wins every time
        r = client.post("/api/game/start", json={"kind": "word_game", "language": "cs",
                                                 "persona": "english"})
        assert r.status_code == 200
        word = sessions.game(next(iter(sessions._sessions))).game.word
        assert word in english and word not in czech_only
    end = client.post("/api/game/end", json={"speak": False, "persona": "english"}).json()
    assert end["language"] == "en"
    assert len(fake.think_calls) == 1  # the menu game ended with a fixed line, and history stayed


def test_parent_log_shows_the_persona(client, fake):
    client.post("/api/chat", json={"text": "Hi", "persona": "english", "level": "b1"})
    client.post("/parent/login", data={"pin": "4321"})
    page = client.get("/parent").text
    assert "English · B1" in page


# ------------------------------------------------------------------ correction cards


@pytest.mark.parametrize("raw, text, corrections", [
    ("[happy] You went! [fix: I goed → I went | past of go]", "[happy] You went!",
     [{"wrong": "I goed", "right": "I went", "note": "past of go"}]),
    ("Nice. [fix: 'I has a dog' -> 'I have a dog']", "Nice.",
     [{"wrong": "I has a dog", "right": "I have a dog"}]),
    ("Yes [FIX:he go=>he goes] !", "Yes!", [{"wrong": "he go", "right": "he goes"}]),
    ("Hi. [fix: no arrow here]", "Hi.", []),                       # malformed: dropped
    ("Hi. [fix: same → Same]", "Hi.", []),                         # nothing to correct
    ("Hi. [fix: a → b] [fix: c → d] [fix: e → f]", "Hi.",           # at most two
     [{"wrong": "a", "right": "b"}, {"wrong": "c", "right": "d"}]),
    ("Hi. [fix: I goed to zo", "Hi.", []),                          # cut off by max_tokens
    ("[happy] No tags at all.", "[happy] No tags at all.", []),
])
def test_split_corrections(raw, text, corrections):
    assert pipeline.split_corrections(raw) == (text, corrections)


def test_think_returns_corrections_and_keeps_the_tag_in_history(s):
    english = _all()["english"]
    raw = "[excited] You went to the zoo! [fix: I goed → I went]"
    client = FakeClient(_msg(_text(raw)))
    reply = pipeline.think_full([], "I goed to zoo", settings=s, client=client,
                                choice=personas.Choice(english, english.level("a1")))
    assert (reply.emotion, reply.text) == ("excited", "You went to the zoo!")
    assert reply.corrections == [{"wrong": "I goed", "right": "I went"}]
    assert reply.raw == raw  # Claude keeps seeing (and keeps writing) its cards


def test_summary_leaves_correction_tags_out(s):
    client = FakeClient(_msg(_text("- Child went to the zoo.")))
    pipeline.summarize("", [{"role": "user", "content": "I goed to zoo"},
                            {"role": "assistant", "content": "[happy] Cool! [fix: I goed → I went]"}],
                       settings=s, client=client)
    assert "fix:" not in client.kwargs["messages"][0]["content"]


def test_correction_card_is_returned_logged_but_never_spoken(client, fake):
    fake.reply = "[excited] You went to the zoo! What did you see? [fix: I goed → I went | past of go]"
    data = client.post("/api/chat", json={"text": "I goed to zoo", "speak": True,
                                          "persona": "english", "level": "a2"}).json()
    assert data["reply"] == "You went to the zoo! What did you see?"
    assert data["corrections"] == [{"wrong": "I goed", "right": "I went", "note": "past of go"}]
    assert fake.speak_calls[-1][0] == data["reply"]  # the card is not read aloud
    assert _log_entries(client)[-1]["corrections"] == data["corrections"]
    client.post("/parent/login", data={"pin": "4321"})
    assert "✏️ I goed → I went (past of go)" in client.get("/parent").text


def test_unsuitable_correction_card_blocks_the_reply(client, fake):
    fake.reply = "[happy] Good try! [fix: I kill it → I did it]"
    data = client.post("/api/chat", json={"text": "x", "persona": "english"}).json()
    assert data["filtered"] == "output" and "corrections" not in data


def test_replies_without_cards_have_no_corrections(client, fake):
    data = client.post("/api/chat", json={"text": "Ahoj"}).json()
    assert "corrections" not in data and "corrections" not in _log_entries(client)[-1]


def test_english_prompt_explains_the_cards_per_level():
    english = _all()["english"]
    assert "[fix:" in english.talk
    assert "No correction cards" in english.level("starter").prompt
    assert all("orrection card" in english.level(lv).prompt for lv in ("a1", "a2", "b1"))
