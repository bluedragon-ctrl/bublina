"""Settings loaded from environment variables / a .env file.

No web-framework imports here, so the same settings work for the
FastAPI server and for a future Raspberry Pi script.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from . import personas

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "prompts"
# Wikipedia requires every program to say who it is and how to reach its
# makers, or it answers 403: https://meta.wikimedia.org/wiki/User-Agent_policy
DEFAULT_WIKIPEDIA_USER_AGENT = "Bublina/1.0 (children's voice assistant; https://github.com/bluedragon-ctrl/bublina)"


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    try:
        return int(value) if value not in (None, "") else default
    except ValueError:
        return default


def _float(value: str | None) -> float | None:
    try:
        return float(value.replace(",", ".")) if value and value.strip() else None
    except ValueError:
        return None


def _choice(value: str | None, allowed: tuple[str, ...], default: str) -> str:
    value = (value or "").strip().lower()
    return value if value in allowed else default


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""

    claude_model: str = "claude-haiku-5-5"
    stt_model: str = "scribe_v3"
    tts_model: str = "eleven_flash_v2_5"

    assistant_name: str = "Bublina"
    language: str = "cs"
    max_reply_tokens: int = 300
    max_history_turns: int = 10
    summarize_history: bool = True

    max_turns_per_day: int = 50
    count_blocked_turns: bool = True
    count_text_only_turns: bool = True
    timezone: str = "Europe/Prague"

    weather_place: str = ""
    weather_latitude: float | None = None
    weather_longitude: float | None = None

    encyclopedia_enabled: bool = True
    wikipedia_user_agent: str = DEFAULT_WIKIPEDIA_USER_AGENT

    # Simple pictures drawn by Claude. Turn off on a device without a screen.
    drawing_enabled: bool = True
    # Tunes played on a piano in the browser (the page needs speakers, not a screen).
    music_enabled: bool = True
    # Sound effects (animals, weather, vehicles...) played in the browser.
    sounds_enabled: bool = True
    # The word game (like hangman, with bubbles); the page shows the board.
    word_game_enabled: bool = True
    # The memory game (pexeso, 5×5 bubble cards); the page shows the cards.
    memory_game_enabled: bool = True
    # Pong against Bublina (3 bubbles as lives); the page plays the rallies.
    pong_enabled: bool = True
    # Number bubbles (pop the right answer, counting to × and : within 100).
    number_bubbles_enabled: bool = True
    # Bubble echo (repeat the notes the bubbles sing, like "Simon says").
    echo_game_enabled: bool = True

    parent_pin: str = ""
    log_retention_days: int = 0
    # How many recent turns keep their full API calls (in memory) for the
    # "Under the hood" parent page. 0 = off.
    api_trace_turns: int = 20

    default_input: str = "voice"
    default_reply: str = "spoken"

    # For the cost estimate on the parent page only (nothing is charged here).
    # Claude: US dollars per million tokens (Haiku 5.5 list prices). Cache reads
    # cost 0.1x and cache writes 1.25x the input price.
    claude_price_input: float = 0.10
    claude_price_output: float = 0.50
    # ElevenLabs: US dollars per 1,000 characters of speech; depends on your plan.
    # 0 = show only the character count.
    tts_price_per_1k_chars: float = 0.0

    logs_dir: Path = field(default_factory=lambda: ROOT / "logs")
    cache_dir: Path = field(default_factory=lambda: ROOT / "cache")
    prompts_dir: Path = PROMPTS_DIR

    @property
    def tts_available(self) -> bool:
        return bool(self.elevenlabs_api_key and self.elevenlabs_voice_id)

    @property
    def stt_available(self) -> bool:
        return bool(self.elevenlabs_api_key)

    @classmethod
    def from_env(cls, env_file: str | os.PathLike | None = None) -> "Settings":
        load_dotenv(env_file or ROOT / ".env", override=False)
        e = os.environ.get
        return cls(
            anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
            elevenlabs_api_key=e("ELEVENLABS_API_KEY", ""),
            elevenlabs_voice_id=e("ELEVENLABS_VOICE_ID", ""),
            claude_model=e("CLAUDE_MODEL") or "claude-haiku-5-5",
            stt_model=e("STT_MODEL") or "scribe_v3",
            tts_model=e("TTS_MODEL") or "eleven_flash_v2_5",
            assistant_name=e("ASSISTANT_NAME") or "Bublina",
            language=(e("LANGUAGE") or "cs").strip().lower(),
            max_reply_tokens=_int(e("MAX_REPLY_TOKENS"), 300),
            max_history_turns=_int(e("MAX_HISTORY_TURNS"), 10),
            summarize_history=_bool(e("SUMMARIZE_HISTORY"), True),
            max_turns_per_day=_int(e("MAX_TURNS_PER_DAY"), 50),
            count_blocked_turns=_bool(e("COUNT_BLOCKED_TURNS"), True),
            count_text_only_turns=_bool(e("COUNT_TEXT_ONLY_TURNS"), True),
            timezone=e("TIMEZONE") or "Europe/Prague",
            weather_place=(e("WEATHER_PLACE") or "").strip(),
            weather_latitude=_float(e("WEATHER_LATITUDE")),
            weather_longitude=_float(e("WEATHER_LONGITUDE")),
            encyclopedia_enabled=_bool(e("ENCYCLOPEDIA"), True),
            wikipedia_user_agent=(e("WIKIPEDIA_USER_AGENT") or "").strip()
            or DEFAULT_WIKIPEDIA_USER_AGENT,
            drawing_enabled=_bool(e("DRAWING"), True),
            music_enabled=_bool(e("MUSIC"), True),
            sounds_enabled=_bool(e("SOUNDS"), True),
            word_game_enabled=_bool(e("WORD_GAME"), True),
            memory_game_enabled=_bool(e("MEMORY_GAME"), True),
            pong_enabled=_bool(e("PONG"), True),
            number_bubbles_enabled=_bool(e("NUMBER_BUBBLES"), True),
            echo_game_enabled=_bool(e("ECHO_GAME"), True),
            parent_pin=e("PARENT_PIN", ""),
            log_retention_days=_int(e("LOG_RETENTION_DAYS"), 0),
            api_trace_turns=_int(e("API_TRACE_TURNS"), 20),
            default_input=_choice(e("DEFAULT_INPUT"), ("voice", "text"), "voice"),
            default_reply=_choice(e("DEFAULT_REPLY"), ("spoken", "text"), "spoken"),
            claude_price_input=_float(e("CLAUDE_PRICE_INPUT")) or 0.10,
            claude_price_output=_float(e("CLAUDE_PRICE_OUTPUT")) or 0.50,
            tts_price_per_1k_chars=_float(e("TTS_PRICE_PER_1K_CHARS")) or 0.0,
        )


def load_system_prompt(settings: Settings, persona: str = "bublina") -> str:
    """The whole system prompt of a persona without levels (common.md + its talk.md)."""
    talk = personas.load(settings.prompts_dir, settings.assistant_name)[persona].talk
    return personas.common_prompt(settings.prompts_dir, settings.assistant_name) + "\n\n" + talk


def load_summary_prompt(settings: Settings) -> str:
    text = (settings.prompts_dir / "summary_prompt.md").read_text(encoding="utf-8")
    return text.replace("{ASSISTANT_NAME}", settings.assistant_name).strip()


def load_lines(settings: Settings) -> dict[str, dict[str, str]]:
    """Fixed lines (error, goodbye, ...) per language, plus the personas' own."""
    lines = json.loads((settings.prompts_dir / "lines.json").read_text(encoding="utf-8"))
    for lang, table in personas.extra_lines(settings.prompts_dir).items():
        lines[lang] = {**lines.get(lang, {}), **table}
    return lines
