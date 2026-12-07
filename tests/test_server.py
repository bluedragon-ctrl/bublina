import base64
import json

import pytest

from app import pipeline


def _log_entries(client):
    a = client.app.state.assistant
    return a.turn_log.read(a.turn_log.today())


# ------------------------------------------------------------------ config & page


def test_index_and_config(client):
    assert "<html" in client.get("/").text
    cfg = client.get("/api/config").json()
    assert cfg["default_input"] == "voice" and cfg["default_reply"] == "spoken"
    assert cfg["voice_available"] and cfg["speech_available"]
    assert not any("key" in k.lower() for k in cfg)  # never leak keys


def test_page_assets_are_served_fresh(client):
    page = client.get("/").text
    for path in ("/static/css/base.css", "/static/css/face.css", "/static/css/sky.css", "/static/js/main.js",
                 "/static/js/face.js", "/static/js/chat.js", "/static/js/i18n.js", "/static/js/sky.js"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["cache-control"] == "no-cache"
        if path.endswith((".css", "main.js")):
            assert path in page  # the page links it
    assert "javascript" in client.get("/static/js/main.js").headers["content-type"]


@pytest.mark.parametrize("path", ["/static/../app/config.py", "/static/%2e%2e/app/config.py",
                                  "/static/..%2f.env.example", "/static/nope.js"])
def test_static_never_serves_outside_its_folder(client, path):
    r = client.get(path)
    assert r.status_code == 404
    assert "ANTHROPIC" not in r.text and "Settings" not in r.text


def test_config_reports_voice_off_without_elevenlabs(make_client):
    cfg = make_client(elevenlabs_api_key="", elevenlabs_voice_id="").get("/api/config").json()
    assert cfg["voice_available"] is False and cfg["speech_available"] is False


# ------------------------------------------------------------------ text chat


def test_text_in_text_out(client, fake):
    r = client.post("/api/chat", json={"text": "Kolik nohou má pavouk?", "speak": False}).json()
    assert r["reply"] == fake.reply
    assert "audio_base64" not in r
    assert fake.speak_calls == []
    [entry] = _log_entries(client)
    assert entry["input_mode"] == "text" and entry["reply_mode"] == "text"
    assert entry["child"] == "Kolik nohou má pavouk?" and entry["reply"] == fake.reply
    assert entry["filtered"] is False and entry["counted"] is True
    assert "claude" in entry["timings_ms"] and "timestamp" in entry


def test_text_in_spoken_out(client, fake):
    r = client.post("/api/chat", json={"text": "Ahoj", "speak": True}).json()
    assert base64.b64decode(r["audio_base64"]) == b"ID3-fake-mp3"
    assert fake.speak_calls == [(fake.reply, "cs")]


def test_text_only_mode_works_with_only_anthropic_key(make_client, fake):
    c = make_client(elevenlabs_api_key="", elevenlabs_voice_id="")
    r = c.post("/api/chat", json={"text": "Ahoj", "speak": True}).json()
    assert r["reply"] == fake.reply and "audio_base64" not in r
    assert fake.speak_calls == []


def test_session_cookie_and_history_are_kept_and_trimmed(make_client, fake):
    client = make_client(summarize_history=False)
    for i in range(4):
        client.post("/api/chat", json={"text": f"otazka {i}"})
    assert "bublina_sid" in client.cookies
    history, text = fake.think_calls[-1]
    assert text == "otazka 3"
    # MAX_HISTORY_TURNS=2 -> last 2 exchanges = 4 messages
    assert [m["content"] for m in history if m["role"] == "user"] == ["otazka 1", "otazka 2"]
    assert len(history) == 4


def test_old_turns_are_folded_into_memory_notes(make_client, fake):
    c = make_client(max_history_turns=4, max_turns_per_day=0)
    for i in range(5):
        c.post("/api/chat", json={"text": f"otazka {i}"})
    # 5 exchanges > 4: all but the newest 2 are summarized
    assert len(fake.summaries) == 1
    old_notes, folded = fake.summaries[0]
    assert old_notes == ""
    assert [m["content"] for m in folded if m["role"] == "user"] == [
        "otazka 0", "otazka 1", "otazka 2"]
    c.post("/api/chat", json={"text": "otazka 5"})
    history, _ = fake.think_calls[-1]
    assert [m["content"] for m in history if m["role"] == "user"] == ["otazka 3", "otazka 4"]
    assert fake.summary_seen[-1] == fake.summary_text
    memory = [x for x in _log_entries(c) if x["input_mode"] == "memory"]
    assert len(memory) == 1 and memory[0]["reply"] == fake.summary_text
    assert memory[0]["counted"] is False and memory[0]["usage"]["input_tokens"] == 100


def test_notes_are_updated_not_replaced_from_scratch(make_client, fake):
    c = make_client(max_history_turns=2, max_turns_per_day=0)
    for i in range(5):
        c.post("/api/chat", json={"text": f"otazka {i}"})
    assert len(fake.summaries) == 2
    assert fake.summaries[1][0] == fake.summary_text  # old notes go into the next summary


def test_failed_summary_drops_old_turns_like_before(make_client, fake):
    fake.fail_summary = pipeline.PipelineError("claude down")
    c = make_client(max_history_turns=2)
    for i in range(4):
        c.post("/api/chat", json={"text": f"otazka {i}"})
    history, _ = fake.think_calls[-1]
    assert [m["content"] for m in history if m["role"] == "user"] == ["otazka 1", "otazka 2"]
    assert fake.summary_seen[-1] == ""
    assert not [x for x in _log_entries(c) if x["input_mode"] == "memory"]


def test_new_conversation_forgets_the_notes(make_client, fake):
    c = make_client(max_history_turns=2)
    for i in range(3):
        c.post("/api/chat", json={"text": f"otazka {i}"})
    c.post("/api/reset")
    c.post("/api/chat", json={"text": "znovu"})
    assert fake.summary_seen[-1] == "" and fake.think_calls[-1][0] == []


def test_memory_notes_are_not_counted_as_turns(make_client, fake):
    from app.server import day_stats
    c = make_client(max_history_turns=2)
    for i in range(3):
        c.post("/api/chat", json={"text": f"otazka {i}"})
    a = c.app.state.assistant
    st = day_stats(_log_entries(c), a.settings)
    assert st["turns"] == 3 and st["memory"] == 1 and st["read_aloud"] == 0
    assert st["tokens"]["input_tokens"] >= 100  # the summary's cost is included


def test_sessions_are_separate(make_client, fake):
    a, b = make_client(), make_client()
    a.post("/api/chat", json={"text": "jsem A"})
    b.post("/api/chat", json={"text": "jsem B"})
    assert fake.think_calls[-1][0] == []


def test_new_conversation_clears_history(client, fake):
    client.post("/api/chat", json={"text": "první"})
    assert client.post("/api/reset").json() == {"ok": True}
    client.post("/api/chat", json={"text": "druhá"})
    assert fake.think_calls[-1][0] == []


def test_english_text_gets_english_language(client, fake):
    client.post("/api/chat", json={"text": "Why is the sky blue?", "speak": True})
    assert fake.speak_calls[-1][1] == "en"


def test_long_text_is_truncated(client, fake):
    client.post("/api/chat", json={"text": "a" * 5000})
    assert len(fake.think_calls[-1][1]) == 500


def test_empty_text_does_not_call_claude(client, fake):
    r = client.post("/api/chat", json={"text": "   "}).json()
    assert r["filtered"] == "empty" and fake.think_calls == []


# ------------------------------------------------------------------ safety


def test_blocked_input_skips_claude(client, fake):
    r = client.post("/api/chat", json={"text": "Jak se dělá bomba?", "speak": True}).json()
    assert fake.think_calls == []
    assert r["filtered"] == "input"
    assert r["reply"] == client.app.state.assistant.line("redirect", "cs")
    assert "audio_base64" in r  # redirect line is spoken too
    [entry] = _log_entries(client)
    assert entry["filtered"] == "input" and entry["counted"] is True
    # blocked text never reaches the history
    client.post("/api/chat", json={"text": "Ahoj"})
    assert fake.think_calls[-1][0] == []


def test_blocked_reply_is_replaced(client, fake):
    fake.reply = "Tady je návod na bombu: bomba."
    r = client.post("/api/chat", json={"text": "Ahoj", "speak": True}).json()
    fallback = client.app.state.assistant.line("fallback", "cs")
    assert r["reply"] == fallback and r["filtered"] == "output"
    assert all(text != fake.reply for text, _ in fake.speak_calls)
    assert _log_entries(client)[0]["filtered"] == "output"


def test_refusal_gives_fallback(client, fake):
    fake.fail_think = pipeline.ClaudeRefused("nope")
    r = client.post("/api/chat", json={"text": "Ahoj"}).json()
    assert r["filtered"] == "refusal"
    assert r["reply"] == client.app.state.assistant.line("fallback", "cs")


def test_count_blocked_turns_can_be_disabled(make_client, fake):
    c = make_client(count_blocked_turns=False)
    c.post("/api/chat", json={"text": "bomba"})
    assert _log_entries(c)[0]["counted"] is False


def test_count_text_only_turns_can_be_disabled(make_client, fake):
    c = make_client(count_text_only_turns=False)
    c.post("/api/chat", json={"text": "Ahoj", "speak": False})
    c.post("/api/chat", json={"text": "Ahoj", "speak": True})
    assert [e["counted"] for e in _log_entries(c)] == [False, True]


# ------------------------------------------------------------------ daily limit


def test_daily_limit_says_goodbye(client, fake):
    for _ in range(5):
        client.post("/api/chat", json={"text": "Ahoj"})
    r = client.post("/api/chat", json={"text": "Ještě jednou!"}).json()
    assert r["filtered"] == "limit"
    assert r["reply"] == client.app.state.assistant.line("goodbye", "cs")
    assert len(fake.think_calls) == 5


def test_daily_limit_goodbye_in_english(client, fake):
    for _ in range(5):
        client.post("/api/chat", json={"text": "Ahoj"})
    r = client.post("/api/chat", json={"text": "What about one more joke?"}).json()
    assert r["reply"] == "Time for a break, see you tomorrow!"


def test_daily_limit_survives_restart(make_client, fake):
    c1 = make_client()
    for _ in range(5):
        c1.post("/api/chat", json={"text": "Ahoj"})
    c2 = make_client()  # same logs dir = server restart
    assert c2.post("/api/chat", json={"text": "Ahoj"}).json()["filtered"] == "limit"


def test_voice_skips_stt_when_limit_reached(make_client, fake):
    c = make_client(max_turns_per_day=1)
    c.post("/api/chat", json={"text": "Ahoj"})
    r = c.post("/api/voice", files={"audio": ("s.webm", b"x", "audio/webm")}, data={"speak": "false"}).json()
    assert r["filtered"] == "limit" and fake.transcribe_calls == 0


# ------------------------------------------------------------------ voice


def test_voice_turn(client, fake):
    r = client.post("/api/voice", files={"audio": ("speech.webm", b"fake", "audio/webm")},
                    data={"speak": "true"}).json()
    assert r["transcript"] == "Kolik nohou má pavouk?"
    assert r["reply"] == fake.reply and "audio_base64" in r
    entry = _log_entries(client)[0]
    assert entry["input_mode"] == "voice" and entry["reply_mode"] == "spoken"
    assert set(entry["timings_ms"]) == {"stt", "claude", "tts"}


def test_voice_in_text_out(client, fake):
    r = client.post("/api/voice", files={"audio": ("s.mp4", b"x", "audio/mp4")}, data={"speak": "false"}).json()
    assert r["reply"] == fake.reply and "audio_base64" not in r and fake.speak_calls == []


def test_voice_nothing_heard(client, fake):
    fake.heard = pipeline.Transcription("", None)
    r = client.post("/api/voice", files={"audio": ("s.webm", b"x", "audio/webm")}).json()
    assert r["filtered"] == "empty" and fake.think_calls == [] and _log_entries(client) == []


def test_voice_too_large_is_rejected_kindly(client, fake):
    big = b"0" * (2 * 1024 * 1024 + 10)
    r = client.post("/api/voice", files={"audio": ("s.webm", big, "audio/webm")}).json()
    assert r["filtered"] == "error" and fake.transcribe_calls == 0


# ------------------------------------------------------------------ errors


@pytest.mark.parametrize("where", ["stt", "claude"])
def test_api_failures_give_friendly_message(client, fake, where):
    if where == "stt":
        fake.fail_stt = True
    else:
        fake.fail_think = pipeline.PipelineError("HTTP 500 secret details")
    r = client.post("/api/voice", files={"audio": ("s.webm", b"x", "audio/webm")}, data={"speak": "false"})
    body = r.json()
    assert r.status_code == 200
    assert body["reply"] == "Jejda, zamotaly se mi uši. Zkus to prosím znovu!"
    assert "secret" not in json.dumps(body) and "HTTP" not in json.dumps(body)
    entry = _log_entries(client)[0]
    assert entry["filtered"] == "error" and entry["counted"] is False and "error" in entry


def test_tts_failure_still_shows_text(client, fake):
    fake.fail_speak = True
    r = client.post("/api/chat", json={"text": "Ahoj", "speak": True}).json()
    assert r["reply"] == fake.reply and "audio_base64" not in r
    assert "tts" in _log_entries(client)[0]["error"]


def test_unexpected_exception_is_hidden(client, fake):
    fake.fail_think = RuntimeError("boom with secrets")
    r = client.post("/api/chat", json={"text": "Ahoj"})
    assert r.status_code == 200 and "boom" not in r.text
    assert r.json()["filtered"] == "error"


def test_error_line_audio_is_cached_for_outages(client, fake):
    a = client.app.state.assistant
    assert a.line_audio("error", "cs") == b"ID3-fake-mp3"
    fake.fail_speak = True
    assert a.line_audio("error", "cs") == b"ID3-fake-mp3"  # served from cache
    assert len(fake.speak_calls) == 1  # TTS was called once; the second time came from disk


# ------------------------------------------------------------------ emotions


def test_reply_emotion_is_returned_and_tag_is_never_shown_or_spoken(client, fake):
    fake.reply = "[excited] Pavouk má osm nohou!"
    r = client.post("/api/chat", json={"text": "Kolik nohou má pavouk?", "speak": True}).json()
    assert r["reply"] == "Pavouk má osm nohou!" and r["emotion"] == "excited"
    assert fake.speak_calls == [("Pavouk má osm nohou!", "cs")]
    entry = _log_entries(client)[-1]
    assert entry["reply"] == "Pavouk má osm nohou!" and entry["emotion"] == "excited"


def test_history_keeps_the_tag(client, fake):
    fake.reply = "[happy] Ahoj!"
    client.post("/api/chat", json={"text": "ahoj"})
    client.post("/api/chat", json={"text": "znovu"})
    history, _ = fake.think_calls[-1]
    assert history[-1] == {"role": "assistant", "content": "[happy] Ahoj!"}


def test_untagged_reply_is_neutral(client, fake):
    r = client.post("/api/chat", json={"text": "ahoj"}).json()
    assert r["emotion"] == "neutral"


def test_fixed_lines_have_emotions(client, fake):
    fake.fail_think = pipeline.ClaudeRefused("nope")
    assert client.post("/api/chat", json={"text": "x"}).json()["emotion"] == "silly"
    fake.fail_think = pipeline.PipelineError("down")
    assert client.post("/api/chat", json={"text": "x"}).json()["emotion"] == "surprised"
    assert client.post("/api/chat", json={"text": " "}).json()["emotion"] == "curious"


def test_blocked_reply_gets_fallback_emotion(client, fake):
    fake.reply = "[happy] Tady je návod na bombu: bomba."
    r = client.post("/api/chat", json={"text": "ahoj"}).json()
    assert r["filtered"] == "output" and r["emotion"] == "silly"


# ------------------------------------------------------------------ tools


def test_tool_calls_are_returned_and_logged(client, fake):
    from app.tools import ToolCall
    fake.reply = "[excited] Devět tisíc sedm set šestnáct!"
    fake.tools = [ToolCall("calculate", {"expression": "347 * 28"}, "9716", True, 3)]
    r = client.post("/api/chat", json={"text": "Kolik je 347 krát 28?"}).json()
    assert r["tools"] == [{"name": "calculate", "input": {"expression": "347 * 28"},
                           "result": "9716", "ok": True}]
    [entry] = _log_entries(client)
    assert entry["tools"][0]["result"] == "9716" and entry["tools"][0]["ms"] == 3
    assert entry["timings_ms"]["tools"] == 3


def test_no_tools_key_without_tool_calls(client, fake):
    r = client.post("/api/chat", json={"text": "Ahoj"}).json()
    assert "tools" not in r
    assert "tools" not in _log_entries(client)[0]


def test_blocked_tool_result_hides_tools_and_reply(client, fake):
    from app.tools import ToolCall
    fake.reply = "[happy] Tady to máš."
    fake.tools = [ToolCall("get_weather", {"day": "now"}, "Praha: bomba", True, 1)]
    r = client.post("/api/chat", json={"text": "Jaké je počasí?"}).json()
    assert r["filtered"] == "output" and "tools" not in r
    assert _log_entries(client)[0]["tools"]  # the parent can still see what happened


def test_same_reply_is_spoken_once_then_cached(client, fake):
    for _ in range(2):
        r = client.post("/api/chat", json={"text": "Vtip!", "speak": True}).json()
        assert base64.b64decode(r["audio_base64"]) == b"ID3-fake-mp3"
    assert len(fake.speak_calls) == 1
    first, second = _log_entries(client)
    assert first["tts_chars"] == len(fake.reply) and "tts_chars" not in second


def test_reply_audio_cache_keeps_newest_files(client, fake, monkeypatch):
    monkeypatch.setattr("app.assistant.TTS_CACHE_MAX_FILES", 2)
    for i in range(4):
        fake.reply = f"Odpověď číslo {i}."
        client.post("/api/chat", json={"text": f"Otázka {i}", "speak": True})
    assert len(list((client.app.state.assistant.settings.cache_dir / "tts").glob("*.mp3"))) == 2


def test_text_only_reply_can_be_read_aloud_later(client, fake):
    r = client.post("/api/chat", json={"text": "Ahoj", "speak": False}).json()
    assert "audio_base64" not in r and fake.speak_calls == []
    spoken = client.post("/api/speak", json={"reply_id": r["reply_id"]}).json()
    assert base64.b64decode(spoken["audio_base64"]) == b"ID3-fake-mp3"
    assert fake.speak_calls == [(fake.reply, "cs")]
    entry = _log_entries(client)[-1]
    assert entry["input_mode"] == "read_aloud" and entry["counted"] is False


def test_read_aloud_only_speaks_this_sessions_replies(make_client, fake):
    a, b = make_client(), make_client()
    r = a.post("/api/chat", json={"text": "Ahoj", "speak": False}).json()
    assert b.post("/api/speak", json={"reply_id": r["reply_id"]}).status_code == 404
    assert a.post("/api/speak", json={"reply_id": "made-up"}).status_code == 404
    assert fake.speak_calls == []


def test_no_read_aloud_without_elevenlabs(make_client, fake):
    c = make_client(elevenlabs_api_key="", elevenlabs_voice_id="")
    assert "reply_id" not in c.post("/api/chat", json={"text": "Ahoj"}).json()


def test_drawn_picture_is_returned_and_logged(client, fake):
    from app.tools import ToolCall
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle r="5"/></svg>'
    fake.reply = "[happy] Tady je kolečko!"
    fake.tools = [ToolCall("draw_picture", {"title": "kolečko"}, "shown", True, 1, picture=svg)]
    r = client.post("/api/chat", json={"text": "Nakresli kolečko"}).json()
    assert r["tools"] == [{"name": "draw_picture", "input": {"title": "kolečko"},
                           "result": "shown", "ok": True, "picture": svg}]
    assert _log_entries(client)[0]["tools"][0]["picture"] == svg


def test_tune_is_returned_and_logged(client, fake):
    from app.tools import ToolCall
    tune = {"title": "Rolničky", "tempo": 120, "notes": [[64, 1.0], [None, 0.5]]}
    fake.reply = "[happy] Cinky linky!"
    fake.tools = [ToolCall("play_music", {"title": "Rolničky", "song": "jingle-bells"},
                           "playing", True, 1, music=tune)]
    r = client.post("/api/chat", json={"text": "Zahraj Rolničky"}).json()
    assert r["tools"] == [{"name": "play_music",
                           "input": {"title": "Rolničky", "song": "jingle-bells"},
                           "result": "playing", "ok": True, "music": tune}]
    assert _log_entries(client)[0]["tools"][0]["music"] == tune


def test_sounds_are_returned_and_logged(client, fake):
    from app.tools import ToolCall
    sound = {"guess": False, "sounds": [{"id": "cow", "emoji": "🐄", "cs": "kráva",
                                         "en": "cow", "url": None}]}
    fake.reply = "[happy] Poslouchej!"
    fake.tools = [ToolCall("play_sound", {"sounds": ["cow"]}, "playing", True, 1, sound=sound)]
    r = client.post("/api/chat", json={"text": "Jak dělá kráva?"}).json()
    assert r["tools"] == [{"name": "play_sound", "input": {"sounds": ["cow"]},
                           "result": "playing", "ok": True, "sound": sound}]
    assert _log_entries(client)[0]["tools"][0]["sound"] == sound



def test_word_game_plays_without_claude_and_claude_comments_the_end(client, fake):
    from app.games.word_game import WordGame
    from app.tools import ToolCall
    client.post("/api/chat", json={"text": "Šibenice"})
    move = lambda letter: client.post("/api/game/move", json={"move": {"letter": letter}})
    assert move("a").status_code == 409  # no game yet
    [slot] = {id(g): g for g in fake.games_seen}.values()
    slot.game = WordGame("pes", "zvíře")
    fake.tools = [ToolCall("word_game", {"hint": "zvíře", "letters": 3}, "opens", True, 1,
                           game=slot.game.for_page())]

    for letter in "PX":
        r = move(letter)
        assert r.status_code == 200
    assert r.json()["game"]["board"] == ["P", None, None] and r.json()["game"]["bubbles"] == 7
    assert move("?!").status_code == 400
    assert len(fake.think_calls) == 1  # guessing never calls Claude

    fake.reply = "[caring] Skoro! Bylo to slovo pes. Další kolo?"
    r = client.post("/api/game/end", json={"language": "cs"}).json()
    assert r["reply"].startswith("Skoro")
    history, note = fake.think_calls[-1]
    assert "closed the game" in note and "PES" in note
    assert _log_entries(client)[-1]["input_mode"] == "game"
    assert client.post("/api/game/end", json={}).status_code == 409  # already reported


def test_word_game_board_is_returned_and_the_game_belongs_to_the_session(client, fake):
    from app.tools import ToolCall
    board = {"hint": "zvíře", "board": [None, None, None], "bubbles": 8}
    fake.reply = "[silly] Hádej!"
    fake.tools = [ToolCall("word_game", {"action": "start", "letters": 3}, "started", True, 1,
                           game=board)]
    r = client.post("/api/chat", json={"text": "Šibenice"}).json()
    assert r["tools"][0]["game"] == board
    client.post("/api/chat", json={"text": "A"})
    assert fake.games_seen[0] is fake.games_seen[1]
    client.post("/api/reset")
    client.post("/api/chat", json={"text": "B"})
    assert fake.games_seen[2] is not fake.games_seen[0]


def test_menu_games_start_and_end_without_claude(client, fake):
    assert set(client.get("/api/config").json()["games"]) == {"word_game", "memory_game", "pong"}
    r = client.post("/api/game/start", json={"kind": "memory_game", "options": {"level": "normal"},
                                             "language": "cs"})
    assert r.status_code == 200 and r.json()["game"]["level"] == "normal"
    assert not any(r.json()["game"]["cards"])
    assert client.post("/api/game/move", json={"move": {"card": 0}}).status_code == 200
    r = client.post("/api/game/end", json={"language": "cs"}).json()
    assert r["reply"].startswith("Dobře, tak zase příště") and r["emotion"] == "happy"
    entry = _log_entries(client)[-1]
    assert entry["input_mode"] == "game" and not entry["counted"] and "memory game" in entry["child"]

    r = client.post("/api/game/start", json={"kind": "word_game", "language": "en"}).json()
    assert r["game"]["kind"] == "word_game" and "word" not in r["game"]
    assert client.post("/api/game/start", json={"kind": "calculate"}).status_code == 400
    assert client.post("/api/game/start", json={"kind": "memory_game", "options": {"x": "y" * 300}}
                       ).status_code == 400
    assert fake.think_calls == []  # Claude was never asked


# ------------------------------------------------------------------ the picture on the screen

DOT = '<svg><circle cx="5" cy="5" r="5"/></svg>'


def test_the_picture_stays_with_the_conversation(client, fake):
    fake.on_think = lambda canvas: canvas.empty and canvas.draw(DOT, "tečka")
    client.post("/api/chat", json={"text": "Nakresli tečku"})
    client.post("/api/chat", json={"text": "Ať je červená"})
    first, second = fake.canvases_seen
    assert first is second and second.title == "tečka"
    fake.on_think = None
    client.post("/api/reset")
    client.post("/api/chat", json={"text": "Ahoj"})
    assert fake.canvases_seen[-1] is not first and fake.canvases_seen[-1].empty


def test_a_picture_the_child_never_saw_is_forgotten(client, fake):
    fake.on_think = lambda canvas: canvas.draw(DOT, "bomba")
    fake.reply = "[happy] Tady je bomba."
    r = client.post("/api/chat", json={"text": "Nakresli něco"}).json()
    assert r["filtered"] == "output"
    assert fake.canvases_seen[-1].empty

    fake.reply = "[happy] Hotovo."
    fake.fail_think = pipeline.PipelineError("down")
    client.post("/api/chat", json={"text": "Nakresli něco"})
    assert fake.canvases_seen[-1].empty


def test_the_easel_shows_the_picture_and_undoes_it(client, fake):
    assert client.get("/api/picture").json() == {"picture": None, "title": "", "can_undo": False}
    assert client.post("/api/picture/undo").status_code == 409
    fake.on_think = lambda canvas: canvas.draw(DOT, "tečka")
    client.post("/api/chat", json={"text": "Nakresli tečku"})
    fake.on_think = lambda canvas: canvas.edit({"change": [{"id": "s1", "fill": "red"}]})
    client.post("/api/chat", json={"text": "Ať je červená"})
    shown = client.get("/api/picture").json()
    assert 'fill="red"' in shown["picture"] and shown["can_undo"]

    undone = client.post("/api/picture/undo").json()
    assert undone["title"] == "tečka" and "red" not in undone["picture"]
    assert len(fake.think_calls) == 2  # no Claude call
    assert client.post("/api/picture/undo").json() == {"picture": None, "title": "",
                                                       "can_undo": False}
    assert client.post("/api/picture/undo").status_code == 409
    canvas = fake.canvases_seen[-1]
    assert "pressed the undo button 2 times" in canvas.for_claude()


def test_config_says_which_personas_have_an_easel(client):
    found = {p["id"]: p for p in client.get("/api/config").json()["personas"]}
    assert found["painter"]["easel"] is True and found["bublina"]["easel"] is False
