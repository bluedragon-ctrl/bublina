import dataclasses
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from app import sky, tools
from app.config import Settings

PRAGUE = ZoneInfo("Europe/Prague")


def at(hh, mm=0, day=3):
    return datetime(2026, 12, day, hh, mm, tzinfo=PRAGUE)


FORECAST = {
    "current": {"weather_code": 61},
    "daily": {"time": ["2026-12-03", "2026-12-04", "2026-12-05"],
              "sunrise": ["2026-12-03T07:31", "2026-12-04T07:32", "2026-12-05T07:34"],
              "sunset": ["2026-12-03T16:00", "2026-12-04T16:00", "2026-12-05T15:59"]},
}


@pytest.fixture
def s():
    return Settings(weather_place="Praha", weather_latitude=50.08, weather_longitude=14.42,
                    timezone="Europe/Prague", language="cs")


@pytest.fixture(autouse=True)
def _fresh_weather_cache():
    tools.clear_weather_cache()
    yield
    tools.clear_weather_cache()


@pytest.mark.parametrize("code, group", [
    (0, "clear"), (1, "clear"), (2, "cloudy"), (3, "cloudy"), (45, "fog"), (48, "fog"),
    (53, "rain"), (65, "rain"), (81, "rain"), (73, "snow"), (86, "snow"), (95, "storm"), (99, "storm"),
    (None, "clear"), ("x", "clear"), (12345, "clear"),
])
def test_weather_group(code, group):
    assert sky.weather_group(code) == group


@pytest.mark.parametrize("now, phase", [
    (at(6, 0), "night"), (at(6, 46), "dawn"), (at(7, 31), "dawn"), (at(8, 16), "day"),
    (at(12, 0), "day"), (at(15, 15), "dusk"), (at(16, 44), "dusk"), (at(16, 45), "night"), (at(23, 0), "night"),
])
def test_phase_follows_the_real_sun(now, phase):
    sunrise, sunset = at(7, 31), at(16, 0)
    assert sky.phase_at(now, sunrise, sunset) == phase


@respx.mock
def test_live_sky_uses_sunrise_sunset_and_current_weather(s):
    route = respx.get(tools.WEATHER_URL).mock(return_value=httpx.Response(200, json=FORECAST))
    assert sky.sky_state(s, at(15, 30)) == {"phase": "dusk", "weather": "rain", "source": "live"}
    assert sky.sky_state(s, at(12, 0, day=4))["phase"] == "day"
    assert "sunrise" in route.calls.last.request.url.params["daily"]
    assert route.call_count == 1  # shares the weather tool's cache


@respx.mock
def test_sky_and_weather_tool_share_one_request(s):
    route = respx.get(tools.WEATHER_URL).mock(return_value=httpx.Response(200, json=FORECAST))
    sky.sky_state(s, at(12))
    tools._fetch_forecast(s)
    assert route.call_count == 1


def test_without_weather_settings_the_clock_decides(s):
    off = dataclasses.replace(s, weather_latitude=None)
    assert sky.sky_state(off, at(12)) == {"phase": "day", "weather": "clear", "source": "clock"}
    assert sky.sky_state(off, at(22))["phase"] == "night"
    assert sky.sky_state(off, at(7))["phase"] == "dawn"


@respx.mock
@pytest.mark.parametrize("response", [
    httpx.Response(500), httpx.Response(200, text="nonsense"),
    httpx.Response(200, json={"current": {}, "daily": {}}),
    httpx.Response(200, json={**FORECAST, "daily": {**FORECAST["daily"], "time": ["2020-01-01"]}}),
])
def test_bad_answers_fall_back_to_the_clock(s, response):
    respx.get(tools.WEATHER_URL).mock(return_value=response)
    assert sky.sky_state(s, at(12)) == {"phase": "day", "weather": "clear", "source": "clock"}


@respx.mock
def test_unreachable_weather_falls_back_to_the_clock(s):
    respx.get(tools.WEATHER_URL).mock(side_effect=httpx.ConnectTimeout("slow"))
    assert sky.sky_state(s, at(23))["source"] == "clock"


def test_sky_endpoint(client):
    body = client.get("/api/sky").json()
    assert body["phase"] in sky.PHASES and body["weather"] in sky.WEATHERS
    assert set(body) == {"phase", "weather", "source"}  # nothing about the location
