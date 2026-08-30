# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""Config precedence and the guarantee that keys come only from the environment."""

from __future__ import annotations

from pathlib import Path

import pytest

from film_copilot.cli import apply_overrides, build_parser, parse_time
from film_copilot.config import Config
from film_copilot.errors import ConfigError

CONFIG_TOML = """\
default_engine = "culture"

[vlc]
port = 9090
password = "from-file"

[capture]
audio_seconds = 15.0
frame_offsets = [0.0, -4.0]

[llm]
provider = "openai"
model = "gpt-4o-audio-preview"
"""


def test_config_file_is_applied(tmp_path):
    path = tmp_path / "film-copilot.toml"
    path.write_text(CONFIG_TOML, "utf-8")
    config = Config.load(path)
    assert config.default_engine == "culture"
    assert config.vlc.port == 9090
    assert config.capture.audio_seconds == 15.0
    assert config.capture.frame_offsets == (0.0, -4.0)
    assert config.llm.provider == "openai"


def test_environment_overrides_the_file(tmp_path, monkeypatch):
    path = tmp_path / "film-copilot.toml"
    path.write_text(CONFIG_TOML, "utf-8")
    monkeypatch.setenv("FILM_COPILOT_VLC_PORT", "7777")
    monkeypatch.setenv("FILM_COPILOT_PROVIDER", "gemini")
    config = Config.load(path)
    assert config.vlc.port == 7777
    assert config.llm.provider == "gemini"


def test_cli_flags_override_everything(tmp_path, monkeypatch):
    path = tmp_path / "film-copilot.toml"
    path.write_text(CONFIG_TOML, "utf-8")
    monkeypatch.setenv("FILM_COPILOT_VLC_PORT", "7777")
    args = build_parser().parse_args(
        ["ask", "--vlc-port", "1234", "--provider", "mock", "--frame-offsets", "0,-1,-2", "hi"]
    )
    config = apply_overrides(Config.load(path), args)
    assert config.vlc.port == 1234
    assert config.llm.provider == "mock"
    assert config.capture.frame_offsets == (0.0, -1.0, -2.0)


def test_unknown_config_key_is_rejected(tmp_path):
    path = tmp_path / "film-copilot.toml"
    path.write_text("[llm]\napi_key = 'sk-oops'\n", "utf-8")
    with pytest.raises(ConfigError, match="Unknown config key: api_key"):
        Config.load(path)


def test_api_key_comes_from_the_environment_only(monkeypatch):
    config = Config()
    monkeypatch.delenv("FILM_COPILOT_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ConfigError, match="No API key found"):
        config.llm.api_key()
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "secret-value")
    assert config.llm.api_key() == "secret-value"


def test_missing_config_file_is_reported(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        Config.load(tmp_path / "absent.toml")


def test_output_dir_is_expanded_to_a_path(tmp_path):
    path = tmp_path / "film-copilot.toml"
    path.write_text('[capture]\noutput_dir = "~/captures"\n', "utf-8")
    config = Config.load(path)
    assert isinstance(config.capture.output_dir, Path)
    assert "~" not in str(config.capture.output_dir)


@pytest.mark.parametrize(
    ("text", "expected"),
    [("93", 93.0), ("93.5", 93.5), ("1:33", 93.0), ("01:02:03", 3723.0), ("0:00:01,500", 1.5)],
)
def test_parse_time_accepts_seconds_and_clock_positions(text, expected):
    assert parse_time(text) == pytest.approx(expected)
