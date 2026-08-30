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
"""Multimodal model backends."""

from __future__ import annotations

from ..config import LLMConfig
from ..errors import ConfigError
from .base import ModelRequest, Provider
from .gemini import GeminiProvider
from .mock import MockProvider
from .openai_compat import OpenAICompatibleProvider

PROVIDERS: dict[str, type[Provider]] = {
    "mock": MockProvider,
    "openai": OpenAICompatibleProvider,
    # Any OpenAI-schema server; kept as an alias so `--base-url` reads naturally.
    "openai-compatible": OpenAICompatibleProvider,
    "gemini": GeminiProvider,
}

__all__ = ["ModelRequest", "Provider", "PROVIDERS", "build_provider"]


def build_provider(config: LLMConfig) -> Provider:
    try:
        cls = PROVIDERS[config.provider]
    except KeyError:
        raise ConfigError(
            f"Unknown provider '{config.provider}'. "
            f"Choose one of: {', '.join(sorted(PROVIDERS))}."
        ) from None
    return cls(config)
