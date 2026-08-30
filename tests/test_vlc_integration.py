# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""The VLC HTTP path against a real socket.

Stands up a small server that answers like VLC's web interface (Basic auth
with an empty username, status.xml and playlist.xml) so the client's auth
headers, URL building and error handling are exercised for real rather than
mocked out.
"""

from __future__ import annotations

import base64
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from film_copilot.config import Config
from film_copilot.errors import FilmCopilotError, VLCError
from film_copilot.pipeline import resolve_target
from film_copilot.vlc_client import VLCClient

PASSWORD = "s3cret"

STATUS_TEMPLATE = """<?xml version="1.0" encoding="utf-8" standalone="yes" ?>
<root>
  <state>{state}</state>
  <time>9</time>
  <length>10</length>
  <position>0.9</position>
  <information>
    <category name="meta"><info name="filename">scene.mp4</info></category>
  </information>
</root>
"""

PLAYLIST_TEMPLATE = """<?xml version="1.0" encoding="utf-8" standalone="yes" ?>
<node name="Undefined">
  <node name="Playlist">
    <leaf name="scene.mp4" current="current" uri="{uri}"/>
  </node>
</node>
"""


class FakeVLC:
    """Minimal stand-in for VLC's `--extraintf http` interface."""

    def __init__(self, media_uri: str) -> None:
        self.media_uri = media_uri
        self.state = "playing"
        self.commands: list[str] = []
        server_self = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence the test output
                pass

            def do_GET(self):  # noqa: N802 - required by BaseHTTPRequestHandler
                expected = "Basic " + base64.b64encode(f":{PASSWORD}".encode()).decode()
                if self.headers.get("Authorization") != expected:
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="VLC"')
                    self.end_headers()
                    return
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                if "command" in query:
                    command = query["command"][0]
                    server_self.commands.append(command)
                    if command == "pl_pause":
                        server_self.state = (
                            "paused" if server_self.state == "playing" else "playing"
                        )
                if parsed.path == "/requests/status.xml":
                    body = STATUS_TEMPLATE.format(state=server_self.state)
                elif parsed.path == "/requests/playlist.xml":
                    body = PLAYLIST_TEMPLATE.format(uri=server_self.media_uri)
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                payload = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/xml")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._server.server_port
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "FakeVLC":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def clip(tmp_path):
    """A real 10 s clip with a sidecar subtitle file, or skip."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("FFmpeg is required")
    path = tmp_path / "scene.mp4"
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=10",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=10",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    (tmp_path / "scene.srt").write_text(
        "1\n00:00:05,000 --> 00:00:09,000\nI was gonna grab something.\n", "utf-8"
    )
    return path


def make_config(port: int, tmp_path: Path, password: str = PASSWORD) -> Config:
    config = Config()
    config.vlc.port = port
    config.vlc.password = password
    config.capture.output_dir = tmp_path / "sessions"
    config.capture.frame_width = 160
    return config


def test_status_reads_position_and_resolves_the_file(clip, tmp_path):
    with FakeVLC(clip.as_uri()) as vlc:
        state = VLCClient(make_config(vlc.port, tmp_path).vlc).status()
    assert state.state == "playing"
    assert state.time == pytest.approx(9.0)
    # status.xml has no url tag here, so the path must come from playlist.xml.
    assert state.media_path == clip


def test_pause_command_reaches_vlc(clip, tmp_path):
    with FakeVLC(clip.as_uri()) as vlc:
        client = VLCClient(make_config(vlc.port, tmp_path).vlc)
        client.pause()
        assert vlc.commands == ["pl_pause"]
        assert client.status().is_paused


def test_wrong_password_gives_an_actionable_error(clip, tmp_path):
    with FakeVLC(clip.as_uri()) as vlc:
        client = VLCClient(make_config(vlc.port, tmp_path, password="wrong").vlc)
        with pytest.raises(VLCError, match="rejected the password"):
            client.status()


def test_unreachable_vlc_explains_how_to_start_it(tmp_path):
    config = make_config(1, tmp_path)  # nothing listens on port 1
    with pytest.raises(VLCError, match="http-password"):
        VLCClient(config.vlc).status()


def test_full_pipeline_from_vlc_to_a_captured_bundle(clip, tmp_path):
    """VLC reports the position; FFmpeg slices it; the mock backend answers."""
    from film_copilot.pipeline import analyze

    with FakeVLC(clip.as_uri()) as vlc:
        config = make_config(vlc.port, tmp_path)
        target = resolve_target(config, pause_vlc=True)
        assert vlc.commands == ["pl_pause"]
        assert target.media_path == clip
        assert target.pause_time == pytest.approx(9.0)

        capture, results, decision = analyze(
            config, target, "I can't hear what he said", "auto"
        )

    assert decision is not None and decision.engine == "phonetic"
    assert [r.engine.key for r in results] == ["phonetic"]
    assert capture.audio_path is not None and capture.audio_path.exists()
    assert capture.frame_paths
    assert "I was gonna grab something." in capture.transcript
    assert (capture.session_dir / "capture.json").exists()
    assert results[0].report_path is not None and results[0].report_path.exists()


def test_a_stream_without_a_local_path_is_reported_clearly(tmp_path):
    with FakeVLC("https://example.com/live.m3u8") as vlc:
        config = make_config(vlc.port, tmp_path)
        with pytest.raises(FilmCopilotError, match="Pass --media"):
            resolve_target(config)
