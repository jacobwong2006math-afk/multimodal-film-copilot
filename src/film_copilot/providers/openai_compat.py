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
"""OpenAI-compatible /chat/completions backend.

Works with the OpenAI API itself and with any server that speaks the same
schema (llama.cpp, vLLM, LM Studio, OpenRouter ...). Audio is sent as an
``input_audio`` content part, which only audio-capable models accept.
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

AUDIO_FORMATS = {".wav": "wav", ".mp3": "mp3", ".flac": "flac", ".m4a": "m4a", ".ogg": "ogg"}


class OpenAICompatibleProvider(Provider):
    name = "openai"

    def complete(self, request: ModelRequest) -> str:
        content: list[dict[str, Any]] = [{"type": "text", "text": request.user_prompt}]

        for path in request.image_paths:
            mime = mime_for(path, IMAGE_MIME, "image/jpeg")
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{encode_file(path)}"},
                }
            )

        if request.audio_path is not None:
            suffix = request.audio_path.suffix.lower()
            if suffix not in AUDIO_FORMATS:
                raise ProviderError(
                    f"Audio format '{suffix}' is not accepted by the chat completions "
                    "API. Use --audio-format wav or mp3."
                )
            content.append(
                {
                    "type": "input_audio",
                    "input_audio": {
                        "data": encode_file(request.audio_path),
                        "format": AUDIO_FORMATS[suffix],
                    },
                }
            )
            # Declared so servers that validate the field do not reject the call.
            mime_for(request.audio_path, AUDIO_MIME, "audio/wav")

        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": content},
            ],
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.config.api_key()}"}
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        data = post_json(url, payload, headers, self.config.timeout)
        return _extract_text(data)


def _extract_text(data: dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices:
        raise ProviderError(f"Model response contained no choices: {str(data)[:400]}")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    # Some audio-capable models answer inside message.audio.transcript.
    audio = message.get("audio") or {}
    transcript = audio.get("transcript")
    if isinstance(transcript, str) and transcript.strip():
        return transcript.strip()
    if isinstance(content, list):
        chunks = [
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        ]
        joined = "\n".join(chunk for chunk in chunks if chunk).strip()
        if joined:
            return joined
    raise ProviderError("Model returned an empty message.")
