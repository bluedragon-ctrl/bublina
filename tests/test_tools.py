import dataclasses
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from app import tools
from app.config import Settings

TODAY = date(2026, 12, 3)


@pytest.fixture
def s():
    return Settings(weather_place="Praha", weather_latitude=50.08, weather_longitude=14.42,
                    timezone="Europe/Prague", language="cs")


@pytest.fixture(autouse=True)
def _fresh_weather_cache():
    tools.clear_weather_cache()
    yield
    tools.clear_weather_cache()


# ------------------------------------------------------------------ calculator


@pytest.mark.parametrize("expr, expected", [
    ("347 * 28", "9716"),
    ("125 // 7", "17"),
    ("125 % 7", "6"),
    ("7 / 2", "3.5"),
    ("1 / 3", "0.3333333333"),
    ("20 / 100 * 350", "70"),
    ("0.1 + 0.2", "0.3"),
    ("2 ** 10", "1024"),
    ("-(3 - 10)", "7"),
    ("12 × 3", "36"),
    ("84 : 4", "21"),
    ("84 ÷ 4", "21"),
    ("2^5", "32"),
    ("sqrt(144)", "12"),
    ("round(3.14159, 2)", "3.14"),
    ("max(3, 9, 4) - min(3, 9, 4)", "6"),
    ("floor(7.9) + ceil(0.1)", "8"),
    ("pi * 2", "6.283185307"),
    ("days_until(24, 12)", "21"),
    ("days_until(3, 12)", "0"),
    ("days_until(1, 1)", "29"),
    ("days_until(1, 9, 2027)", "272"),
])
def test_calculate(expr, expected):
    assert tools.calculate(expr, TODAY) == expected


@pytest.mark.parametrize("expr", [
    "", "1 / 0", "5 % 0", "9 ** 9 ** 9", "10 ** 200", "__import__('os').system('ls')",
    "open('x')", "abc", "2 +", "(1).__class__", "[1, 2]", "'a' * 3", "True + 1",
    "sqrt(-1)", "(-8) ** (1 / 3)", "days_until(31, 2)", "random(1, 2.5)", "random(0, 10 ** 12)",
    "sqrt(x=4)", "1" * 300,
])
def test_calculate_rejects(expr):
    with pytest.raises(tools.ToolError):
        tools.calculate(expr, TODAY)


def test_random_is_in_range_and_order_does_not_matter(monkeypatch):
    seen = {int(tools.calculate("random(1, 6)")) for _ in range(300)}
    assert seen == {1, 2, 3, 4, 5, 6}
    assert tools.calculate("random(5, 5)") == "5"
    assert 1 <= int(tools.calculate("random(6, 1)")) <= 6


def test_run_never_raises_and_reports_errors(s):
    ok = tools.run("calculate", {"expression": "6 * 7"}, s)
    assert (ok.name, ok.result, ok.ok) == ("calculate", "42", True)
    bad = tools.run("calculate", {"expression": "1/0"}, s)
    assert bad.ok is False and bad.result.startswith("error:")
    assert tools.run("rm_rf", {}, s).ok is False
    assert tools.run("calculate", "not a dict", s).ok is False
    assert set(ok.as_dict()) == {"name", "input", "result", "ok", "ms"}


def test_run_counts_days_from_local_today(s, monkeypatch):
    fixed = datetime(2026, 12, 23, 23, 30, tzinfo=ZoneInfo("Europe/Prague"))
    monkeypatch.setattr(tools, "now_in", lambda settings: fixed)
    assert tools.run("calculate", {"expression": "days_until(24, 12)"}, s).result == "1"


# ------------------------------------------------------------------ date line


def test_date_line():
    now = datetime(2026, 12, 3, 14, 5, tzinfo=ZoneInfo("Europe/Prague"))
    line = tools.date_line(Settings(timezone="Europe/Prague"), now)
    assert line == "Right now it is Thursday, 3 December 2026, 14:05 local time (Europe/Prague)."


def test_date_line_survives_unknown_time_zone():
    assert "Right now it is" in tools.date_line(Settings(timezone="Mars/Olympus"))


# ------------------------------------------------------------------ weather

FORECAST = {
    "current": {"temperature_2m": 2.4, "apparent_temperature": -1.2, "precipitation": 0.0,
                "weather_code": 3, "wind_speed_10m": 11.6},
    "daily": {"weather_code": [3, 73, 61], "temperature_2m_max": [4.1, 1.2, 6.0],
              "temperature_2m_min": [-0.6, -3.4, 2.0],
              "precipitation_probability_max": [10, 80, 60], "wind_speed_10m_max": [15.0, 22.4, 9.0]},
}


@respx.mock
def test_weather_tomorrow_in_czech(s):
    route = respx.get(tools.WEATHER_URL).mock(return_value=httpx.Response(200, json=FORECAST))
    text = tools.get_weather(s, "tomorrow")
    assert text == ("Praha, zítra: sněžení, nejníž -3 °C, nejvýš 1 °C, šance na srážky 80 %, "
                    "vítr až 22 km/h")
    params = route.calls.last.request.url.params
    assert params["latitude"] == "50.08" and params["longitude"] == "14.42"
    assert params["timezone"] == "Europe/Prague"


@respx.mock
def test_weather_now_in_english(s):
    respx.get(tools.WEATHER_URL).mock(return_value=httpx.Response(200, json=FORECAST))
    text = tools.get_weather(dataclasses.replace(s, language="en"), "now")
    assert text.startswith("Praha, now: overcast, 2 °C (feels like -1 °C)")


@respx.mock
def test_weather_is_cached(s):
    route = respx.get(tools.WEATHER_URL).mock(return_value=httpx.Response(200, json=FORECAST))
    tools.get_weather(s, "today")
    tools.get_weather(s, "tomorrow")
    assert route.call_count == 1


@respx.mock
@pytest.mark.parametrize("response", [
    httpx.Response(500, text="boom"),
    httpx.Response(200, text="not json"),
    httpx.Response(200, json={"daily": {}}),
])
def test_weather_errors_become_tool_errors(s, response):
    respx.get(tools.WEATHER_URL).mock(return_value=response)
    call = tools.run("get_weather", {"day": "today"}, s)
    assert call.ok is False and call.result.startswith("error:")


@respx.mock
def test_weather_timeout(s):
    respx.get(tools.WEATHER_URL).mock(side_effect=httpx.ConnectTimeout("slow"))
    assert tools.run("get_weather", {"day": "now"}, s).ok is False


def test_weather_tool_only_offered_when_configured(s):
    assert [t["name"] for t in tools.definitions(s)] == ["calculate", "get_weather"]
    off = dataclasses.replace(s, weather_latitude=None)
    assert [t["name"] for t in tools.definitions(off)] == ["calculate"]
    assert tools.run("get_weather", {"day": "now"}, off).ok is False
    assert "Praha" in tools.definitions(s)[1]["description"]
