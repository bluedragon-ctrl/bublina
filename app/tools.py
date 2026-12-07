"""Tools Claude can call: a calculator (with random numbers), the weather,
an encyclopedia (Wikipedia), a drawing board for pictures, a piano
for tunes (see music.py), sound effects (see sounds.py) and games the child
plays in a window (see games/).

Plain functions with no web-framework imports. Each tool returns a short
text result for Claude; a failure becomes a result with ``ok=False`` rather
than an exception, so Claude can tell the child it doesn't know.
"""
from __future__ import annotations

import ast
import functools
import math
import operator
import random
import threading
import re
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from . import drawing, games, music, personas, sounds
from .config import Settings
from .drawing import (EXAMPLE_CAT, EXAMPLE_HOUSE, MAX_PICTURE_ELEMENTS, MAX_SVG_CHARS,  # noqa: F401
                      MAX_TITLE_CHARS, Canvas, clean_svg)
from .safety import Blocklist

MAX_EXPRESSION_CHARS = 200
MAX_INT_BITS = 400          # about 120 digits: plenty for school maths
MAX_EXPONENT = 1000
MAX_RANDOM_SPAN = 1_000_000_000

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_TIMEOUT = httpx.Timeout(4.0, connect=3.0)  # a child is waiting
WEATHER_CACHE_SECONDS = 15 * 60
WEATHER_DAYS = ("now", "today", "tomorrow", "day_after_tomorrow")

# Czech questions go to Czech Wikipedia, English ones to Simple English
# Wikipedia, which is written in easier words.
WIKIPEDIA_HOSTS = {"cs": "cs.wikipedia.org", "en": "simple.wikipedia.org"}
WIKIPEDIA_TIMEOUT = httpx.Timeout(3.0, connect=2.0)
WIKIPEDIA_DEADLINE_SECONDS = 5.0   # all requests of one lookup together
WIKIPEDIA_CANDIDATES = 3           # search hits to try (skipping unsuitable ones)
WIKIPEDIA_CACHE_SECONDS = 24 * 60 * 60
WIKIPEDIA_CACHE_SIZE = 256
MAX_QUERY_CHARS = 100
MAX_EXTRACT_CHARS = 1500

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")


@dataclass
class ToolCall:
    name: str
    input: dict
    result: str
    ok: bool = True
    ms: int = 0
    picture: str | None = None  # draw_picture, edit_picture: the cleaned SVG shown on the page
    music: dict | None = None    # play_music only: {title, tempo, notes} for the page's piano
    sound: dict | None = None    # play_sound only: {guess, sounds: [...]} for the page to play
    game: dict | None = None     # games only: what the game window draws (see games/)

    def as_dict(self) -> dict:
        data = asdict(self)
        for key in ("picture", "music", "sound", "game"):
            if data[key] is None:
                del data[key]
        return data


class ToolError(Exception):
    """A tool could not answer. The message goes back to Claude."""


# ---------------------------------------------------------------- date and time


def now_in(settings: Settings) -> datetime:
    try:
        return datetime.now(ZoneInfo(settings.timezone))
    except Exception:  # unknown zone name: fall back to the machine's clock
        return datetime.now().astimezone()


def date_line(settings: Settings, now: datetime | None = None) -> str:
    """One line for the system prompt, so Claude knows today's date and time."""
    now = now or now_in(settings)
    return (f"Right now it is {WEEKDAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]} "
            f"{now.year}, {now:%H:%M} local time ({settings.timezone}).")


# ---------------------------------------------------------------- calculator

_rng = random.Random()

_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def _random(low, high):
    if not (float(low).is_integer() and float(high).is_integer()):
        raise ToolError("random() needs whole numbers")
    low, high = int(low), int(high)
    if low > high:
        low, high = high, low
    if high - low > MAX_RANDOM_SPAN:
        raise ToolError("random() range is too big")
    return _rng.randint(low, high)


def _round(x, digits=0):
    if not float(digits).is_integer():
        raise ToolError("round() needs a whole number of digits")
    return round(x, int(digits))


def _days_until(today: date, day, month, year=None):
    """Days from today to the next ``day``.``month`` (or to that exact date)."""
    try:
        if year is not None:
            target = date(int(year), int(month), int(day))
        else:
            target = date(today.year, int(month), int(day))
            if target < today:
                target = date(today.year + 1, int(month), int(day))
    except (ValueError, OverflowError):
        raise ToolError("that date does not exist") from None
    return (target - today).days


def _whole(x, name: str, low: int = 0, high: int = 10**12) -> int:
    if isinstance(x, bool) or not float(x).is_integer() or not low <= x <= high:
        raise ToolError(f"{name}() needs a whole number from {low} to {high}")
    return int(x)


def _is_prime(n):
    n = _whole(n, "is_prime")
    if n < 2:
        return False
    if n % 2 == 0:
        return n == 2
    return all(n % d for d in range(3, math.isqrt(n) + 1, 2))


def _gcd(*args):
    return math.gcd(*(_whole(a, "gcd") for a in args))


def _lcm(*args):
    return math.lcm(*(_whole(a, "lcm", 1) for a in args))


def _times_table(n, up_to=10):
    n, up_to = _whole(n, "times_table", -1000, 1000), _whole(up_to, "times_table", 1, 20)
    return ", ".join(str(n * i) for i in range(1, up_to + 1))


# Units for convert(), in a base unit per kind. Czech schools use dkg and q too.
_UNITS = {
    "length": {"mm": 0.001, "cm": 0.01, "dm": 0.1, "m": 1, "km": 1000},
    "mass": {"mg": 0.001, "g": 1, "dkg": 10, "dag": 10, "kg": 1000, "q": 100_000,
             "t": 1_000_000},
    "volume": {"ml": 0.001, "cl": 0.01, "dl": 0.1, "l": 1, "hl": 100,
               "cm3": 0.001, "dm3": 1, "m3": 1000},
    "area": {"mm2": 1e-6, "cm2": 1e-4, "dm2": 0.01, "m2": 1, "a": 100, "ha": 10_000,
             "km2": 1_000_000},
    "time": {"s": 1, "min": 60, "h": 3600, "day": 86400, "week": 604800},
}
_TEMPERATURES = ("c", "f", "k")


def _convert(value, from_unit, to_unit):
    if not isinstance(from_unit, str) or not isinstance(to_unit, str) or isinstance(value, str):
        raise ToolError('convert() is written like convert(5, "km", "m")')
    a, b = from_unit.strip().lower().replace("²", "2").replace("³", "3"), \
        to_unit.strip().lower().replace("²", "2").replace("³", "3")
    if a in _TEMPERATURES and b in _TEMPERATURES:
        celsius = {"c": value, "f": (value - 32) * 5 / 9, "k": value - 273.15}[a]
        return {"c": celsius, "f": celsius * 9 / 5 + 32, "k": celsius + 273.15}[b]
    for table in _UNITS.values():
        if a in table and b in table:
            # round away float noise such as 0.30000000000000004
            return round(value * table[a] / table[b], 10)
    known = ", ".join(u for t in _UNITS.values() for u in t)
    raise ToolError(f"cannot convert {from_unit} to {to_unit}; units: {known}, C, F, K")


_FUNCTIONS = {
    "sqrt": math.sqrt, "abs": abs, "round": _round, "floor": math.floor, "ceil": math.ceil,
    "min": min, "max": max, "random": _random, "days_until": _days_until,
    "is_prime": _is_prime, "gcd": _gcd, "lcm": _lcm, "times_table": _times_table,
    "convert": _convert,
}
_STRING_ARGS = {"convert"}  # the only function that takes words (unit names)
_CONSTANTS = {"pi": math.pi}

# Symbols children (and Czech schools) use, mapped to Python operators.
_SYMBOLS = {"×": "*", "·": "*", "÷": "/", ":": "/", "^": "**", "−": "-", "–": "-"}


def _check_size(value):
    if isinstance(value, int) and value.bit_length() > MAX_INT_BITS:
        raise ToolError("the number is too big")
    if isinstance(value, float) and (math.isinf(value) or math.isnan(value)):
        raise ToolError("the number is too big")
    return value


def _number(value):
    """Only plain numbers take part in + - * / (not yes/no or a times table)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("that result can't be used in a sum")
    return value


def _eval(node, today: date | None = None):
    if isinstance(node, ast.Expression):
        return _eval(node.body, today)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return _check_size(node.value)
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_number(_eval(node.operand, today)))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _number(_eval(node.left, today)), _number(_eval(node.right, today))
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ToolError("the exponent is too big")
        try:
            return _check_size(_BINARY[type(node.op)](left, right))
        except ZeroDivisionError:
            raise ToolError("division by zero") from None
        except OverflowError:
            raise ToolError("the number is too big") from None
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in _FUNCTIONS and not node.keywords):
        args = [a.value if (node.func.id in _STRING_ARGS and isinstance(a, ast.Constant)
                            and isinstance(a.value, str) and len(a.value) <= 10)
                else _eval(a, today) for a in node.args]
        func = _FUNCTIONS[node.func.id]
        if func is _days_until:
            func = functools.partial(_days_until, today or date.today())
        try:
            return _check_size(func(*args))
        except ToolError:
            raise
        except (TypeError, ValueError, OverflowError) as exc:
            raise ToolError(f"{node.func.id}(): {exc}") from None
    raise ToolError("only numbers, + - * / // % ** ( ) and "
                    f"{', '.join(_FUNCTIONS)} are allowed")


def format_number(value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str):  # times_table()
        return value
    if isinstance(value, complex):
        raise ToolError("no real answer")
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return format(value, ".10g")
    return str(value)


def calculate(expression: str, today: date | None = None) -> str:
    """Evaluate a maths expression safely (no eval(), only arithmetic)."""
    expression = (expression or "").strip()
    if not expression:
        raise ToolError("empty expression")
    if len(expression) > MAX_EXPRESSION_CHARS:
        raise ToolError("expression is too long")
    for symbol, replacement in _SYMBOLS.items():
        expression = expression.replace(symbol, replacement)
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError:
        raise ToolError("that is not a maths expression") from None
    return format_number(_eval(tree, today))


# ---------------------------------------------------------------- weather

# WMO weather codes as used by Open-Meteo.
_WEATHER_CODES = {
    0: ("jasno", "clear sky"),
    1: ("skoro jasno", "mainly clear"),
    2: ("polojasno", "partly cloudy"),
    3: ("zataženo", "overcast"),
    45: ("mlha", "fog"), 48: ("mlha s námrazou", "freezing fog"),
    51: ("slabé mrholení", "light drizzle"), 53: ("mrholení", "drizzle"),
    55: ("silné mrholení", "heavy drizzle"),
    56: ("mrznoucí mrholení", "freezing drizzle"), 57: ("mrznoucí mrholení", "freezing drizzle"),
    61: ("slabý déšť", "light rain"), 63: ("déšť", "rain"), 65: ("silný déšť", "heavy rain"),
    66: ("mrznoucí déšť", "freezing rain"), 67: ("mrznoucí déšť", "freezing rain"),
    71: ("slabé sněžení", "light snow"), 73: ("sněžení", "snow"), 75: ("silné sněžení", "heavy snow"),
    77: ("sněhová zrna", "snow grains"),
    80: ("přeháňky", "rain showers"), 81: ("přeháňky", "rain showers"),
    82: ("silné přeháňky", "heavy rain showers"),
    85: ("sněhové přeháňky", "snow showers"), 86: ("silné sněhové přeháňky", "heavy snow showers"),
    95: ("bouřka", "thunderstorm"), 96: ("bouřka s kroupami", "thunderstorm with hail"),
    99: ("bouřka s kroupami", "thunderstorm with hail"),
}
_DAY_NAMES = {
    "cs": {"now": "teď", "today": "dnes", "tomorrow": "zítra", "day_after_tomorrow": "pozítří"},
    "en": {"now": "now", "today": "today", "tomorrow": "tomorrow",
           "day_after_tomorrow": "the day after tomorrow"},
}
_cache: dict[tuple, tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def weather_available(settings: Settings) -> bool:
    return settings.weather_latitude is not None and settings.weather_longitude is not None


def _describe(code, lang: str) -> str:
    cs, en = _WEATHER_CODES.get(int(code) if code is not None else -1, ("neznámé počasí", "unknown"))
    return cs if lang == "cs" else en


def _fetch_forecast(settings: Settings) -> dict:
    key = (settings.weather_latitude, settings.weather_longitude, settings.timezone)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < WEATHER_CACHE_SECONDS:
            return hit[1]
    params = {
        "latitude": settings.weather_latitude,
        "longitude": settings.weather_longitude,
        "current": "temperature_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,wind_speed_10m_max,sunrise,sunset",  # sun: for the sky
        "timezone": settings.timezone,
        "forecast_days": 3,
    }
    try:
        resp = httpx.get(WEATHER_URL, params=params, timeout=WEATHER_TIMEOUT)
    except httpx.HTTPError as exc:
        raise ToolError(f"weather service unreachable ({type(exc).__name__})") from None
    if resp.status_code != 200:
        raise ToolError(f"weather service error (HTTP {resp.status_code})")
    try:
        data = resp.json()
    except ValueError:
        raise ToolError("weather service sent nonsense") from None
    with _cache_lock:
        _cache[key] = (time.monotonic(), data)
    return data


def _num(value) -> str:
    return "?" if value is None else str(round(value))


def get_weather(settings: Settings, day: str = "today") -> str:
    if not weather_available(settings):
        raise ToolError("weather is not set up")
    if day not in WEATHER_DAYS:
        day = "today"
    lang = "cs" if settings.language == "cs" else "en"
    data = _fetch_forecast(settings)
    place = settings.weather_place or ("doma" if lang == "cs" else "home")
    when = _DAY_NAMES[lang][day]

    try:
        if day == "now":
            c = data["current"]
            if lang == "cs":
                return (f"{place}, {when}: {_describe(c.get('weather_code'), lang)}, "
                        f"{_num(c.get('temperature_2m'))} °C (pocitově "
                        f"{_num(c.get('apparent_temperature'))} °C), vítr "
                        f"{_num(c.get('wind_speed_10m'))} km/h, srážky {c.get('precipitation', 0)} mm")
            return (f"{place}, {when}: {_describe(c.get('weather_code'), lang)}, "
                    f"{_num(c.get('temperature_2m'))} °C (feels like "
                    f"{_num(c.get('apparent_temperature'))} °C), wind "
                    f"{_num(c.get('wind_speed_10m'))} km/h, precipitation {c.get('precipitation', 0)} mm")

        d = data["daily"]
        i = {"today": 0, "tomorrow": 1, "day_after_tomorrow": 2}[day]
        rain = d.get("precipitation_probability_max", [None] * 3)[i]
        parts = (_describe(d["weather_code"][i], lang), _num(d["temperature_2m_min"][i]),
                 _num(d["temperature_2m_max"][i]), _num(rain), _num(d["wind_speed_10m_max"][i]))
    except (KeyError, IndexError, TypeError):
        raise ToolError("weather service sent an unexpected answer") from None
    if lang == "cs":
        return (f"{place}, {when}: {parts[0]}, nejníž {parts[1]} °C, nejvýš {parts[2]} °C, "
                f"šance na srážky {parts[3]} %, vítr až {parts[4]} km/h")
    return (f"{place}, {when}: {parts[0]}, low {parts[1]} °C, high {parts[2]} °C, "
            f"chance of rain or snow {parts[3]} %, wind up to {parts[4]} km/h")


# ---------------------------------------------------------------- encyclopedia
#
# Two requests to the public Wikipedia API, no key needed:
#   1. search:  /w/rest.php/v1/search/page?q=...   -> best matching articles
#   2. summary: /api/rest_v1/page/summary/<title>  -> the article's first paragraph
# Every title, description and sentence passes through the blocklist before
# Claude sees it: an unsuitable article is skipped, unsuitable sentences are
# dropped.

_wiki_cache: dict[tuple, tuple[float, str]] = {}


def _blocklist(prompts_dir: Path) -> Blocklist:
    return personas.blocklist(prompts_dir)  # shared list plus the personas' own


def encyclopedia_available(settings: Settings) -> bool:
    return settings.encyclopedia_enabled


def _wiki_get(url: str, settings: Settings, deadline: float, params: dict | None = None) -> dict:
    left = deadline - time.monotonic()
    if left <= 0:
        raise ToolError("the encyclopedia is too slow right now")
    timeout = httpx.Timeout(min(WIKIPEDIA_TIMEOUT.read, left),
                            connect=min(WIKIPEDIA_TIMEOUT.connect, left))
    headers = {"User-Agent": settings.wikipedia_user_agent, "Accept": "application/json"}
    try:
        resp = httpx.get(url, params=params, headers=headers, timeout=timeout,
                         follow_redirects=True)
    except httpx.HTTPError as exc:
        raise ToolError(f"encyclopedia unreachable ({type(exc).__name__})") from None
    if resp.status_code == 404:
        return {}
    if resp.status_code != 200:
        raise ToolError(f"encyclopedia error (HTTP {resp.status_code})")
    try:
        data = resp.json()
    except ValueError:
        raise ToolError("encyclopedia sent nonsense") from None
    return data if isinstance(data, dict) else {}


def _clean_extract(text: str, blocklist: Blocklist) -> str:
    """Drop sentences the blocklist matches, then cut to MAX_EXTRACT_CHARS."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(str(text).split()))
    kept, size = [], 0
    for sentence in sentences:
        if not sentence or blocklist.find(sentence):
            continue
        if size + len(sentence) > MAX_EXTRACT_CHARS:
            if not kept:  # one huge sentence: cut it at a word
                kept.append(sentence[:MAX_EXTRACT_CHARS].rsplit(" ", 1)[0] + " …")
            break
        kept.append(sentence)
        size += len(sentence) + 1
    return " ".join(kept)


def lookup_encyclopedia(settings: Settings, query: str, language: str = "cs") -> str:
    """Find the best Wikipedia article for ``query`` and return its summary.

    The result's first line is "Title (short description)", the rest is the
    article's first paragraph.
    """
    if not encyclopedia_available(settings):
        raise ToolError("the encyclopedia is not set up")
    query = " ".join(str(query or "").split())[:MAX_QUERY_CHARS]
    if not query:
        raise ToolError("empty search")
    lang = language if language in WIKIPEDIA_HOSTS else "cs"
    blocklist = _blocklist(settings.prompts_dir)
    if blocklist.find(query):
        raise ToolError("nothing suitable found")

    key = (lang, query.casefold())
    with _cache_lock:
        hit = _wiki_cache.get(key)
        if hit and time.monotonic() - hit[0] < WIKIPEDIA_CACHE_SECONDS:
            return hit[1]

    host = WIKIPEDIA_HOSTS[lang]
    deadline = time.monotonic() + WIKIPEDIA_DEADLINE_SECONDS
    found = _wiki_get(f"https://{host}/w/rest.php/v1/search/page", settings, deadline,
                      params={"q": query, "limit": WIKIPEDIA_CANDIDATES})
    pages = [p for p in found.get("pages") or [] if isinstance(p, dict) and p.get("key")]
    if not pages:
        raise ToolError("no article found")

    result = None
    for page in pages[:WIKIPEDIA_CANDIDATES]:
        title = str(page.get("title") or page["key"]).strip()
        if blocklist.find(f"{title} {page.get('description') or ''}"):
            continue
        summary = _wiki_get(f"https://{host}/api/rest_v1/page/summary/{quote(page['key'], safe='')}",
                            settings, deadline)
        if summary.get("type") not in (None, "standard"):  # disambiguation, no extract, ...
            continue
        title = str(summary.get("title") or title).strip()
        description = " ".join(str(summary.get("description") or "").split())
        if blocklist.find(f"{title} {description}"):
            continue
        extract = _clean_extract(summary.get("extract") or "", blocklist)
        if not extract:
            continue
        head = f"{title} ({description})" if description else title
        result = f"{head}\n{extract}"
        break
    if result is None:
        raise ToolError("nothing suitable found")

    with _cache_lock:
        if len(_wiki_cache) >= WIKIPEDIA_CACHE_SIZE:
            _wiki_cache.pop(next(iter(_wiki_cache)))
        _wiki_cache[key] = (time.monotonic(), result)
    return result


# ---------------------------------------------------------------- for Claude


def definitions(settings: Settings,
                drawing_limits: drawing.Limits = drawing.DEFAULT_LIMITS) -> list[dict]:
    """Tool definitions for the Messages API (weather only when it is set up)."""
    tools = [{
        "name": "calculate",
        "description": (
            "Exact calculator. Use it for any arithmetic beyond tiny sums you can do in your "
            "head, and for every random number (dice, coin flips, picking a number in a game). "
            "Write a Python-style expression with numbers, + - * / // (whole-number division) "
            "% (remainder) ** (power) and parentheses. Functions: sqrt(x), abs(x), round(x, n), "
            "floor(x), ceil(x), min(...), max(...), random(a, b) (a random whole number from a "
            "to b, both included; a die is random(1, 6), a coin is random(1, 2)), "
            "days_until(day, month) (days from today to the next such date, e.g. a birthday; "
            "days_until(day, month, year) for an exact date), is_prime(n) (yes or no), "
            "gcd(a, b) and lcm(a, b) (for fractions), times_table(n) (n, 2n, ... 10n; "
            "times_table(n, 20) goes to 20n), convert(value, \"from\", \"to\") for units: "
            "mm cm dm m km, mg g dkg kg q t, ml cl dl l hl cm3 dm3 m3, mm2 cm2 dm2 m2 a ha km2, "
            "s min h day week, and temperatures C F K. Use a dot for decimals. Examples: "
            "'347 * 28', '125 // 7', '125 % 7', '20 / 100 * 350', 'random(1, 6)', "
            "'days_until(24, 12)', 'is_prime(91)', 'convert(2.5, \"km\", \"m\")'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"expression": {"type": "string", "description": "The expression."}},
            "required": ["expression"],
        },
    }]
    if weather_available(settings):
        place = settings.weather_place or "the child's home town"
        tools.append({
            "name": "get_weather",
            "description": (
                f"Weather and forecast for {place}, where the child lives. Use it for any "
                "question about the weather, the temperature, or what to wear outside. It only "
                f"knows {place}: for other places, say you only know the weather at home."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"day": {"type": "string", "enum": list(WEATHER_DAYS),
                                       "description": "Which time: now, today, tomorrow or the "
                                                      "day after tomorrow."}},
                "required": ["day"],
            },
        })
    if encyclopedia_available(settings):
        tools.append({
            "name": "lookup_encyclopedia",
            "description": (
                "Looks a topic up in the encyclopedia (Wikipedia) and returns the article's "
                "title, a short description and its first paragraph. Use it for homework and for "
                "facts about real things you are not completely sure of: animals, plants, the human "
                "body, space, places, countries, history, famous people, inventions, how things "
                "work. Search for the thing itself in one to three words, in its basic form, "
                "e.g. 'gepard', 'Karel IV.', 'fotosyntéza', 'Saturn' - not the whole question. "
                "Don't use it for maths, the weather, jokes, stories or games."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string",
                              "description": "What to look up, one to three words."},
                    "language": {"type": "string", "enum": list(WIKIPEDIA_HOSTS),
                                 "description": "cs for Czech Wikipedia, en for Simple English "
                                                "Wikipedia. Use the child's language."},
                },
                "required": ["query", "language"],
            },
        })
    if settings.drawing_enabled:
        if drawing_limits.max_shapes > drawing.MAX_PICTURE_ELEMENTS:
            # A persona that draws bigger pictures says how big in its "How you talk".
            size = (f"as many shapes as \"How you talk\" says (at most "
                    f"{drawing_limits.max_shapes}), flat")
        else:
            size = "15 to 30 shapes, flat"
        tools.append({
            "name": "draw_picture",
            "description": (
                "Draws a picture on the child's screen. Use it when the child asks you to "
                "draw or show something, or in a drawing game (you draw, the child guesses). "
                "Write the picture as SVG on a 100 x 100 canvas: <svg viewBox=\"0 0 100 100\"> "
                "with only these shapes: circle, ellipse, rect, line, polyline, polygon, path "
                "and g (groups). Allowed attributes: coordinates and sizes, fill, stroke, "
                "stroke-width, stroke-linecap, stroke-linejoin, opacity and transform "
                "(translate, rotate, scale). No text, no style, no images, no gradients. "
                "Draw it like a lively picture-book illustration: " + size + " "
                "colours, one clear thing in the middle using most of the canvas (roughly 10 "
                "to 90). Build it in layers, back to front: "
                "1. a little setting, if it fits: ground, grass, water, sky or a sun; "
                "2. back parts (far legs, tail, far wing); "
                "3. the big body parts with thick dark outlines (stroke=\"#333\" "
                "stroke-width=\"2\"); use path with curves (q, c) for animals and plants; "
                "4. features: inner ears, paws, eyes with a pupil and a white shine dot, nose, "
                "mouth, windows, wheels with hubs, leaves; "
                "5. patterns with thin lines (stroke-width=\"1\") or small shapes: spots, "
                "stripes, scales, feathers, bricks, fur; several lines can share one path "
                "(\"M10 10 h5 M10 15 h5\"); "
                "6. light: a soft highlight on big shapes (white with opacity=\".35\") and "
                "pink cheeks. "
                "Parts must touch or overlap; nothing floats. Show what makes the thing "
                "recognisable, bigger than in real life: the giraffe's long neck, the "
                "elephant's trunk, the dragon's spikes, wings and fire. Details must not hide "
                "the main shape. Whole numbers, or one decimal for small details. "
                "Use colour names (red, orange, gold, yellowgreen, green, skyblue, royalblue, "
                "purple, pink, hotpink, brown, sienna, tan, black, white, gray) or #rgb. "
                "Example, a cat: " + EXAMPLE_CAT + " Example, a house: " + EXAMPLE_HOUSE
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string",
                              "description": "What the picture shows, in two or three words, "
                                             "in the child's language. In a guessing game, "
                                             "write \"?\" so the answer stays secret."},
                    "svg": {"type": "string", "description": "The SVG picture."},
                },
                "required": ["title", "svg"],
            },
        })
        tools.append({
            "name": "edit_picture",
            "description": (
                "Changes the picture that is on the child's screen now. It is shown at the end "
                "of your instructions, with an id on every shape (id=\"s1\", ...); without it "
                "there is nothing to change. Use it when the child wants that picture changed: "
                "another colour, something added, taken away, bigger, smaller or moved. Change "
                "only what the child asked for; everything else stays as it is. For a "
                "different picture, use draw_picture instead. "
                "remove: ids of shapes to take away (a group's id takes its shapes too). "
                "change: shapes to change, each {\"id\": \"s3\", attribute: new value}, e.g. "
                "{\"id\": \"s3\", \"fill\": \"royalblue\"}; an empty value drops the "
                "attribute. A part of the picture (a head, a roof) is often several shapes: "
                "change all of them. To move or resize a shape, give it new coordinates or a "
                "transform (translate, rotate, scale; scale grows from the corner 0,0, so "
                "translate it back). "
                "add: new shapes, each {\"shapes\": \"<circle .../><path .../>\"}, drawn on top; "
                "with \"behind\": \"s4\" they go just behind that shape instead. New shapes "
                "follow the same rules as draw_picture and must fit in with the picture's style "
                "(the same outlines and colours). Changes are made in this order: remove, "
                "change, add."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string",
                              "description": "A new title, only if the picture now shows "
                                             "something else."},
                    "remove": {"type": "array", "items": {"type": "string"},
                               "description": "Ids of shapes to take away."},
                    "change": {"type": "array",
                               "items": {"type": "object",
                                         "properties": {"id": {"type": "string"}},
                                         "required": ["id"],
                                         "additionalProperties": {"type": "string"}},
                               "description": "Shapes to change: the id and the attributes "
                                              "with their new values."},
                    "add": {"type": "array",
                            "items": {"type": "object",
                                      "properties": {
                                          "shapes": {"type": "string",
                                                     "description": "SVG shapes, without <svg>."},
                                          "behind": {"type": "string",
                                                     "description": "Optional: the id of a shape "
                                                                    "they go behind."}},
                                      "required": ["shapes"]},
                            "description": "New shapes to add."},
                },
            },
        })
    if settings.music_enabled:
        songs = "; ".join(f"{song.id} = {song.title_cs} / {song.title_en}"
                          for song in music.songbook().values())
        tools.append({
            "name": "play_music",
            "description": (
                "Plays a tune on the piano on the child's screen. Use it when the child asks you "
                "to play, sing or make music, or in a game where the child guesses the song. "
                f"For a known song, give its id; these are all the songs you know: {songs}. "
                "Never write down a known song from memory: if the child names an existing song "
                "that isn't in this list, say you don't know how it goes. If the child wants a "
                "song about something (a cat, dinosaurs) or a kind of tune (happy, sad, sleepy, "
                "a march, rain), make up a new one. To make up a new tune, write notes: one note "
                "per word, a letter C D E F G A B with an octave (C4 is middle C), # or b for "
                "sharp or flat, R for a rest, then the length /1 whole, /2 half, /4 quarter, "
                "/8 eighth, /16 sixteenth, with a dot for half as long again (G4/4.). A note "
                "without a length keeps the previous one. Keep new tunes short and singable: "
                "8 to 32 notes between C4 and B5, mostly small steps, repeat a short idea. "
                "Happy tunes: C major, end on C, faster (tempo 120 to 140). Sad or sleepy "
                "tunes: slower (60 to 90); sad ones in A minor, ending on A. Example: "
                "'C4/4 E4 G4 E4 F4 A4 G4/2 E4/4 D4 C4/2'."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string",
                              "description": "The tune's name in two or three words, in the "
                                             "child's language. In a guessing game, write \"?\" "
                                             "so the answer stays secret."},
                    "song": {"type": "string", "enum": list(music.songbook()),
                             "description": "A known song's id. Leave out for a new tune."},
                    "notes": {"type": "string",
                              "description": "A new tune's notes. Leave out for a known song."},
                    "tempo": {"type": "integer",
                              "description": f"Quarter notes per minute for a new tune, "
                                             f"{music.MIN_TEMPO} to {music.MAX_TEMPO}."},
                },
                "required": ["title"],
            },
        })
    if settings.sounds_enabled:
        names = "; ".join(f"{s.id} = {s.cs} / {s.en}" for s in sounds.catalogue().values())
        tools.append({
            "name": "play_sound",
            "description": (
                "Plays sound effects on the child's device, one after another. Use it when the "
                "child asks how an animal or a thing sounds, wants to hear a sound, in a game "
                "where the child guesses the sound, or now and then to bring a story to life "
                "(the sound plays after you finish speaking). These are all the sounds there "
                f"are: {names}. If the child asks for a sound that isn't in this list, say you "
                "don't have it and offer a similar one."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "sounds": {"type": "array", "minItems": 1, "maxItems": sounds.MAX_SOUNDS,
                               "items": {"type": "string", "enum": list(sounds.catalogue())},
                               "description": f"1 to {sounds.MAX_SOUNDS} sounds, played in order."},
                    "guess": {"type": "boolean",
                              "description": "True in a guessing game, so the screen doesn't "
                                             "show what the sound is."},
                },
                "required": ["sounds"],
            },
        })
    tools += games.definitions(settings)
    return tools


def play_music(tool_input: dict) -> tuple[dict, dict, str]:
    """(input for logs and cards, tune for the page, result for Claude)."""
    title = " ".join(str(tool_input.get("title", "")).split())[:MAX_TITLE_CHARS]
    song_id, notes = tool_input.get("song"), tool_input.get("notes")
    try:
        parsed, tempo, song = music.tune(song_id, notes, tool_input.get("tempo"))
    except music.MusicError as exc:
        raise ToolError(str(exc)) from None
    shown = {"title": title}
    if song:
        shown["song"] = song.id
    else:
        shown["notes"] = " ".join(str(notes).split())
        shown["tempo"] = tempo
    length = round(music.seconds(parsed, tempo))
    return (shown, {"title": title, "tempo": tempo, "notes": parsed},
            f"The tune is playing for the child now (about {length} seconds).")


def play_sound(tool_input: dict) -> tuple[dict, dict, str]:
    """(input for logs and cards, sounds for the page, result for Claude)."""
    try:
        picked = sounds.pick(tool_input.get("sounds"))
    except sounds.SoundError as exc:
        raise ToolError(str(exc)) from None
    guess = tool_input.get("guess") is True
    shown = {"sounds": [s.id for s in picked]}
    if guess:
        shown["guess"] = True
    page = {"guess": guess,
            "sounds": [{"id": s.id, "emoji": s.emoji, "cs": s.cs, "en": s.en,
                        "url": sounds.recording(s.id)} for s in picked]}
    names = ", ".join(s.en for s in picked)
    return shown, page, f"Playing for the child after you speak: {names}."


def run(name: str, tool_input: dict, settings: Settings,
        game: games.Slot | None = None, canvas: Canvas | None = None) -> ToolCall:
    """Run one tool. Never raises: failures come back with ``ok=False``.

    ``game`` holds the conversation's game, which a game tool replaces, and
    ``canvas`` the picture on the screen, which the drawing tools draw or
    change (throwaway ones if not given).
    """
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    canvas = canvas if canvas is not None else Canvas()
    start = time.perf_counter()
    try:
        if name == "calculate":
            result = calculate(str(tool_input.get("expression", "")), now_in(settings).date())
        elif name == "get_weather":
            result = get_weather(settings, str(tool_input.get("day", "today")))
        elif name == "lookup_encyclopedia":
            result = lookup_encyclopedia(settings, str(tool_input.get("query", "")),
                                         str(tool_input.get("language", "cs")))
        elif name == "draw_picture" and settings.drawing_enabled:
            title = " ".join(str(tool_input.get("title", "")).split())[:MAX_TITLE_CHARS]
            picture = canvas.draw(str(tool_input.get("svg", "")), title)
            # The page shows the cleaned picture; logs and the tool card don't need
            # Claude's raw SVG again.
            return ToolCall(name=name, input={"title": title}, picture=picture,
                            result="The picture is now on the child's screen.",
                            ms=int((time.perf_counter() - start) * 1000))
        elif name == "edit_picture" and settings.drawing_enabled:
            picture, shown, added = canvas.edit(tool_input)
            result = "The changed picture is now on the child's screen."
            if added:
                result += " New shapes: " + ", ".join(added) + "."
            # Like draw_picture: the card and the log show what changed, not the SVG.
            return ToolCall(name=name, input=shown, picture=picture, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        elif name == "play_music" and settings.music_enabled:
            shown, tune, result = play_music(tool_input)
            return ToolCall(name=name, input=shown, music=tune, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        elif name == "play_sound" and settings.sounds_enabled:
            shown, page, result = play_sound(tool_input)
            return ToolCall(name=name, input=shown, sound=page, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        elif games.available(name, settings):
            try:
                shown, page, result = games.start(
                    name, tool_input, settings, game if game is not None else games.Slot(),
                    _blocklist(settings.prompts_dir))
            except games.GameError as exc:
                raise ToolError(str(exc)) from None
            return ToolCall(name=name, input=shown, game=page, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        else:
            raise ToolError(f"unknown tool {name!r}")
        ok = True
    except (ToolError, drawing.PictureError) as exc:
        result, ok = f"error: {exc}", False
    except Exception as exc:  # a bug in a tool must not break the turn
        result, ok = f"error: {type(exc).__name__}", False
    return ToolCall(name=name, input=dict(tool_input), result=result, ok=ok,
                    ms=int((time.perf_counter() - start) * 1000))


def clear_weather_cache() -> None:
    with _cache_lock:
        _cache.clear()


def clear_encyclopedia_cache() -> None:
    with _cache_lock:
        _wiki_cache.clear()

