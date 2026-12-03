"""What the sky behind Bublina looks like right now: time of day and weather.

No AI involved: the time of day comes from today's real sunrise and sunset, the
weather from the same Open-Meteo forecast the weather tool uses (and its cache).
Without weather settings, or when Open-Meteo can't be reached, it falls back to
the clock and a clear sky, so the page always gets an answer.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

from . import tools
from .config import Settings

PHASES = ("dawn", "day", "dusk", "night")
WEATHERS = ("clear", "cloudy", "fog", "rain", "snow", "storm")
TWILIGHT = timedelta(minutes=45)  # dawn and dusk last from 45 min before to 45 min after
CLOCK_SUNRISE, CLOCK_SUNSET = time(7, 0), time(18, 0)  # rough fallback without a location

# WMO weather codes → what the sky shows.
_GROUPS = {
    "clear": (0, 1),
    "cloudy": (2, 3),
    "fog": (45, 48),
    "rain": (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82),
    "snow": (71, 73, 75, 77, 85, 86),
    "storm": (95, 96, 99),
}
_CODE_TO_GROUP = {code: group for group, codes in _GROUPS.items() for code in codes}


def weather_group(code) -> str:
    try:
        return _CODE_TO_GROUP.get(int(code), "clear")
    except (TypeError, ValueError):
        return "clear"


def phase_at(now: datetime, sunrise: datetime, sunset: datetime) -> str:
    if sunrise - TWILIGHT <= now < sunrise + TWILIGHT:
        return "dawn"
    if sunrise + TWILIGHT <= now < sunset - TWILIGHT:
        return "day"
    if sunset - TWILIGHT <= now < sunset + TWILIGHT:
        return "dusk"
    return "night"


def _clock_phase(now: datetime) -> str:
    day = now.date()
    return phase_at(now, datetime.combine(day, CLOCK_SUNRISE, now.tzinfo),
                    datetime.combine(day, CLOCK_SUNSET, now.tzinfo))


def sky_state(settings: Settings, now: datetime | None = None) -> dict:
    """{"phase": dawn|day|dusk|night, "weather": clear|cloudy|fog|rain|snow|storm,
    "source": "live" (sunrise/sunset and weather from Open-Meteo) or "clock"}."""
    now = now or tools.now_in(settings)
    fallback = {"phase": _clock_phase(now), "weather": "clear", "source": "clock"}
    if not tools.weather_available(settings):
        return fallback
    try:
        data = tools._fetch_forecast(settings)
        daily = data["daily"]
        i = daily["time"].index(now.date().isoformat())
        sunrise = datetime.fromisoformat(daily["sunrise"][i]).replace(tzinfo=now.tzinfo)
        sunset = datetime.fromisoformat(daily["sunset"][i]).replace(tzinfo=now.tzinfo)
        code = data["current"]["weather_code"]
    except (tools.ToolError, KeyError, IndexError, TypeError, ValueError):
        return fallback
    return {"phase": phase_at(now, sunrise, sunset), "weather": weather_group(code), "source": "live"}
