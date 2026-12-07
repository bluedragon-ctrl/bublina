import dataclasses
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from app import drawing, music, sounds, tools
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
        "calculate", "get_weather", "lookup_encyclopedia", "draw_picture", "edit_picture", "play_music", "play_sound", "word_game", "memory_game", "pong"]
    off = dataclasses.replace(s, weather_latitude=None)
    assert [t["name"] for t in tools.definitions(off)] == [
        "calculate", "lookup_encyclopedia", "draw_picture", "edit_picture", "play_music", "play_sound", "word_game", "memory_game", "pong"]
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


# ------------------------------------------------------------------ drawing

SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'


def test_clean_svg_keeps_simple_shapes():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="500">'
           '<g transform="translate(10, 5) rotate(45)">'
           '<circle cx="50" cy="50" r="30" fill="Orange" stroke="#333" stroke-width="2"/>'
           '<path d="M10 10 L 20 20 Q 30 5 40 20 Z" fill="none" stroke-linecap="round"/></g>'
           '<polygon points="1,2 3,4 5,6" fill="pink"/></svg>')
    assert tools.clean_svg(svg) == (
        SVG_OPEN + '<g transform="translate(10, 5) rotate(45)">'
        '<circle cx="50" cy="50" r="30" fill="orange" stroke="#333" stroke-width="2"/>'
        '<path d="M10 10 L 20 20 Q 30 5 40 20 Z" fill="none" stroke-linecap="round"/></g>'
        '<polygon points="1,2 3,4 5,6" fill="pink"/></svg>')


@pytest.mark.parametrize("example", [tools.EXAMPLE_CAT, tools.EXAMPLE_HOUSE])
def test_drawing_examples_are_clean_and_detailed(example):
    # Claude copies the examples' style, so they must pass the cleaner unchanged
    # and show the 15-30 shapes the description asks for.
    clean = tools.clean_svg(example)
    shapes = clean.count("/>")
    assert 15 <= shapes <= 30
    assert clean.count("<") - clean.count("</") - 1 == shapes  # nothing was dropped
    description = next(t["description"] for t in tools.definitions(Settings())
                       if t["name"] == "draw_picture")
    assert example in description


def test_clean_svg_works_without_namespace():
    assert tools.clean_svg('<svg><rect x="1" y="2" width="3" height="4"/></svg>') == (
        SVG_OPEN + '<rect x="1" y="2" width="3" height="4"/></svg>')


@pytest.mark.parametrize("bad", [
    '<script>alert(1)</script>',
    '<circle cx="5" cy="5" r="5" onload="alert(1)"/>',
    '<circle cx="5" cy="5" r="5" style="fill:url(javascript:alert(1))"/>',
    '<circle cx="5" cy="5" r="5" fill="url(#x)"/>',
    '<circle cx="5" cy="5" r="javascript:alert(1)"/>',
    '<a href="javascript:alert(1)"><circle cx="5" cy="5" r="5"/></a>',
    '<image href="https://example.com/x.png" width="10" height="10"/>',
    '<foreignObject><div xmlns="http://www.w3.org/1999/xhtml">hi</div></foreignObject>',
    '<use xmlns:xlink="http://www.w3.org/1999/xlink" xlink:href="#a"/>',
    '<text x="1" y="1">hello</text>',
    '<circle cx="5" cy="5" r="5" transform="matrix(1 0 0 1 0 0) url(x)"/>',
    '<path d="M0 0 L10 10 url(x)"/>',
])
def test_clean_svg_drops_anything_unsafe(bad):
    svg = f'<svg viewBox="0 0 100 100"><rect x="0" y="0" width="9" height="9"/>{bad}</svg>'
    clean = tools.clean_svg(svg)
    for word in ("script", "javascript", "href", "url", "style", "on", "image", "foreign",
                 "text", "hello", "use", "matrix", "example"):
        assert word not in clean.replace("xmlns", "").replace("round", ""), word
    assert '<rect x="0" y="0" width="9" height="9"/>' in clean


@pytest.mark.parametrize("svg, message", [
    ("", "empty"),
    ("<svg>" + "<circle/>" * (tools.MAX_SVG_CHARS // 9 + 1) + "</svg>", "too big"),
    ('<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg>&a;</svg>', "<!"),
    ("<svg><circle", "not valid"),
    ("<html><circle/></html>", "<svg>"),
    ("<svg><text>hi</text></svg>", "no shapes"),
    ("<svg>" + '<circle r="1"/>' * (tools.MAX_PICTURE_ELEMENTS + 1) + "</svg>", "too detailed"),
    ("<svg><g><g><g><g><g><circle r='1'/></g></g></g></g></g></svg>", "nested"),
])
def test_clean_svg_rejects(svg, message):
    with pytest.raises(drawing.PictureError, match=message):
        tools.clean_svg(svg)


def test_run_draw_picture_returns_clean_picture(s):
    call = tools.run("draw_picture", {"title": "  slunce  ",
                                      "svg": '<svg><circle cx="50" cy="50" r="20" fill="gold"/></svg>'}, s)
    assert call.ok and call.input == {"title": "slunce"}
    assert call.picture == SVG_OPEN + '<circle cx="50" cy="50" r="20" fill="gold"/></svg>'
    assert "screen" in call.result
    assert call.as_dict()["picture"] == call.picture
    assert "picture" not in tools.run("calculate", {"expression": "1+1"}, s).as_dict()


def test_run_draw_picture_reports_bad_svg(s):
    call = tools.run("draw_picture", {"title": "x", "svg": "<svg><circle"}, s)
    assert call.ok is False and call.result.startswith("error:") and call.picture is None


def test_drawing_can_be_turned_off(s):
    off = dataclasses.replace(s, drawing_enabled=False)
    assert "draw_picture" not in [t["name"] for t in tools.definitions(off)]
    assert tools.run("draw_picture", {"title": "x", "svg": "<svg><circle r='1'/></svg>"},
                     off).ok is False


# ------------------------------------------------------------------ music


def test_run_play_music_plays_a_known_song(s):
    call = tools.run("play_music", {"title": "Bratře Kubo", "song": "bratre-kubo"}, s)
    assert call.ok and call.input == {"title": "Bratře Kubo", "song": "bratre-kubo"}
    assert call.music["title"] == "Bratře Kubo" and call.music["tempo"] == 110
    assert call.music["notes"][:3] == [[65, 1.0], [67, 1.0], [69, 1.0]]  # F4 G4 A4
    assert "playing" in call.result
    assert call.as_dict()["music"] == call.music
    assert "music" not in tools.run("calculate", {"expression": "1+1"}, s).as_dict()


def test_run_play_music_plays_a_new_tune(s):
    call = tools.run("play_music", {"title": "?", "notes": " C4/4 E4  G4/2 ", "tempo": 500}, s)
    assert call.ok and call.input == {"title": "?", "notes": "C4/4 E4 G4/2", "tempo": 200}
    assert call.music["notes"] == [[60, 1.0], [64, 1.0], [67, 2.0]]


@pytest.mark.parametrize("tool_input, message", [
    ({"title": "x", "song": "baby-shark"}, "unknown song"),
    ({"title": "x"}, "give a song or notes"),
    ({"title": "x", "notes": "C4/4 X9"}, "can't read note"),
    ({"title": "x", "notes": "C4/1 " * 20, "tempo": 50}, "too long"),
])
def test_run_play_music_reports_bad_tunes(s, tool_input, message):
    call = tools.run("play_music", tool_input, s)
    assert call.ok is False and message in call.result and call.music is None


def test_music_can_be_turned_off(s):
    off = dataclasses.replace(s, music_enabled=False)
    assert "play_music" not in [t["name"] for t in tools.definitions(off)]
    assert tools.run("play_music", {"title": "x", "song": "twinkle"}, off).ok is False


def test_music_tool_lists_the_songbook(s):
    [tool] = [t for t in tools.definitions(s) if t["name"] == "play_music"]
    assert tool["input_schema"]["properties"]["song"]["enum"] == list(music.songbook())
    assert "bratre-kubo = Bratře Kubo / Frère Jacques" in tool["description"]


# ------------------------------------------------------------------ sounds


def test_run_play_sound_plays_sounds_in_order(s):
    call = tools.run("play_sound", {"sounds": ["cow", "rain"]}, s)
    assert call.ok and call.input == {"sounds": ["cow", "rain"]}
    assert call.sound["guess"] is False
    assert [x["id"] for x in call.sound["sounds"]] == ["cow", "rain"]
    cow = call.sound["sounds"][0]
    assert (cow["emoji"], cow["cs"], cow["en"]) == ("🐄", "kráva", "cow")
    assert "url" in cow  # a recording's URL, or None when the browser synthesizes it
    assert "cow, rain" in call.result
    assert call.as_dict()["sound"] == call.sound
    assert "sound" not in tools.run("calculate", {"expression": "1+1"}, s).as_dict()


def test_run_play_sound_guessing_game(s):
    call = tools.run("play_sound", {"sounds": "owl", "guess": True}, s)
    assert call.ok and call.sound["guess"] is True and call.input == {"sounds": ["owl"], "guess": True}


@pytest.mark.parametrize("tool_input, message", [
    ({}, "give one to four sounds"),
    ({"sounds": []}, "give one to four sounds"),
    ({"sounds": ["cow"] * 5}, "too many sounds"),
    ({"sounds": ["unicorn"]}, "unknown sound 'unicorn'; known sounds: cow, pig"),
])
def test_run_play_sound_reports_bad_input(s, tool_input, message):
    call = tools.run("play_sound", tool_input, s)
    assert call.ok is False and message in call.result and call.sound is None


def test_sounds_can_be_turned_off(s):
    off = dataclasses.replace(s, sounds_enabled=False)
    assert "play_sound" not in [t["name"] for t in tools.definitions(off)]
    assert tools.run("play_sound", {"sounds": ["cow"]}, off).ok is False


def test_sound_tool_lists_the_catalogue(s):
    [tool] = [t for t in tools.definitions(s) if t["name"] == "play_sound"]
    items = tool["input_schema"]["properties"]["sounds"]["items"]
    assert items["enum"] == list(sounds.catalogue())
    assert "cow = kráva / cow" in tool["description"]
