"""Tools Claude can call: a calculator (with random numbers), the weather,
an encyclopedia (Wikipedia), a drawing board for simple pictures, a piano
for tunes (see music.py), sound effects (see sounds.py) and a word game
(see wordgame.py).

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
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import httpx

from . import music, sounds, wordgame
from .config import Settings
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
    picture: str | None = None  # draw_picture only: the cleaned SVG shown on the page
    music: dict | None = None    # play_music only: {title, tempo, notes} for the page's piano
    sound: dict | None = None    # play_sound only: {guess, sounds: [...]} for the page to play
    game: dict | None = None     # word_game only: the board for the page (see wordgame.py)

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


@functools.lru_cache(maxsize=4)
def _blocklist(path: Path) -> Blocklist:
    return Blocklist.from_file(path)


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
    blocklist = _blocklist(settings.prompts_dir / "blocklist.txt")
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


# ---------------------------------------------------------------- drawing
# Claude writes a tiny SVG as the tool's input. It is never shown as it is:
# it is parsed and a fresh SVG is built from allowed shapes and attributes
# only, so no scripts, links, styles or outside files can get through.

PICTURE_SIZE = 100                 # the canvas is viewBox 0 0 100 100
MAX_SVG_CHARS = 4000
MAX_PICTURE_ELEMENTS = 40
MAX_PICTURE_DEPTH = 4              # nested <g> groups
MAX_PATH_COMMANDS = 200
MAX_TITLE_CHARS = 60

_SVG_NS = "{http://www.w3.org/2000/svg}"
_SHAPES = {"g", "circle", "ellipse", "rect", "line", "polyline", "polygon", "path"}
_NUMBER = re.compile(r"-?(\d+(\.\d*)?|\.\d+)")
_NUMBER_ATTRS = {"cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "x1", "y1", "x2",
                 "y2", "stroke-width", "opacity", "fill-opacity", "stroke-opacity"}
_COLOR = re.compile(r"none|[a-z]{3,20}|#[0-9a-f]{3}|#[0-9a-f]{6}")
_ENUM_ATTRS = {"stroke-linecap": {"butt", "round", "square"},
               "stroke-linejoin": {"miter", "round", "bevel"},
               "fill-rule": {"nonzero", "evenodd"}}
_POINTS = re.compile(r"[\d.,\s-]{3,2000}")
_PATH = re.compile(r"[MmLlHhVvCcSsQqTtAaZz\d.,\s-]{2,3000}")
_PATH_COMMAND = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]")
_TRANSFORM = re.compile(r"\s*((translate|rotate|scale)\(\s*-?[\d.]+(\s*[,\s]\s*-?[\d.]+){0,2}\s*\)\s*){1,3}")
NUMBER_LIMIT = 1000                # no coordinate far outside the canvas


def _clean_attr(name: str, value: str) -> str | None:
    """The attribute's value if it is allowed, else None (dropped)."""
    value = " ".join(value.split())
    if name in _NUMBER_ATTRS:
        if _NUMBER.fullmatch(value) and abs(float(value)) <= NUMBER_LIMIT:
            return value
        return None
    if name in ("fill", "stroke"):
        value = value.lower()
        return value if _COLOR.fullmatch(value) else None
    if name in _ENUM_ATTRS:
        return value if value in _ENUM_ATTRS[name] else None
    if name == "points":
        return value if _POINTS.fullmatch(value) else None
    if name == "d":
        if not _PATH.fullmatch(value) or len(_PATH_COMMAND.findall(value)) > MAX_PATH_COMMANDS:
            return None
        return value
    if name == "transform":
        return value if _TRANSFORM.fullmatch(value) else None
    return None  # everything else: style, href, on..., class, id, ...


def clean_svg(svg: str) -> str:
    """Rebuild ``svg`` from allowed shapes only. Raises ToolError if nothing usable is left."""
    svg = str(svg or "").strip()
    if not svg:
        raise ToolError("empty picture")
    if len(svg) > MAX_SVG_CHARS:
        raise ToolError(f"picture too big: keep it under {MAX_SVG_CHARS} characters")
    if "<!" in svg:  # DOCTYPE, ENTITY, CDATA: never needed for a drawing
        raise ToolError("picture must not contain <! declarations")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ToolError(f"picture is not valid SVG: {exc}") from None
    if root.tag.removeprefix(_SVG_NS) != "svg":
        raise ToolError("picture must start with <svg>")

    count = 0
    out: list[str] = []

    def walk(element, depth: int) -> None:
        nonlocal count
        for child in element:
            tag = child.tag.removeprefix(_SVG_NS) if isinstance(child.tag, str) else ""
            if tag not in _SHAPES:
                continue  # text, image, script, foreignObject, ...: dropped with children
            count += 1
            if count > MAX_PICTURE_ELEMENTS:
                raise ToolError(f"picture too detailed: at most {MAX_PICTURE_ELEMENTS} shapes")
            attrs = []
            for name, value in child.attrib.items():
                if (clean := _clean_attr(name, value)) is not None:
                    attrs.append(f' {name}="{clean}"')
            if tag == "g":
                if depth >= MAX_PICTURE_DEPTH:
                    raise ToolError("picture has too many nested groups")
                out.append(f"<g{''.join(attrs)}>")
                walk(child, depth + 1)
                out.append("</g>")
            else:
                out.append(f"<{tag}{''.join(attrs)}/>")

    walk(root, 0)
    if not any(not part.startswith(("<g", "</g")) for part in out):
        raise ToolError("picture has no shapes")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {PICTURE_SIZE} '
            f'{PICTURE_SIZE}">{"".join(out)}</svg>')


# ---------------------------------------------------------------- for Claude


def definitions(settings: Settings) -> list[dict]:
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
        tools.append({
            "name": "draw_picture",
            "description": (
                "Draws a simple picture on the child's screen. Use it when the child asks you to "
                "draw or show something, or in a drawing game (you draw, the child guesses). "
                "Write the picture as SVG on a 100 x 100 canvas: <svg viewBox=\"0 0 100 100\"> "
                "with only these shapes: circle, ellipse, rect, line, polyline, polygon, path "
                "and g (groups). Allowed attributes: coordinates and sizes, fill, stroke, "
                "stroke-width, stroke-linecap, stroke-linejoin, opacity and transform "
                "(translate, rotate, scale). No text, no style, no images, no gradients. "
                "Keep it very simple, like a cheerful sticker a five-year-old would draw: "
                "5 to 15 big shapes, flat colours, thick dark outlines (stroke=\"#333\" "
                "stroke-width=\"2\"), whole numbers. Use most of the canvas, roughly from 10 "
                "to 90, with the thing in the middle. Parts must touch or overlap; nothing "
                "floats. Draw back parts first (legs, tail, far wing), then the body, then the "
                "head and face. Show what makes the thing recognisable, bigger than in real "
                "life: the giraffe's long neck, the elephant's trunk, the dragon's spikes, "
                "wings and fire. "
                "Use colour names (red, orange, gold, green, skyblue, royalblue, purple, pink, "
                "brown, black, white, gray) or #rgb. Example, a cat face: "
                '<svg viewBox="0 0 100 100"><polygon points="25,40 30,12 48,32" fill="orange" '
                'stroke="#333" stroke-width="2"/><polygon points="75,40 70,12 52,32" '
                'fill="orange" stroke="#333" stroke-width="2"/><circle cx="50" cy="55" r="32" '
                'fill="orange" stroke="#333" stroke-width="2"/><circle cx="38" cy="50" r="4"/>'
                '<circle cx="62" cy="50" r="4"/><polygon points="46,62 54,62 50,67" fill="pink"/>'
                '</svg> Example, a pig from the side: <svg viewBox="0 0 100 100">'
                '<rect x="26" y="58" width="9" height="22" fill="pink" stroke="#333" '
                'stroke-width="2"/><rect x="54" y="58" width="9" height="22" fill="pink" '
                'stroke="#333" stroke-width="2"/><path d="M18 50 q-8 -4 -4 -12" fill="none" '
                'stroke="#333" stroke-width="2"/><ellipse cx="44" cy="52" rx="28" ry="19" '
                'fill="pink" stroke="#333" stroke-width="2"/><polygon points="64,32 67,18 78,30" '
                'fill="pink" stroke="#333" stroke-width="2"/><circle cx="72" cy="42" r="15" '
                'fill="pink" stroke="#333" stroke-width="2"/><ellipse cx="86" cy="46" rx="5" '
                'ry="7" fill="hotpink" stroke="#333" stroke-width="2"/><circle cx="76" cy="38" '
                'r="2"/></svg>'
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
    if settings.word_game_enabled:
        tools.append({
            "name": "word_game",
            "description": (
                "A word-guessing game like hangman, but with bubbles: the screen shows a blank "
                "box for every letter of a secret word and a row of bubbles. The child guesses "
                "letters; right ones appear in the boxes, every wrong guess pops a bubble, and "
                f"after {wordgame.BUBBLES} wrong guesses the game is lost. Use it when the child "
                "wants to play hangman (šibenice), guess a word, or a letter game. "
                "action 'start': you choose the secret word, one ordinary word in the child's "
                f"language that a child knows ({wordgame.MIN_LETTERS} to "
                f"{wordgame.MAX_LETTERS} letters; 4 to 6 for small children), plus a hint (a "
                "category like 'zvíře', 'jídlo', 'v kuchyni'). Pick a different word each game. "
                "action 'guess': whenever the child says a letter ('letter') or tries the whole "
                "word ('word'), pass it on exactly; the tool checks it and keeps the score, so "
                "never decide yourself whether a letter is in the word. Accents don't matter: "
                "C also uncovers Č. action 'give_up': the child wants to stop or know the word."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["start", "guess", "give_up"]},
                    "word": {"type": "string",
                             "description": "start: the secret word. guess: the child's guess "
                                            "of the whole word."},
                    "hint": {"type": "string",
                             "description": "start: a short category shown on the screen, in "
                                            "the child's language."},
                    "letter": {"type": "string", "description": "guess: one letter."},
                },
                "required": ["action"],
            },
        })
    return tools


def word_game(tool_input: dict, slot: wordgame.Slot, settings: Settings
              ) -> tuple[dict, dict, str]:
    """(input for logs and cards, board for the page, result for Claude).

    The secret word never goes into the first two, so the card can't give it away.
    """
    action = str(tool_input.get("action", ""))
    try:
        if action == "start":
            game = wordgame.new_game(tool_input.get("word"), tool_input.get("hint"))
            if _blocklist(settings.prompts_dir / "blocklist.txt").find(
                    f"{game.word} {game.hint}"):
                raise ToolError("pick a different word")
            slot.game = game
            shown = {"action": "start", "hint": game.hint, "letters": len(game.word)}
            hint = f" Hint on the screen: {game.hint}." if game.hint else ""
            result = (f"The game has started: {len(game.word)} empty boxes and "
                      f"{wordgame.BUBBLES} bubbles are on the screen.{hint} Ask the child for "
                      "a first letter.")
        elif action in ("guess", "give_up"):
            game = slot.game
            if game is None or game.finished:
                raise ToolError("no word game is going on; start one first")
            if action == "give_up":
                shown, result = {"action": "give_up"}, game.give_up()
            elif str(tool_input.get("letter") or "").strip():
                result = game.guess_letter(tool_input.get("letter"))
                shown = {"action": "guess", "letter": game.last.get("letter")}
            elif str(tool_input.get("word") or "").strip():
                result = game.guess_word(tool_input.get("word"))
                shown = {"action": "guess", "word": game.last.get("word")}
            else:
                raise ToolError("give a letter or a word to guess")
        else:
            raise ToolError("action must be start, guess or give_up")
    except wordgame.GameError as exc:
        raise ToolError(str(exc)) from None
    return shown, game.for_page(), result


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
        game: wordgame.Slot | None = None) -> ToolCall:
    """Run one tool. Never raises: failures come back with ``ok=False``.

    ``game`` holds the conversation's word game (a throwaway one if not given).
    """
    tool_input = tool_input if isinstance(tool_input, dict) else {}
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
            picture = clean_svg(str(tool_input.get("svg", "")))
            title = " ".join(str(tool_input.get("title", "")).split())[:MAX_TITLE_CHARS]
            # The page shows the cleaned picture; logs and the tool card don't need
            # Claude's raw SVG again.
            return ToolCall(name=name, input={"title": title}, picture=picture,
                            result="The picture is now on the child's screen.",
                            ms=int((time.perf_counter() - start) * 1000))
        elif name == "play_music" and settings.music_enabled:
            shown, tune, result = play_music(tool_input)
            return ToolCall(name=name, input=shown, music=tune, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        elif name == "play_sound" and settings.sounds_enabled:
            shown, page, result = play_sound(tool_input)
            return ToolCall(name=name, input=shown, sound=page, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        elif name == "word_game" and settings.word_game_enabled:
            shown, board, result = word_game(tool_input, game if game is not None
                                             else wordgame.Slot(), settings)
            return ToolCall(name=name, input=shown, game=board, result=result,
                            ms=int((time.perf_counter() - start) * 1000))
        else:
            raise ToolError(f"unknown tool {name!r}")
        ok = True
    except ToolError as exc:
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

