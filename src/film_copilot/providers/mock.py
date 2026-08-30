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
"""Offline backend that reports the bundle instead of analysing it.

This is what makes the project runnable with no API key and no network: the
whole VLC -> FFmpeg -> routing -> prompt path executes for real, and the
"answer" is an inventory of exactly what would have been uploaded. Useful for
verifying capture quality and subtitle alignment before spending tokens.
"""

from __future__ import annotations

from .base import ModelRequest, Provider


class MockProvider(Provider):
    name = "mock"

    def complete(self, request: ModelRequest) -> str:
        lines = [
            "> **Mock backend.** No model was called. "
            "Re-run with `--provider openai` or `--provider gemini` for a real analysis.",
            "",
            "## Multimodal bundle that would have been sent",
            "",
        ]
        if request.audio_path is not None:
            size_kb = request.audio_path.stat().st_size / 1024
            lines.append(
                f"- Acoustic stream: `{request.audio_path.name}` ({size_kb:.0f} KB)"
            )
        else:
            lines.append("- Acoustic stream: not included by this engine")
        if request.image_paths:
            for path in request.image_paths:
                size_kb = path.stat().st_size / 1024
                lines.append(f"- Visual stream: `{path.name}` ({size_kb:.0f} KB)")
        else:
            lines.append("- Visual stream: no frames captured")
        lines.extend(
            [
                f"- Engine: `{request.engine_key or 'unknown'}`",
                f"- System prompt: {len(request.system_prompt)} characters",
                "",
                "## Prompt payload",
                "",
                "```text",
                request.user_prompt,
                "```",
            ]
        )
        return "\n".join(lines)
