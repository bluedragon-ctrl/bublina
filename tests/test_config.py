from app.config import Settings, load_lines, load_system_prompt


def test_from_env_reads_values_and_defaults(monkeypatch, tmp_path):
    for k in ["DEFAULT_INPUT", "DEFAULT_REPLY", "MAX_TURNS_PER_DAY", "COUNT_BLOCKED_TURNS", "LANGUAGE"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEFAULT_INPUT", "TEXT")
    monkeypatch.setenv("DEFAULT_REPLY", "nonsense")
    monkeypatch.setenv("MAX_TURNS_PER_DAY", "7")
    monkeypatch.setenv("COUNT_BLOCKED_TURNS", "false")
    s = Settings.from_env(tmp_path / "missing.env")
    assert s.default_input == "text"
    assert s.default_reply == "spoken"  # invalid -> default
    assert s.max_turns_per_day == 7
    assert s.count_blocked_turns is False
    assert s.language == "cs"


def test_system_prompt_substitutes_name():
    prompt = load_system_prompt(Settings(assistant_name="Kapka"))
    assert prompt.startswith("You are Kapka, a friendly, playful helper")
    assert "{ASSISTANT_NAME}" not in prompt


def test_fixed_lines_exist_in_both_languages():
    lines = load_lines(Settings())
    keys = {"error", "goodbye", "redirect", "fallback", "not_heard"}
    assert keys <= set(lines["cs"]) and keys <= set(lines["en"])
    assert lines["en"]["goodbye"] == "Time for a break, see you tomorrow!"
    assert lines["en"]["error"] == "Oops, my ears got tangled, try again!"


def test_weather_settings(monkeypatch, tmp_path):
    monkeypatch.setenv("WEATHER_PLACE", " Brno ")
    monkeypatch.setenv("WEATHER_LATITUDE", "49,19")  # Czech decimal comma is fine
    monkeypatch.setenv("WEATHER_LONGITUDE", "16.61")
    s = Settings.from_env(tmp_path / "missing.env")
    assert (s.weather_place, s.weather_latitude, s.weather_longitude) == ("Brno", 49.19, 16.61)
    monkeypatch.setenv("WEATHER_LATITUDE", "")
    monkeypatch.setenv("WEATHER_LONGITUDE", "nonsense")
    s = Settings.from_env(tmp_path / "missing.env")
    assert s.weather_latitude is None and s.weather_longitude is None


def test_encyclopedia_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("ENCYCLOPEDIA", raising=False)
    monkeypatch.delenv("WIKIPEDIA_USER_AGENT", raising=False)
    s = Settings.from_env(tmp_path / "missing.env")
    assert s.encyclopedia_enabled is True
    assert s.wikipedia_user_agent.startswith("Bublina/")
    monkeypatch.setenv("ENCYCLOPEDIA", "false")
    monkeypatch.setenv("WIKIPEDIA_USER_AGENT", " MyBot/2.0 (me@example.com) ")
    s = Settings.from_env(tmp_path / "missing.env")
    assert s.encyclopedia_enabled is False
    assert s.wikipedia_user_agent == "MyBot/2.0 (me@example.com)"
