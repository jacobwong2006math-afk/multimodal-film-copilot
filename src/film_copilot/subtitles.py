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
"""The text stream: locate a subtitle source and slice it to a time window.

Supports SRT, WebVTT and SubStation Alpha sidecar files, plus subtitle tracks
muxed into the media container (extracted on demand with FFmpeg).
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import CaptureConfig, SubtitleConfig
from .errors import SubtitleError

SIDECAR_SUFFIXES = (".srt", ".vtt", ".ass", ".ssa")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str

    def overlaps(self, start: float, end: float) -> bool:
        return self.start < end and self.end > start


def format_timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, remainder = divmod(int(seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis == 1000:  # rounding spilled over
        millis = 999
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


# -- discovery ------------------------------------------------------------
def find_sidecar(media_path: Path, language: str | None = None) -> Path | None:
    """Pick the best subtitle file sitting next to the media file."""
    if not media_path.parent.is_dir():
        return None
    stem = media_path.stem.lower()
    matches: list[Path] = []
    for candidate in sorted(media_path.parent.iterdir()):
        if candidate.suffix.lower() not in SIDECAR_SUFFIXES:
            continue
        name = candidate.stem.lower()
        if name == stem or name.startswith(stem + "."):
            matches.append(candidate)
    if not matches:
        return None
    if language:
        tag = language.lower()
        for candidate in matches:
            if tag in candidate.stem.lower().split("."):
                return candidate
    # Prefer an exact stem match, then the first alphabetically.
    for candidate in matches:
        if candidate.stem.lower() == stem:
            return candidate
    return matches[0]


def extract_embedded(
    media_path: Path,
    destination: Path,
    capture: CaptureConfig,
    language: str | None = None,
) -> Path | None:
    """Demux the first (or language-matching) text subtitle track to SRT."""
    stream_index = _select_embedded_stream(media_path, capture, language)
    if stream_index is None:
        return None
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [
        capture.ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(media_path),
        "-map",
        f"0:{stream_index}",
        "-c:s",
        "srt",
        str(destination),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not destination.exists():
        return None
    return destination


def _select_embedded_stream(
    media_path: Path, capture: CaptureConfig, language: str | None
) -> int | None:
    command = [
        capture.ffprobe,
        "-v",
        "error",
        "-select_streams",
        "s",
        "-show_entries",
        "stream=index,codec_name:stream_tags=language",
        "-of",
        "csv=p=0",
        str(media_path),
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise SubtitleError(f"ffprobe not found: {capture.ffprobe}") from exc
    if result.returncode != 0:
        return None
    # Bitmap subtitles cannot be converted to text.
    text_codecs = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
    candidates: list[tuple[int, str]] = []
    for line in result.stdout.splitlines():
        parts = [part.strip() for part in line.split(",") if part.strip()]
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        codec = parts[1].lower()
        if codec not in text_codecs:
            continue
        tag = parts[2].lower() if len(parts) > 2 else ""
        candidates.append((int(parts[0]), tag))
    if not candidates:
        return None
    if language:
        wanted = language.lower()
        for index, tag in candidates:
            if tag.startswith(wanted):
                return index
    return candidates[0][0]


# -- parsing --------------------------------------------------------------
_TIME_RE = re.compile(
    r"(?P<h>\d+):(?P<m>\d{1,2}):(?P<s>\d{1,2})(?:[.,](?P<ms>\d{1,3}))?"
)
_ARROW_RE = re.compile(r"-->")
_TAG_RE = re.compile(r"<[^>]+>|\{[^}]*\}")


def parse_subtitles(path: Path, encoding: str = "utf-8") -> list[Cue]:
    try:
        raw = path.read_text(encoding=encoding, errors="replace")
    except OSError as exc:
        raise SubtitleError(f"Could not read subtitles at {path}: {exc}") from exc
    if path.suffix.lower() in {".ass", ".ssa"}:
        cues = _parse_ass(raw)
    else:
        cues = _parse_srt_like(raw)
    if not cues:
        raise SubtitleError(f"No subtitle cues found in {path}.")
    return cues


def _parse_srt_like(raw: str) -> list[Cue]:
    raw = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n{2,}", raw):
        lines = [line for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        timing_index = next(
            (i for i, line in enumerate(lines) if _ARROW_RE.search(line)), None
        )
        if timing_index is None:
            continue
        span = _parse_timing(lines[timing_index])
        if span is None:
            continue
        text = _clean("\n".join(lines[timing_index + 1 :]))
        if text:
            cues.append(Cue(span[0], span[1], text))
    cues.sort(key=lambda cue: cue.start)
    return cues


def _parse_ass(raw: str) -> list[Cue]:
    cues: list[Cue] = []
    fields: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("format:") and not fields:
            fields = [f.strip().lower() for f in stripped.split(":", 1)[1].split(",")]
        elif stripped.lower().startswith("dialogue:"):
            body = stripped.split(":", 1)[1]
            # The text field is last and may itself contain commas.
            parts = body.split(",", max(len(fields) - 1, 9))
            if len(parts) < 3:
                continue
            try:
                start_idx = fields.index("start")
                end_idx = fields.index("end")
            except ValueError:
                start_idx, end_idx = 1, 2
            start = _parse_time(parts[start_idx])
            end = _parse_time(parts[end_idx])
            if start is None or end is None:
                continue
            text = _clean(parts[-1].replace("\\N", "\n").replace("\\n", "\n"))
            if text:
                cues.append(Cue(start, end, text))
    cues.sort(key=lambda cue: cue.start)
    return cues


def _parse_timing(line: str) -> tuple[float, float] | None:
    left, _, right = line.partition("-->")
    start = _parse_time(left)
    end = _parse_time(right)
    if start is None or end is None:
        return None
    return start, max(end, start)


def _parse_time(text: str) -> float | None:
    match = _TIME_RE.search(text)
    if not match:
        return None
    millis = match.group("ms") or "0"
    millis = millis.ljust(3, "0")
    return (
        int(match.group("h")) * 3600
        + int(match.group("m")) * 60
        + int(match.group("s"))
        + int(millis) / 1000.0
    )


def _clean(text: str) -> str:
    text = _TAG_RE.sub("", text)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


# -- windowing ------------------------------------------------------------
def cues_in_window(
    cues: list[Cue], start: float, end: float, config: SubtitleConfig
) -> list[Cue]:
    """Return cues overlapping ``[start, end]`` in media time.

    ``config.offset_seconds`` shifts the subtitle file relative to the audio;
    the returned cues are expressed in media time so they line up with the
    audio slice and screenshots.
    """
    lo = start - config.pad_before
    hi = end + config.pad_after
    shifted = [
        Cue(cue.start - config.offset_seconds, cue.end - config.offset_seconds, cue.text)
        for cue in cues
    ]
    return [cue for cue in shifted if cue.overlaps(lo, hi)]


def render_transcript(cues: list[Cue]) -> str:
    if not cues:
        return "(no subtitle cues in this interval)"
    return "\n".join(
        f"[{format_timestamp(cue.start)} --> {format_timestamp(cue.end)}] "
        + cue.text.replace("\n", " / ")
        for cue in cues
    )
