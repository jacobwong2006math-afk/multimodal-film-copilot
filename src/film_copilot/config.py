# Multimodal Film Copilot
# Copyright (C) 2025 Multimodal Film Copilot contributors
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""Configuration model and loader.

Precedence, lowest to highest: built-in defaults, config file, environment
variables, command line flags. Secrets are never read from the config file --
API keys only ever come from the environment.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

from .errors import ConfigError

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - only on 3.10 and older
    tomllib = None  # type: ignore[assignment]


DEFAULT_CONFIG_PATHS = (
    Path("film-copilot.toml"),
    Path.home() / ".config" / "film-copilot" / "config.toml",
)


@dataclass
class VLCConfig:
    """Where to reach VLC's built-in web interface."""

    host: str = "127.0.0.1"
    port: int = 8080
    # VLC's HTTP interface uses Basic auth with an *empty* username.
    username: str = ""
    password: str = ""
    timeout: float = 4.0

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"


@dataclass
class CaptureConfig:
    """FFmpeg slicing parameters."""

    # README asks for a 10-15 s acoustic slice leading up to the pause.
    audio_seconds: float = 12.0
    audio_format: str = "wav"
    audio_sample_rate: int = 16000
    # Offsets are relative to the pause point: 0.0 is the paused frame itself,
    # negatives reach back for "environmental interaction" frames.
    frame_offsets: tuple[float, ...] = (0.0, -2.5, -6.0)
    frame_width: int = 960
    frame_quality: int = 4
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    output_dir: Path = field(
        default_factory=lambda: Path.home() / ".cache" / "film-copilot" / "sessions"
    )


@dataclass
class SubtitleConfig:
    """How to find and align the text stream."""

    path: Path | None = None
    # Positive value means the subtitle file runs ahead of the audio.
    offset_seconds: float = 0.0
    # Widen the lookup window so a cue that starts just outside it is kept.
    pad_before: float = 1.5
    pad_after: float = 1.0
    language: str | None = None
    encoding: str = "utf-8"


@dataclass
class LLMConfig:
    """Multimodal backend selection."""

    provider: str = "mock"
    model: str = "gpt-4o-audio-preview"
    base_url: str = "https://api.openai.com/v1"
    api_key_env: str = "FILM_COPILOT_API_KEY"
    temperature: float = 0.3
    max_tokens: int = 1600
    timeout: float = 120.0
    target_language: str = "English"

    def api_key(self) -> str:
        """Read the key from the environment, never from disk."""
        for name in (self.api_key_env, "OPENAI_API_KEY", "GEMINI_API_KEY"):
            value = os.environ.get(name, "").strip()
            if value:
                return value
        raise ConfigError(
            f"No API key found. Export {self.api_key_env} (or OPENAI_API_KEY / "
            "GEMINI_API_KEY), or run with --provider mock."
        )


@dataclass
class Config:
    vlc: VLCConfig = field(default_factory=VLCConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    subtitles: SubtitleConfig = field(default_factory=SubtitleConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    default_engine: str = "phonetic"
    hotkey: str = "<ctrl>+<alt>+a"

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        config = cls()
        data = _read_config_file(path)
        if data:
            _apply_mapping(config, data)
        _apply_environment(config)
        return config


def _read_config_file(path: Path | None) -> Mapping[str, Any]:
    if path is not None:
        if not path.exists():
            raise ConfigError(f"Config file not found: {path}")
        candidates = [path]
    else:
        candidates = [p for p in DEFAULT_CONFIG_PATHS if p.exists()]
    if not candidates:
        return {}
    chosen = candidates[0]
    if tomllib is None:
        raise ConfigError("Reading TOML config files requires Python 3.11 or newer.")
    try:
        with chosen.open("rb") as handle:
            return tomllib.load(handle)
    except Exception as exc:  # pragma: no cover - malformed user file
        raise ConfigError(f"Could not parse {chosen}: {exc}") from exc


def _apply_mapping(target: Any, data: Mapping[str, Any]) -> None:
    """Recursively copy known keys from a mapping onto a dataclass."""
    known = {f.name: f for f in fields(target)}
    for key, value in data.items():
        spec = known.get(key)
        if spec is None:
            raise ConfigError(f"Unknown config key: {key}")
        current = getattr(target, key)
        if is_dataclass(current) and isinstance(value, Mapping):
            _apply_mapping(current, value)
        else:
            setattr(target, key, _coerce(spec.name, current, value))


def _coerce(name: str, current: Any, value: Any) -> Any:
    if isinstance(current, Path) or name in {"output_dir", "path"}:
        return Path(str(value)).expanduser()
    if isinstance(current, tuple):
        return tuple(float(item) for item in value)
    if isinstance(current, bool):
        return bool(value)
    if isinstance(current, int) and not isinstance(current, bool):
        return int(value)
    if isinstance(current, float):
        return float(value)
    return value


_ENV_MAP: dict[str, tuple[str, str]] = {
    "FILM_COPILOT_VLC_HOST": ("vlc", "host"),
    "FILM_COPILOT_VLC_PORT": ("vlc", "port"),
    "FILM_COPILOT_VLC_PASSWORD": ("vlc", "password"),
    "FILM_COPILOT_AUDIO_SECONDS": ("capture", "audio_seconds"),
    "FILM_COPILOT_OUTPUT_DIR": ("capture", "output_dir"),
    "FILM_COPILOT_FFMPEG": ("capture", "ffmpeg"),
    "FILM_COPILOT_FFPROBE": ("capture", "ffprobe"),
    "FILM_COPILOT_SUBTITLE_OFFSET": ("subtitles", "offset_seconds"),
    "FILM_COPILOT_PROVIDER": ("llm", "provider"),
    "FILM_COPILOT_MODEL": ("llm", "model"),
    "FILM_COPILOT_BASE_URL": ("llm", "base_url"),
    "FILM_COPILOT_API_KEY_ENV": ("llm", "api_key_env"),
    "FILM_COPILOT_TARGET_LANGUAGE": ("llm", "target_language"),
}


def _apply_environment(config: Config) -> None:
    for env_name, (section, attr) in _ENV_MAP.items():
        raw = os.environ.get(env_name)
        if raw is None or raw == "":
            continue
        target = getattr(config, section)
        setattr(target, attr, _coerce(attr, getattr(target, attr), raw))
    engine = os.environ.get("FILM_COPILOT_ENGINE")
    if engine:
        config.default_engine = engine
    hotkey = os.environ.get("FILM_COPILOT_HOTKEY")
    if hotkey:
        config.hotkey = hotkey
