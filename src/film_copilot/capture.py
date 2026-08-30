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
"""The acoustic and visual streams: FFmpeg slicing driven by a pause point.

A capture bundles everything the diagnostic engines need for one moment in a
film: the audio leading up to the pause, the paused frame plus a couple of
frames from just before it, and the subtitle cues covering that interval.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .config import CaptureConfig, SubtitleConfig
from .errors import CaptureError, SubtitleError
from .subtitles import (
    Cue,
    cues_in_window,
    extract_embedded,
    find_sidecar,
    format_timestamp,
    parse_subtitles,
    render_transcript,
)

AUDIO_CODECS = {
    "wav": ["-c:a", "pcm_s16le"],
    "mp3": ["-c:a", "libmp3lame", "-b:a", "96k"],
    "flac": ["-c:a", "flac"],
    "m4a": ["-c:a", "aac", "-b:a", "96k"],
}


@dataclass
class Capture:
    """Everything extracted for a single pause point."""

    media_path: Path
    pause_time: float
    window_start: float
    window_end: float
    session_dir: Path
    audio_path: Path | None
    frame_paths: list[Path] = field(default_factory=list)
    frame_times: list[float] = field(default_factory=list)
    cues: list[Cue] = field(default_factory=list)
    subtitle_source: Path | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def transcript(self) -> str:
        return render_transcript(self.cues)

    def to_dict(self) -> dict:
        return {
            "media_path": str(self.media_path),
            "pause_time": round(self.pause_time, 3),
            "pause_timestamp": format_timestamp(self.pause_time),
            "window": [round(self.window_start, 3), round(self.window_end, 3)],
            "audio_path": str(self.audio_path) if self.audio_path else None,
            "frames": [
                {"time": round(t, 3), "timestamp": format_timestamp(t), "path": str(p)}
                for t, p in zip(self.frame_times, self.frame_paths, strict=True)
            ],
            "subtitle_source": str(self.subtitle_source) if self.subtitle_source else None,
            "cues": [
                {"start": round(c.start, 3), "end": round(c.end, 3), "text": c.text}
                for c in self.cues
            ],
            "notes": list(self.notes),
        }

    def write_manifest(self) -> Path:
        path = self.session_dir / "capture.json"
        path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), "utf-8")
        return path


def ensure_tools(config: CaptureConfig) -> None:
    for tool in (config.ffmpeg, config.ffprobe):
        if shutil.which(tool) is None:
            raise CaptureError(
                f"{tool} was not found on PATH. Install FFmpeg, or point at it with "
                "--ffmpeg / --ffprobe (FILM_COPILOT_FFMPEG / FILM_COPILOT_FFPROBE)."
            )


def probe_duration(media_path: Path, config: CaptureConfig) -> float | None:
    command = [
        config.ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=nw=1:nk=1",
        str(media_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        return None
    try:
        return float(result.stdout.strip())
    except ValueError:
        return None


def has_audio_stream(media_path: Path, config: CaptureConfig) -> bool:
    command = [
        config.ffprobe,
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=index",
        "-of",
        "csv=p=0",
        str(media_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    return result.returncode == 0 and bool(result.stdout.strip())


def make_session_dir(config: CaptureConfig, media_path: Path, pause_time: float) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    slug = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in media_path.stem)[:48]
    position = format_timestamp(pause_time).replace(":", "").replace(".", "-")
    root = config.output_dir.expanduser()
    name = f"{stamp}_{slug or 'media'}_{position}"
    session = root / name
    # Two runs on the same pause point within the same second must not share a
    # directory, or the second one overwrites the first one's reports.
    suffix = 2
    while session.exists():
        session = root / f"{name}-{suffix}"
        suffix += 1
    session.mkdir(parents=True)
    return session


def capture_moment(
    media_path: Path,
    pause_time: float,
    capture_config: CaptureConfig,
    subtitle_config: SubtitleConfig,
    *,
    need_audio: bool = True,
    frame_offsets: tuple[float, ...] | None = None,
    session_dir: Path | None = None,
) -> Capture:
    """Slice audio, grab frames and align subtitles around ``pause_time``."""
    if not media_path.exists():
        raise CaptureError(
            f"Media file not found: {media_path}. If VLC runs on another machine "
            "or a different mount point, pass --media with the local path."
        )
    ensure_tools(capture_config)

    duration = probe_duration(media_path, capture_config)
    if duration is not None:
        pause_time = min(max(pause_time, 0.0), max(duration - 0.05, 0.0))

    window_length = max(capture_config.audio_seconds, 1.0)
    window_start = max(pause_time - window_length, 0.0)
    window_end = pause_time

    session_dir = session_dir or make_session_dir(capture_config, media_path, pause_time)
    session_dir.mkdir(parents=True, exist_ok=True)

    notes: list[str] = []

    audio_path: Path | None = None
    if need_audio:
        if has_audio_stream(media_path, capture_config):
            audio_path = _extract_audio(
                media_path, window_start, window_end - window_start, session_dir, capture_config
            )
        else:
            notes.append("Media has no audio stream; the acoustic slice was skipped.")

    offsets = frame_offsets if frame_offsets is not None else capture_config.frame_offsets
    frame_paths: list[Path] = []
    frame_times: list[float] = []
    # Extract oldest first so frame00.jpg is the earliest frame on disk.
    for index, offset in enumerate(sorted(offsets)):
        timestamp = pause_time + offset
        if timestamp < 0:
            timestamp = 0.0
        if duration is not None and timestamp > duration:
            continue
        frame = _extract_frame(media_path, timestamp, index, session_dir, capture_config)
        if frame is not None:
            frame_paths.append(frame)
            frame_times.append(timestamp)
    if not frame_paths:
        notes.append("No frames could be decoded; continuing with audio and text only.")

    cues, subtitle_source, subtitle_note = _resolve_cues(
        media_path, window_start, window_end, capture_config, subtitle_config, session_dir
    )
    if subtitle_note:
        notes.append(subtitle_note)

    # Frames are captured newest-first in time order for readability.
    order = sorted(range(len(frame_times)), key=lambda i: frame_times[i])
    frame_times = [frame_times[i] for i in order]
    frame_paths = [frame_paths[i] for i in order]

    return Capture(
        media_path=media_path,
        pause_time=pause_time,
        window_start=window_start,
        window_end=window_end,
        session_dir=session_dir,
        audio_path=audio_path,
        frame_paths=frame_paths,
        frame_times=frame_times,
        cues=cues,
        subtitle_source=subtitle_source,
        notes=notes,
    )


def _extract_audio(
    media_path: Path,
    start: float,
    duration: float,
    session_dir: Path,
    config: CaptureConfig,
) -> Path:
    fmt = config.audio_format.lower()
    codec = AUDIO_CODECS.get(fmt)
    if codec is None:
        raise CaptureError(
            f"Unsupported audio format '{fmt}'. Choose one of: {', '.join(sorted(AUDIO_CODECS))}."
        )
    destination = session_dir / f"audio.{fmt}"
    command = [
        config.ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{max(duration, 0.5):.3f}",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(config.audio_sample_rate),
        *codec,
        str(destination),
    ]
    _run(command, "extract the audio slice")
    if not destination.exists() or destination.stat().st_size == 0:
        raise CaptureError("FFmpeg produced an empty audio slice.")
    return destination


def _extract_frame(
    media_path: Path, timestamp: float, index: int, session_dir: Path, config: CaptureConfig
) -> Path | None:
    destination = session_dir / f"frame{index:02d}.jpg"
    command = [
        config.ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{timestamp:.3f}",
        "-i",
        str(media_path),
        "-frames:v",
        "1",
        "-vf",
        f"scale={config.frame_width}:-2:flags=bicubic",
        "-q:v",
        str(config.frame_quality),
        str(destination),
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0 or not destination.exists() or destination.stat().st_size == 0:
        return None
    return destination


def _resolve_cues(
    media_path: Path,
    window_start: float,
    window_end: float,
    capture_config: CaptureConfig,
    subtitle_config: SubtitleConfig,
    session_dir: Path,
) -> tuple[list[Cue], Path | None, str | None]:
    source = subtitle_config.path
    note: str | None = None
    if source is None:
        source = find_sidecar(media_path, subtitle_config.language)
    if source is None:
        source = extract_embedded(
            media_path,
            session_dir / "embedded.srt",
            capture_config,
            subtitle_config.language,
        )
    if source is None:
        return (
            [],
            None,
            "No subtitle track was found. Text-stream analysis is degraded; "
            "pass --subtitles to supply an .srt/.vtt/.ass file.",
        )
    try:
        cues = parse_subtitles(source, subtitle_config.encoding)
    except SubtitleError as exc:
        return [], source, str(exc)
    window = cues_in_window(cues, window_start, window_end, subtitle_config)
    if not window:
        note = (
            "No subtitle cue overlaps this interval; check --subtitle-offset if the "
            "track is out of sync."
        )
    return window, source, note


def _run(command: list[str], what: str) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise CaptureError(f"Could not run {command[0]}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        tail = detail[-1] if detail else f"exit code {result.returncode}"
        raise CaptureError(f"FFmpeg failed to {what}: {tail}")
