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
"""Exception types shared across the copilot pipeline."""


class FilmCopilotError(Exception):
    """Base class for every error the copilot raises on purpose.

    The CLI catches this and prints a one-line message instead of a traceback,
    so subclasses should carry text that is useful to a user, not a developer.
    """


class ConfigError(FilmCopilotError):
    """Configuration file or environment variable is missing/invalid."""


class VLCError(FilmCopilotError):
    """VLC's HTTP interface is unreachable or answered with something odd."""


class CaptureError(FilmCopilotError):
    """FFmpeg/FFprobe failed or produced no usable output."""


class SubtitleError(FilmCopilotError):
    """No subtitle source could be resolved, or it could not be parsed."""


class ProviderError(FilmCopilotError):
    """The multimodal model backend rejected or failed the request."""
