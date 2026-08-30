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
"""Command line interface for the Multimodal Film Copilot."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .capture import capture_moment
from .config import Config
from .engines import ENGINES
from .errors import FilmCopilotError, VLCError
from .pipeline import analyze, resolve_engines, resolve_target
from .router import route
from .subtitles import format_timestamp
from .vlc_client import VLCClient

ENGINE_CHOICES = sorted(ENGINES) + ["auto", "both"]


def parse_time(value: str) -> float:
    """Accept seconds (``93.5``) or a clock position (``1:33``, ``00:01:33.5``)."""
    value = value.strip()
    if not value:
        raise argparse.ArgumentTypeError("empty timestamp")
    if ":" in value:
        parts = value.split(":")
        if len(parts) > 3:
            raise argparse.ArgumentTypeError(f"invalid timestamp: {value}")
        total = 0.0
        for part in parts:
            total = total * 60 + float(part.replace(",", "."))
        return total
    return float(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="film-copilot",
        description=(
            "Pause a film in VLC, slice the audio/frames/subtitles around that "
            "moment with FFmpeg, and route the bundle to a multimodal model."
        ),
    )
    parser.add_argument("--version", action="version", version=f"film-copilot {__version__}")
    parser.add_argument("--config", type=Path, help="path to a TOML config file")

    common = argparse.ArgumentParser(add_help=False)
    vlc_group = common.add_argument_group("VLC")
    vlc_group.add_argument("--vlc-host", help="default 127.0.0.1")
    vlc_group.add_argument("--vlc-port", type=int, help="default 8080")
    vlc_group.add_argument("--vlc-password", help="value passed to VLC's --http-password")

    capture_group = common.add_argument_group("capture")
    capture_group.add_argument("--media", type=Path, help="analyse this file instead of asking VLC")
    capture_group.add_argument(
        "--at", type=parse_time, metavar="TIME", help="pause point in seconds or hh:mm:ss"
    )
    capture_group.add_argument(
        "--audio-seconds", type=float, help="length of the acoustic slice (default 12)"
    )
    capture_group.add_argument("--audio-format", choices=["wav", "mp3", "flac", "m4a"])
    capture_group.add_argument(
        "--frame-offsets",
        help="comma separated offsets from the pause point, e.g. '0,-2.5,-6'",
    )
    capture_group.add_argument("--output-dir", type=Path, help="where capture sessions are written")
    capture_group.add_argument("--ffmpeg", help="path to the ffmpeg binary")
    capture_group.add_argument("--ffprobe", help="path to the ffprobe binary")

    subtitle_group = common.add_argument_group("subtitles")
    subtitle_group.add_argument("--subtitles", type=Path, help="explicit .srt/.vtt/.ass file")
    subtitle_group.add_argument(
        "--subtitle-offset", type=float, help="seconds the subtitle file runs ahead of the audio"
    )
    subtitle_group.add_argument("--subtitle-language", help="preferred language tag, e.g. 'eng'")

    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser(
        "doctor", parents=[common], help="check FFmpeg, VLC and credentials"
    )
    doctor.set_defaults(func=cmd_doctor)

    status = subparsers.add_parser(
        "status", parents=[common], help="show what VLC is currently playing"
    )
    status.set_defaults(func=cmd_status)

    capture = subparsers.add_parser(
        "capture", parents=[common], help="slice audio/frames/subtitles without calling a model"
    )
    capture.set_defaults(func=cmd_capture)

    ask = subparsers.add_parser(
        "ask", parents=[common], help="capture the current moment and run a diagnostic engine"
    )
    _add_model_arguments(ask)
    ask.add_argument("question", nargs="*", help="what you did not understand")
    ask.set_defaults(func=cmd_ask)

    watch = subparsers.add_parser(
        "watch", parents=[common], help="run `ask` whenever a global hotkey is pressed"
    )
    _add_model_arguments(watch)
    watch.add_argument("--hotkey", help="pynput hotkey spec, default <ctrl>+<alt>+a")
    watch.set_defaults(func=cmd_watch)

    route_cmd = subparsers.add_parser("route", help="show which engine a question would go to")
    route_cmd.add_argument("question", nargs="+")
    route_cmd.set_defaults(func=cmd_route)

    selftest = subparsers.add_parser(
        "selftest",
        parents=[common],
        help="build a synthetic clip with FFmpeg and run the whole pipeline offline",
    )
    selftest.add_argument("--keep", action="store_true", help="keep the generated clip")
    selftest.set_defaults(func=cmd_selftest)

    return parser


def _add_model_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("model")
    group.add_argument(
        "-e", "--engine", choices=ENGINE_CHOICES, default="auto", help="default: auto"
    )
    group.add_argument("--provider", help="mock, openai, openai-compatible or gemini")
    group.add_argument("--model", help="model name to request")
    group.add_argument("--base-url", help="OpenAI-compatible endpoint root")
    group.add_argument("--api-key-env", help="env var holding the API key")
    group.add_argument("--language", help="language for the answer, default English")
    group.add_argument("--pause-vlc", action="store_true", help="pause VLC before capturing")
    group.add_argument("--quiet", action="store_true", help="print only the model answer")


def apply_overrides(config: Config, args: argparse.Namespace) -> Config:
    """CLI flags win over the config file and the environment."""
    mapping = {
        "vlc_host": ("vlc", "host"),
        "vlc_port": ("vlc", "port"),
        "vlc_password": ("vlc", "password"),
        "audio_seconds": ("capture", "audio_seconds"),
        "audio_format": ("capture", "audio_format"),
        "output_dir": ("capture", "output_dir"),
        "ffmpeg": ("capture", "ffmpeg"),
        "ffprobe": ("capture", "ffprobe"),
        "subtitles": ("subtitles", "path"),
        "subtitle_offset": ("subtitles", "offset_seconds"),
        "subtitle_language": ("subtitles", "language"),
        "provider": ("llm", "provider"),
        "model": ("llm", "model"),
        "base_url": ("llm", "base_url"),
        "api_key_env": ("llm", "api_key_env"),
        "language": ("llm", "target_language"),
    }
    for attr, (section, field_name) in mapping.items():
        value = getattr(args, attr, None)
        if value is not None:
            setattr(getattr(config, section), field_name, value)

    offsets = getattr(args, "frame_offsets", None)
    if offsets:
        try:
            config.capture.frame_offsets = tuple(
                float(part) for part in offsets.split(",") if part.strip()
            )
        except ValueError:
            raise FilmCopilotError(f"Could not parse --frame-offsets '{offsets}'.") from None
    hotkey = getattr(args, "hotkey", None)
    if hotkey:
        config.hotkey = hotkey
    return config


# -- commands -------------------------------------------------------------
def cmd_doctor(config: Config, args: argparse.Namespace) -> int:
    ok = True
    print("Multimodal Film Copilot - environment check\n")

    for tool in (config.capture.ffmpeg, config.capture.ffprobe):
        path = shutil.which(tool)
        if path:
            print(f"  [ok]   {tool}: {path}")
        else:
            ok = False
            print(f"  [FAIL] {tool}: not on PATH - install FFmpeg")

    try:
        state = VLCClient(config.vlc).status()
        print(f"  [ok]   VLC at {config.vlc.base_url}: {state.state}")
        if state.media_path:
            print(f"         playing {state.media_path}")
    except VLCError as exc:
        ok = False
        print(f"  [FAIL] VLC: {exc}")

    provider = config.llm.provider
    if provider == "mock":
        print("  [ok]   provider: mock (no API key needed)")
    else:
        try:
            config.llm.api_key()
            print(f"  [ok]   provider: {provider}, API key found in the environment")
        except FilmCopilotError as exc:
            ok = False
            print(f"  [FAIL] provider: {exc}")

    print(f"\n  captures are written to {config.capture.output_dir.expanduser()}")
    print("\nAll good." if ok else "\nSome checks failed; see above.")
    return 0 if ok else 1


def cmd_status(config: Config, args: argparse.Namespace) -> int:
    state = VLCClient(config.vlc).status()
    print(f"state    : {state.state}")
    print(f"title    : {state.title or '(unknown)'}")
    print(f"position : {format_timestamp(state.time)} / {format_timestamp(state.length)}")
    print(f"file     : {state.media_path or state.media_uri or '(not a local file)'}")
    return 0


def cmd_capture(config: Config, args: argparse.Namespace) -> int:
    target = resolve_target(config, media=args.media, at=args.at)
    capture = capture_moment(
        target.media_path,
        target.pause_time,
        config.capture,
        config.subtitles,
    )
    manifest = capture.write_manifest()
    print(f"session   : {capture.session_dir}")
    print(
        "interval  : "
        f"{format_timestamp(capture.window_start)} -> {format_timestamp(capture.window_end)}"
    )
    print(f"audio     : {capture.audio_path or '(none)'}")
    for time_value, path in zip(capture.frame_times, capture.frame_paths, strict=True):
        print(f"frame     : {format_timestamp(time_value)}  {path}")
    print(f"subtitles : {capture.subtitle_source or '(none found)'}")
    print(f"manifest  : {manifest}")
    print("\n" + capture.transcript)
    for note in capture.notes:
        print(f"\nnote: {note}")
    return 0


def cmd_ask(config: Config, args: argparse.Namespace) -> int:
    question = " ".join(args.question).strip()
    target = resolve_target(config, media=args.media, at=args.at, pause_vlc=args.pause_vlc)
    return _run_analysis(config, args, target, question)


def _run_analysis(config: Config, args, target, question: str) -> int:
    quiet = getattr(args, "quiet", False)
    if not quiet:
        print(
            f"[capture] {target.media_path.name} @ {format_timestamp(target.pause_time)}",
            flush=True,
        )
        engine_keys, decision = resolve_engines(args.engine, question, config)
        if decision is not None:
            print(
                f"[route]   {' + '.join(engine_keys)} ({decision.reason})",
                flush=True,
            )
        else:
            print(f"[route]   {' + '.join(engine_keys)} (explicit)", flush=True)
        print(f"[model]   {config.llm.provider}:{config.llm.model}", flush=True)

    capture, results, _ = analyze(config, target, question, args.engine)

    for note in capture.notes:
        if not quiet:
            print(f"[note]    {note}", flush=True)

    for result in results:
        print()
        if not quiet:
            print(f"{'=' * 72}\n{result.engine.title}\n{'=' * 72}\n")
        print(result.answer)
    if not quiet:
        print(f"\n[saved]   {capture.session_dir}")
    return 0


def cmd_watch(config: Config, args: argparse.Namespace) -> int:
    from .hotkey import run_hotkey_loop

    def on_trigger() -> None:
        try:
            target = resolve_target(config, media=args.media, at=None, pause_vlc=args.pause_vlc)
            _run_analysis(config, args, target, "")
        except FilmCopilotError as exc:
            print(f"error: {exc}", file=sys.stderr)

    print(f"Watching for {config.hotkey}. Press Ctrl-C to stop.")
    run_hotkey_loop(config.hotkey, on_trigger)
    return 0


def cmd_route(config: Config, args: argparse.Namespace) -> int:
    question = " ".join(args.question)
    decision = route(question, config.default_engine)
    print(f"engine  : {decision.engine}")
    print(f"reason  : {decision.reason}")
    print(f"scores  : phonetic={decision.phonetic_score:.1f} culture={decision.culture_score:.1f}")
    return 0


SELFTEST_SRT = """1
00:00:00,500 --> 00:00:03,000
Did you eat yet?

2
00:00:03,200 --> 00:00:06,500
I was gonna grab something, but I got caught up.

3
00:00:06,800 --> 00:00:10,000
Sure you did. That's what you said yesterday.
"""


def cmd_selftest(config: Config, args: argparse.Namespace) -> int:
    """Prove the FFmpeg + routing + prompt path works with no VLC and no network."""
    import tempfile

    ffmpeg = config.capture.ffmpeg
    if shutil.which(ffmpeg) is None:
        raise FilmCopilotError(f"{ffmpeg} is not on PATH; install FFmpeg first.")

    workdir = Path(tempfile.mkdtemp(prefix="film-copilot-selftest-"))
    clip = workdir / "sample_scene.mp4"
    command = [
        ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x360:rate=24:duration=12",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=44100:duration=12",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(clip),
    ]
    print(f"[selftest] generating {clip}", flush=True)
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        raise FilmCopilotError(
            "FFmpeg could not build the sample clip: "
            + (result.stderr.strip().splitlines() or ["unknown error"])[-1]
        )
    (workdir / "sample_scene.srt").write_text(SELFTEST_SRT, "utf-8")

    config.llm.provider = "mock"
    config.subtitles.path = None
    args.engine = "both"
    args.quiet = False
    target = resolve_target(config, media=clip, at=10.0)
    code = _run_analysis(config, args, target, "")

    if args.keep:
        print(f"\n[selftest] sample clip kept at {workdir}")
    else:
        shutil.rmtree(workdir, ignore_errors=True)
    return code


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = Config.load(args.config)
        config = apply_overrides(config, args)
        return args.func(config, args)
    except FilmCopilotError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
