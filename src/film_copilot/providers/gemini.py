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
"""Google Gemini ``generateContent`` backend.

Gemini takes audio and images as inline base64 parts in the same turn, which
matches the copilot's bundle shape closely.
"""

from __future__ import annotations

from typing import Any

from ..errors import ProviderError
from .base import (
    AUDIO_MIME,
    IMAGE_MIME,
    ModelRequest,
    Provider,
    encode_file,
    mime_for,
    post_json,
)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider(Provider):
    name = "gemini"

    def complete(self, request: ModelRequest) -> str:
        parts: list[dict[str, Any]] = [{"text": request.user_prompt}]
        for path in request.image_paths:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": mime_for(path, IMAGE_MIME, "image/jpeg"),
                        "data": encode_file(path),
                    }
                }
            )
        if request.audio_path is not None:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": mime_for(request.audio_path, AUDIO_MIME, "audio/wav"),
                        "data": encode_file(request.audio_path),
                    }
                }
            )

        base = self.config.base_url.rstrip("/")
        if "generativelanguage" not in base and base.endswith("/v1"):
            base = DEFAULT_BASE_URL
        url = f"{base}/models/{self.config.model}:generateContent"
        payload = {
            "systemInstruction": {"parts": [{"text": request.system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": self.config.temperature,
                "maxOutputTokens": self.config.max_tokens,
            },
        }
        headers = {"x-goog-api-key": self.config.api_key()}
        data = post_json(url, payload, headers, self.config.timeout)
        return _extract_text(data)


def _extract_text(data: dict[str, Any]) -> str:
    candidates = data.get("candidates") or []
    if not candidates:
        feedback = data.get("promptFeedback")
        raise ProviderError(f"Gemini returned no candidates (feedback: {feedback}).")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "\n".join(part.get("text", "") for part in parts if isinstance(part, dict))
    if not text.strip():
        raise ProviderError("Gemini returned an empty candidate.")
    return text.strip()
