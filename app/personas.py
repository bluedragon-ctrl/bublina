"""Personas: who Bublina is right now (herself, an English teacher, ...).

Each persona is a folder in ``prompts/personas/<id>/`` with data and prompts
only, no code:

    persona.json   title, icon, language, speech settings, tools, drawing, levels
    talk.md        "How you talk": added to the system prompt after common.md
    levels.md      optional: one "## <level id>" section per level
    lines.json     optional: fixed lines for a language the shared file lacks
    blocklist.txt  optional: blocked words in the persona's language

The default persona (``bublina``) is the plain assistant. The page picks a
persona and a level and sends them with every turn; nothing about the child
is stored. No web-framework imports.
"""
from __future__ import annotations

import functools
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import drawing
from .safety import Blocklist

DEFAULT_PERSONA = "bublina"
ALL_TOOLS = None  # persona.json "tools": null = every enabled tool
_LEVEL_HEADING = re.compile(r"^##\s+(\S+)\s*$", re.M)
_COMMENT = re.compile(r"<!--.*?-->", re.S)


class PersonaError(ValueError):
    """A persona folder is broken (shown at start-up, with the folder's name)."""


@dataclass(frozen=True)
class Level:
    id: str
    title: str
    prompt: str                    # this level's section of levels.md
    max_tokens: int | None = None  # None = MAX_REPLY_TOKENS from .env
    tts_speed: float = 1.0         # ElevenLabs speed, about 0.7-1.2


@dataclass(frozen=True)
class Persona:
    id: str
    title: dict[str, str]          # per page language
    icon: str
    talk: str                      # talk.md, with {ASSISTANT_NAME} filled in
    language: str | None = None    # fixed reply language; None = the child's (cs/en)
    stt_primary: str | None = None     # speech-to-text languages; None = from .env
    stt_secondary: str | None = None
    voice_env: str | None = None   # name of the .env setting with this persona's voice
    tools: tuple[str, ...] | None = ALL_TOOLS
    greeting: dict[str, str] | None = None  # the page's first line per page language
    drawing: drawing.Limits = drawing.DEFAULT_LIMITS  # how big its pictures may be
    easel: bool = False            # the page shows the picture big, with undo
    levels: tuple[Level, ...] = ()
    order: int = 0

    def level(self, level_id: str | None) -> Level | None:
        """The chosen level, the first one when unknown, None without levels."""
        for level in self.levels:
            if level.id == level_id:
                return level
        return self.levels[0] if self.levels else None

    def voice_id(self, default: str) -> str:
        own = (os.environ.get(self.voice_env) or "").strip() if self.voice_env else ""
        return own or default

    def offers(self, tool: str) -> bool:
        return self.tools is None or tool in self.tools

    def for_page(self) -> dict:
        """What /api/config tells the page (no prompts)."""
        return {"id": self.id, "title": self.title, "icon": self.icon,
                "language": self.language, "greeting": self.greeting, "easel": self.easel,
                "levels": [{"id": lv.id, "title": lv.title} for lv in self.levels]}


@dataclass(frozen=True)
class Choice:
    """The persona and level of one turn, as the server resolved them."""
    persona: Persona
    level: Level | None

    @property
    def max_tokens(self) -> int | None:
        return self.level.max_tokens if self.level else None

    @property
    def tts_speed(self) -> float:
        return self.level.tts_speed if self.level else 1.0

    def log_fields(self) -> dict:
        fields = {"persona": self.persona.id}
        if self.level:
            fields["level"] = self.level.id
        return fields


def _read(path: Path, name: str) -> str:
    return path.read_text(encoding="utf-8").replace("{ASSISTANT_NAME}", name).strip()


def _levels(folder: Path, data: list, name: str) -> tuple[Level, ...]:
    if not data:
        return ()
    path = folder / "levels.md"
    if not path.exists():
        raise PersonaError(f"{folder.name}: levels need a levels.md")
    text = _COMMENT.sub("", _read(path, name))
    parts = _LEVEL_HEADING.split(text)
    sections = {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}
    levels = []
    for item in data:
        level_id = str(item.get("id", "")).strip()
        if not level_id or not sections.get(level_id):
            raise PersonaError(f"{folder.name}: level {level_id!r} has no '## {level_id}' "
                               "section in levels.md")
        max_tokens = item.get("max_tokens")
        if max_tokens is not None and (not isinstance(max_tokens, int) or max_tokens < 50):
            raise PersonaError(f"{folder.name}: level {level_id!r}: bad max_tokens")
        speed = float(item.get("tts_speed", 1.0))
        if not 0.7 <= speed <= 1.2:
            raise PersonaError(f"{folder.name}: level {level_id!r}: tts_speed must be 0.7-1.2")
        levels.append(Level(id=level_id, title=str(item.get("title") or level_id),
                            prompt=sections[level_id], max_tokens=max_tokens, tts_speed=speed))
    if len({lv.id for lv in levels}) != len(levels):
        raise PersonaError(f"{folder.name}: two levels have the same id")
    return tuple(levels)


def _greeting(data, name: str) -> dict[str, str] | None:
    """One line for every page language, or one per language ({"cs": ..., "en": ...})."""
    if not data:
        return None
    if not isinstance(data, dict):
        data = {"cs": data, "en": data}
    return {str(k): str(v).replace("{ASSISTANT_NAME}", name) for k, v in data.items() if v}


def _drawing(folder: Path, data) -> drawing.Limits:
    """persona.json "drawing": {"max_shapes": 150, ...}; missing keys keep the defaults."""
    if not data:
        return drawing.DEFAULT_LIMITS
    if not isinstance(data, dict):
        raise PersonaError(f"{folder.name}: drawing must be an object")
    values = {}
    for key, value in data.items():
        if key not in drawing.LIMIT_RANGES:
            raise PersonaError(f"{folder.name}: drawing: unknown setting {key!r}")
        low, high = drawing.LIMIT_RANGES[key]
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise PersonaError(f"{folder.name}: drawing: {key} must be a whole number "
                               f"from {low} to {high}")
        values[key] = value
    return drawing.Limits(**values)


def _load_one(folder: Path, name: str) -> Persona:
    try:
        data = json.loads((folder / "persona.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PersonaError(f"{folder.name}: persona.json: {exc}") from exc
    talk_path = folder / "talk.md"
    if not talk_path.exists():
        raise PersonaError(f"{folder.name}: talk.md is missing")
    title = data.get("title") or {}
    if isinstance(title, str):
        title = {"cs": title, "en": title}
    stt = data.get("stt") or {}
    tools = data.get("tools")
    return Persona(
        id=folder.name,
        title={k: str(v).replace("{ASSISTANT_NAME}", name) for k, v in title.items()},
        icon=str(data.get("icon") or "💬"),
        talk=_read(talk_path, name),
        language=data.get("language") or None,
        stt_primary=stt.get("primary") or None,
        stt_secondary=stt.get("secondary") or None,
        voice_env=data.get("voice_env") or None,
        tools=None if tools is None else tuple(str(t) for t in tools),
        greeting=_greeting(data.get("greeting"), name),
        drawing=_drawing(folder, data.get("drawing")),
        easel=data.get("easel") is True,
        levels=_levels(folder, data.get("levels") or [], name),
        order=int(data.get("order", 0)),
    )


@functools.lru_cache(maxsize=8)
def load(prompts_dir: Path, assistant_name: str) -> dict[str, Persona]:
    """All personas, the default first, then by ``order`` and name.
    Raises PersonaError for a broken folder."""
    folder = prompts_dir / "personas"
    found = [_load_one(p, assistant_name) for p in sorted(folder.iterdir())
             if p.is_dir() and (p / "persona.json").exists()] if folder.is_dir() else []
    if not any(p.id == DEFAULT_PERSONA for p in found):
        raise PersonaError(f"the default persona {DEFAULT_PERSONA!r} is missing")
    found.sort(key=lambda p: (p.id != DEFAULT_PERSONA, p.order, p.id))
    return {p.id: p for p in found}


def common_prompt(prompts_dir: Path, assistant_name: str) -> str:
    """The part of the system prompt every persona shares (common.md)."""
    return _read(prompts_dir / "common.md", assistant_name)


def talk_prompt(choice: Choice) -> str:
    """The persona's part of the system prompt: talk.md and the level's section."""
    parts = [choice.persona.talk]
    if choice.level:
        parts.append(choice.level.prompt)
    return "\n\n".join(parts)


def extra_lines(prompts_dir: Path) -> dict[str, dict[str, str]]:
    """Fixed lines from the personas' lines.json files (for their languages)."""
    merged: dict[str, dict[str, str]] = {}
    folder = prompts_dir / "personas"
    for path in sorted(folder.glob("*/lines.json")) if folder.is_dir() else []:
        for lang, table in json.loads(path.read_text(encoding="utf-8")).items():
            merged.setdefault(lang, {}).update(table)
    return merged


@functools.lru_cache(maxsize=4)
def blocklist(prompts_dir: Path) -> Blocklist:
    """The shared blocklist plus every persona's own blocklist.txt.

    One list for all personas: a word blocked in Spanish stays blocked when the
    child talks to Bublina too. Keep entries specific so they don't hit
    harmless words in the other languages.
    """
    entries = list(Blocklist.from_file(prompts_dir / "blocklist.txt").entries)
    folder = prompts_dir / "personas"
    for path in sorted(folder.glob("*/blocklist.txt")) if folder.is_dir() else []:
        entries += Blocklist.from_file(path).entries
    return Blocklist(entries)
