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
"""End-to-end orchestration: VLC -> FFmpeg -> routing -> engines -> report."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .capture import Capture, capture_moment
from .config import Config
from .engines import CULTURE, ENGINES, PHONETIC, Engine, get_engine
from .errors import FilmCopilotError
from .providers import ModelRequest, Provider, build_provider
from .router import RoutingDecision, route
from .subtitles import format_timestamp
from .vlc_client import PlaybackState, VLCClient


@dataclass
class Target:
    """Which file, and which moment in it, to analyse."""

    media_path: Path
    pause_time: float
    source: str
    state: PlaybackState | None = None


@dataclass
class EngineResult:
    engine: Engine
    question: str
    answer: str
    report_path: Path | None = None


def resolve_engines(
    requested: str, question: str, config: Config
) -> tuple[list[str], RoutingDecision | None]:
    """Turn ``--engine`` into a concrete list of engines to run."""
    requested = (requested or "auto").lower()
    if requested == "auto":
        decision = route(question, config.default_engine)
        engines = [PHONETIC, CULTURE] if decision.engine == "both" else [decision.engine]
        return engines, decision
    if requested == "both":
        return [PHONETIC, CULTURE], None
    return [get_engine(requested).key], None


def resolve_target(
    config: Config,
    *,
    media: Path | None = None,
    at: float | None = None,
    pause_vlc: bool = False,
) -> Target:
    """Find the media file and pause point, preferring explicit overrides."""
    if media is not None and at is not None:
        return Target(media_path=media.expanduser(), pause_time=at, source="manual")

    client = VLCClient(config.vlc)
    if pause_vlc:
        state = client.status()
        if not state.is_paused:
            client.pause()
    state = client.status()

    resolved_media = media.expanduser() if media is not None else state.media_path
    if resolved_media is None:
        raise FilmCopilotError(
            "VLC is running but did not report a local file path "
            f"(title: {state.title or 'unknown'}). Pass --media /path/to/file."
        )
    return Target(
        media_path=resolved_media,
        pause_time=at if at is not None else state.time,
        source="vlc",
        state=state,
    )


def build_capture(config: Config, target: Target, engine_keys: list[str]) -> Capture:
    """Capture once, with the widest set of modalities any chosen engine needs."""
    need_audio = any(ENGINES[key].use_audio for key in engine_keys)
    max_frames = max(ENGINES[key].max_frames for key in engine_keys)
    offsets = config.capture.frame_offsets[:max_frames] or config.capture.frame_offsets
    return capture_moment(
        target.media_path,
        target.pause_time,
        config.capture,
        config.subtitles,
        need_audio=need_audio,
        frame_offsets=tuple(offsets),
    )


def run_engine(
    engine: Engine,
    capture: Capture,
    question: str,
    config: Config,
    provider: Provider,
) -> EngineResult:
    # Engine 2 wants the paused frame plus the one before it; taking from the
    # end keeps the most recent context when more frames were captured.
    images = capture.frame_paths[-engine.max_frames :] if capture.frame_paths else []
    request = ModelRequest(
        system_prompt=engine.system_prompt,
        user_prompt=engine.build_user_prompt(capture, question, config),
        image_paths=list(images),
        audio_path=capture.audio_path if engine.use_audio else None,
        engine_key=engine.key,
    )
    answer = provider.complete(request)
    return EngineResult(engine=engine, question=question, answer=answer)


def analyze(
    config: Config,
    target: Target,
    question: str,
    requested_engine: str = "auto",
    provider: Provider | None = None,
) -> tuple[Capture, list[EngineResult], RoutingDecision | None]:
    engine_keys, decision = resolve_engines(requested_engine, question, config)
    capture = build_capture(config, target, engine_keys)
    capture.write_manifest()

    provider = provider or build_provider(config.llm)
    results: list[EngineResult] = []
    for key in engine_keys:
        engine = get_engine(key)
        result = run_engine(engine, capture, question, config, provider)
        result.report_path = write_report(capture, result, provider)
        results.append(result)
    return capture, results, decision


def write_report(capture: Capture, result: EngineResult, provider: Provider) -> Path:
    path = capture.session_dir / f"{result.engine.key}.md"
    header = [
        f"# {result.engine.title}",
        "",
        f"- Media: `{capture.media_path.name}`",
        f"- Pause point: `{format_timestamp(capture.pause_time)}`",
        "- Interval: "
        f"`{format_timestamp(capture.window_start)} -> {format_timestamp(capture.window_end)}`",
        f"- Backend: `{provider.describe()}`",
        f"- Question: {result.question or '(default for this engine)'}",
        "",
        "## Subtitles in interval",
        "",
        "```text",
        capture.transcript,
        "```",
        "",
        "---",
        "",
        "",
    ]
    path.write_text("\n".join(header) + result.answer + "\n", "utf-8")
    return path
