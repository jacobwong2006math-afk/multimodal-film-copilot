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
"""Read playback state from VLC's built-in HTTP interface.

VLC exposes ``/requests/status.xml`` and ``/requests/playlist.xml`` when it is
started with the web interface enabled. Authentication is HTTP Basic with an
empty username and the password given by ``--http-password``.

Only the standard library is used so the copilot has no runtime dependencies.
"""

from __future__ import annotations

import base64
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .config import VLCConfig
from .errors import VLCError


@dataclass
class PlaybackState:
    """A snapshot of what VLC is playing right now."""

    time: float
    length: float
    state: str
    title: str
    media_path: Path | None
    media_uri: str | None

    @property
    def is_paused(self) -> bool:
        return self.state == "paused"


class VLCClient:
    def __init__(self, config: VLCConfig) -> None:
        self._config = config

    # -- HTTP plumbing ----------------------------------------------------
    def _request(self, path: str, params: dict[str, str] | None = None) -> bytes:
        url = f"{self._config.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url)
        token = base64.b64encode(
            f"{self._config.username}:{self._config.password}".encode()
        ).decode()
        request.add_header("Authorization", f"Basic {token}")
        try:
            with urllib.request.urlopen(request, timeout=self._config.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise VLCError(
                    "VLC rejected the password. Start VLC with "
                    "`--http-password <pw>` and pass the same value via "
                    "--vlc-password or FILM_COPILOT_VLC_PASSWORD."
                ) from exc
            raise VLCError(f"VLC returned HTTP {exc.code} for {path}.") from exc
        except urllib.error.URLError as exc:
            raise VLCError(
                f"Cannot reach VLC at {self._config.base_url} ({exc.reason}). "
                "Start it with: vlc --extraintf http --http-host 127.0.0.1 "
                f"--http-port {self._config.port} --http-password <pw>"
            ) from exc

    # -- public API -------------------------------------------------------
    def status(self) -> PlaybackState:
        """Return the current playback position and the media being played."""
        status_xml = self._request("/requests/status.xml")
        state = parse_status(status_xml)
        if state.media_path is None:
            uri = self._current_playlist_uri()
            if uri:
                state.media_uri = uri
                state.media_path = uri_to_path(uri)
        return state

    def pause(self) -> None:
        """Toggle play/pause. VLC has no dedicated 'pause only' command."""
        self._request("/requests/status.xml", {"command": "pl_pause"})

    def seek(self, seconds: float) -> None:
        self._request("/requests/status.xml", {"command": "seek", "val": str(int(seconds))})

    def _current_playlist_uri(self) -> str | None:
        try:
            playlist_xml = self._request("/requests/playlist.xml")
        except VLCError:
            return None
        return parse_playlist_current_uri(playlist_xml)


# -- parsing helpers (kept module level so they are unit testable) --------
def parse_status(payload: bytes) -> PlaybackState:
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise VLCError(f"VLC status.xml was not valid XML: {exc}") from exc

    time_value = _float_child(root, "time", 0.0)
    length = _float_child(root, "length", 0.0)
    state = (root.findtext("state") or "unknown").strip()

    title = ""
    media_uri: str | None = None
    for info in root.iter("info"):
        name = (info.get("name") or "").lower()
        text = (info.text or "").strip()
        if not text:
            continue
        if name in {"title", "filename"} and not title:
            title = text
        elif name == "url" and media_uri is None:
            media_uri = text

    # VLC reports fractional positions; recover sub-second precision when the
    # integer <time> field has been rounded down.
    position = _float_child(root, "position", -1.0)
    if length > 0 and 0.0 <= position <= 1.0:
        precise = position * length
        if abs(precise - time_value) < 1.5:
            time_value = precise

    return PlaybackState(
        time=time_value,
        length=length,
        state=state,
        title=title,
        media_path=uri_to_path(media_uri) if media_uri else None,
        media_uri=media_uri,
    )


def parse_playlist_current_uri(payload: bytes) -> str | None:
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise VLCError(f"VLC playlist.xml was not valid XML: {exc}") from exc
    for leaf in root.iter("leaf"):
        if leaf.get("current"):
            uri = leaf.get("uri")
            if uri:
                return uri
    return None


def uri_to_path(uri: str) -> Path | None:
    """Convert a ``file://`` URI to a local path, ignoring network streams."""
    if not uri:
        return None
    parsed = urllib.parse.urlparse(uri)
    if parsed.scheme and parsed.scheme != "file":
        return None
    if not parsed.scheme:
        return Path(urllib.parse.unquote(uri))
    path = urllib.parse.unquote(parsed.path)
    if parsed.netloc and parsed.netloc not in {"", "localhost"}:
        # UNC style file://server/share/...
        return Path(f"//{parsed.netloc}{path}")
    # Windows paths arrive as /C:/movies/foo.mkv
    if len(path) > 2 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    return Path(path)


def _float_child(root: ElementTree.Element, tag: str, default: float) -> float:
    text = root.findtext(tag)
    if text is None:
        return default
    try:
        return float(text.strip())
    except ValueError:
        return default
