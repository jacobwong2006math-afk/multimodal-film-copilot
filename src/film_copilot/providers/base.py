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
"""Provider interface shared by every multimodal backend."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import LLMConfig
from ..errors import ProviderError

IMAGE_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

AUDIO_MIME = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}


@dataclass
class ModelRequest:
    """One multimodal prompt: instructions, text, frames and an audio slice."""

    system_prompt: str
    user_prompt: str
    image_paths: list[Path] = field(default_factory=list)
    audio_path: Path | None = None
    engine_key: str = ""


class Provider:
    name = "base"

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    def complete(self, request: ModelRequest) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    def describe(self) -> str:
        return f"{self.config.provider or self.name}:{self.config.model}"


def encode_file(path: Path) -> str:
    return base64.b64encode(path.read_bytes()).decode("ascii")


def mime_for(path: Path, table: dict[str, str], fallback: str) -> str:
    return table.get(path.suffix.lower(), fallback)


def post_json(
    url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float
) -> dict[str, Any]:
    """POST JSON with the standard library and surface useful error text."""
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:600]
        raise ProviderError(f"Model API returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ProviderError(f"Could not reach the model API: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Model API returned a non-JSON body: {exc}") from exc
