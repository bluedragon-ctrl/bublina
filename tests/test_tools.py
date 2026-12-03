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
    tools.clear_encyclopedia_cache()
    yield
    tools.clear_weather_cache()
    tools.clear_encyclopedia_cache()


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
    ("is_prime(97)", "yes"),
    ("is_prime(91)", "no"),
    ("is_prime(2)", "yes"),
    ("is_prime(1)", "no"),
    ("gcd(12, 18)", "6"),
    ("lcm(4, 6, 10)", "60"),
    ("times_table(7)", "7, 14, 21, 28, 35, 42, 49, 56, 63, 70"),
    ("times_table(3, 12)", "3, 6, 9, 12, 15, 18, 21, 24, 27, 30, 33, 36"),
    ('convert(2.5, "km", "m")', "2500"),
    ('convert(3, "dkg", "g")', "30"),
    ('convert(0.3, "l", "dl")', "3"),
    ('convert(90, "min", "h")', "1.5"),
    ('convert(1, "ha", "m²")', "10000"),
    ('convert(100, "C", "F")', "212"),
    ('convert(5, "km", "m") * 2', "10000"),
])
def test_calculate(expr, expected):
    assert tools.calculate(expr, TODAY) == expected


@pytest.mark.parametrize("expr", [
    "", "1 / 0", "5 % 0", "9 ** 9 ** 9", "10 ** 200", "__import__('os').system('ls')",
    "open('x')", "abc", "2 +", "(1).__class__", "[1, 2]", "'a' * 3", "True + 1",
    "sqrt(-1)", "(-8) ** (1 / 3)", "days_until(31, 2)", "random(1, 2.5)", "random(0, 10 ** 12)",
    "sqrt(x=4)", "1" * 300,
    "is_prime(2.5)", "is_prime(-3)", "is_prime(10 ** 13)", "gcd(1.5, 3)", "times_table(5, 100)",
    'convert(1, "kg", "m")', 'convert("1", "km", "m")', 'convert(1, "verylongunitname", "m")',
    'sqrt("4")', 'times_table(2) + 1',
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
    assert [t["name"] for t in tools.definitions(s)] == [
        "calculate", "get_weather", "lookup_encyclopedia"]
    off = dataclasses.replace(s, weather_latitude=None)
    assert [t["name"] for t in tools.definitions(off)] == ["calculate", "lookup_encyclopedia"]
    assert tools.run("get_weather", {"day": "now"}, off).ok is False
    assert "Praha" in tools.definitions(s)[1]["description"]


# ------------------------------------------------------------------ encyclopedia

CS_SEARCH = "https://cs.wikipedia.org/w/rest.php/v1/search/page"
CS_SUMMARY = "https://cs.wikipedia.org/api/rest_v1/page/summary/"


def _search(*pages):
    return httpx.Response(200, json={"pages": [
        {"id": i, "key": key, "title": key.replace("_", " "), "description": desc}
        for i, (key, desc) in enumerate(pages)]})


def _summary(title, extract, description="", type_="standard"):
    return httpx.Response(200, json={"type": type_, "title": title,
                                      "description": description, "extract": extract})


@respx.mock
def test_encyclopedia_returns_title_description_and_extract(s):
    search = respx.get(CS_SEARCH).mock(return_value=_search(("Gepard", "druh šelmy")))
    respx.get(CS_SUMMARY + "Gepard").mock(return_value=_summary(
        "Gepard", "Gepard štíhlý je kočkovitá šelma. Je to nejrychlejší suchozemské zvíře.",
        "druh kočkovité šelmy"))
    text = tools.lookup_encyclopedia(s, "  gepard ", "cs")
    assert text == ("Gepard (druh kočkovité šelmy)\n"
                    "Gepard štíhlý je kočkovitá šelma. Je to nejrychlejší suchozemské zvíře.")
    request = search.calls.last.request
    assert request.url.params["q"] == "gepard"
    assert request.headers["User-Agent"].startswith("Bublina/")


@respx.mock
def test_encyclopedia_uses_simple_english_for_english(s):
    respx.get("https://simple.wikipedia.org/w/rest.php/v1/search/page").mock(
        return_value=_search(("Saturn", "")))
    respx.get("https://simple.wikipedia.org/api/rest_v1/page/summary/Saturn").mock(
        return_value=_summary("Saturn", "Saturn is the sixth planet from the Sun."))
    assert tools.lookup_encyclopedia(s, "Saturn", "en") == (
        "Saturn\nSaturn is the sixth planet from the Sun.")


@respx.mock
def test_encyclopedia_quotes_titles_and_skips_disambiguation(s):
    respx.get(CS_SEARCH).mock(return_value=_search(("Jaguár", ""), ("Jaguár_americký", "")))
    respx.get(CS_SUMMARY + "Jagu%C3%A1r").mock(
        return_value=_summary("Jaguár", "Jaguár může být…", type_="disambiguation"))
    respx.get(CS_SUMMARY + "Jagu%C3%A1r_americk%C3%BD").mock(
        return_value=_summary("Jaguár americký", "Jaguár americký je velká kočka."))
    assert tools.lookup_encyclopedia(s, "jaguár", "cs").startswith("Jaguár americký\n")


@respx.mock
def test_encyclopedia_skips_blocked_articles_and_drops_blocked_sentences(s):
    respx.get(CS_SEARCH).mock(return_value=_search(("Kokain", ""), ("Hrad", "")))
    kokain = respx.get(CS_SUMMARY + "Kokain")
    respx.get(CS_SUMMARY + "Hrad").mock(return_value=_summary(
        "Hrad", "Hrad je opevněná stavba. Obránci měli zbraně a luky. Na hradě žil král."))
    text = tools.lookup_encyclopedia(s, "hrad", "cs")
    assert text == "Hrad\nHrad je opevněná stavba. Na hradě žil král."
    assert not kokain.called  # skipped on its title alone


@respx.mock
def test_encyclopedia_refuses_blocked_queries_without_asking_wikipedia(s):
    search = respx.get(CS_SEARCH)
    call = tools.run("lookup_encyclopedia", {"query": "drogy", "language": "cs"}, s)
    assert call.ok is False and call.result == "error: nothing suitable found"
    assert not search.called


@respx.mock
def test_encyclopedia_nothing_found(s):
    respx.get(CS_SEARCH).mock(return_value=httpx.Response(200, json={"pages": []}))
    call = tools.run("lookup_encyclopedia", {"query": "xyzzy", "language": "cs"}, s)
    assert call.ok is False and call.result == "error: no article found"


@respx.mock
def test_encyclopedia_long_extract_is_cut_at_a_sentence(s):
    respx.get(CS_SEARCH).mock(return_value=_search(("Měsíc", "")))
    respx.get(CS_SUMMARY + "M%C4%9Bs%C3%ADc").mock(
        return_value=_summary("Měsíc", "Měsíc obíhá Zemi. " * 200))
    extract = tools.lookup_encyclopedia(s, "Měsíc", "cs").split("\n", 1)[1]
    assert len(extract) <= tools.MAX_EXTRACT_CHARS and extract.endswith("Zemi.")


@respx.mock
def test_encyclopedia_is_cached(s):
    search = respx.get(CS_SEARCH).mock(return_value=_search(("Slon", "")))
    respx.get(CS_SUMMARY + "Slon").mock(return_value=_summary("Slon", "Slon je velký."))
    tools.lookup_encyclopedia(s, "slon", "cs")
    tools.lookup_encyclopedia(s, "Slon", "cs")
    assert search.call_count == 1


@pytest.mark.parametrize("response", [
    httpx.Response(500), httpx.Response(200, text="not json"), httpx.ConnectError("down"),
])
@respx.mock
def test_encyclopedia_errors_become_tool_errors(s, response):
    route = respx.get(CS_SEARCH)
    if isinstance(response, Exception):
        route.mock(side_effect=response)
    else:
        route.mock(return_value=response)
    call = tools.run("lookup_encyclopedia", {"query": "slon", "language": "cs"}, s)
    assert call.ok is False and call.result.startswith("error: encyclopedia")


@respx.mock
def test_encyclopedia_timeout(s):
    respx.get(CS_SEARCH).mock(side_effect=httpx.ReadTimeout("slow"))
    assert tools.run("lookup_encyclopedia", {"query": "slon", "language": "cs"}, s).ok is False


def test_encyclopedia_can_be_turned_off(s):
    off = dataclasses.replace(s, encyclopedia_enabled=False)
    assert "lookup_encyclopedia" not in [t["name"] for t in tools.definitions(off)]
    assert tools.run("lookup_encyclopedia", {"query": "slon"}, off).ok is False
