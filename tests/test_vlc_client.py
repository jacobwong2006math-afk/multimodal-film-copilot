# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""Parsing of VLC's status.xml / playlist.xml and file URI handling."""

from __future__ import annotations

from pathlib import Path

import pytest

from film_copilot.errors import VLCError
from film_copilot.vlc_client import (
    parse_playlist_current_uri,
    parse_status,
    uri_to_path,
)

STATUS_XML = b"""<?xml version="1.0" encoding="utf-8" standalone="yes" ?>
<root>
  <state>paused</state>
  <time>93</time>
  <length>5400</length>
  <position>0.017314814814815</position>
  <information>
    <category name="meta">
      <info name="filename">Sherlock.S01E01.mkv</info>
      <info name="url">file:///home/u/films/Sherlock.S01E01.mkv</info>
    </category>
  </information>
</root>
"""

PLAYLIST_XML = b"""<?xml version="1.0" encoding="utf-8" standalone="yes" ?>
<node ro="rw" name="Undefined" id="1">
  <node ro="ro" name="Playlist" id="2">
    <leaf ro="rw" name="a.mkv" id="5" uri="file:///home/u/a.mkv" duration="100"/>
    <leaf ro="rw" name="b.mkv" id="6" current="current" uri="file:///home/u/b%20two.mkv"/>
  </node>
</node>
"""


def test_parse_status_extracts_state_and_media():
    state = parse_status(STATUS_XML)
    assert state.state == "paused"
    assert state.is_paused
    assert state.length == 5400
    assert state.title == "Sherlock.S01E01.mkv"
    assert state.media_path == Path("/home/u/films/Sherlock.S01E01.mkv")


def test_parse_status_recovers_subsecond_precision_from_position():
    # <time> is rounded to 93 but position*length gives 93.5.
    state = parse_status(STATUS_XML)
    assert 93.4 < state.time < 93.6


def test_parse_status_keeps_integer_time_when_position_disagrees():
    payload = STATUS_XML.replace(
        b"<position>0.017314814814815</position>", b"<position>0.9</position>"
    )
    state = parse_status(payload)
    assert state.time == 93.0


def test_parse_status_rejects_garbage():
    with pytest.raises(VLCError):
        parse_status(b"not xml at all <")


def test_playlist_returns_current_leaf_uri():
    assert parse_playlist_current_uri(PLAYLIST_XML) == "file:///home/u/b%20two.mkv"


def test_playlist_without_current_item():
    assert parse_playlist_current_uri(b"<node><leaf uri='file:///a.mkv'/></node>") is None


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("file:///home/u/a%20b.mkv", Path("/home/u/a b.mkv")),
        ("file:///C:/movies/foo.mkv", Path("C:/movies/foo.mkv")),
        ("file://localhost/home/u/a.mkv", Path("/home/u/a.mkv")),
        ("/plain/path.mkv", Path("/plain/path.mkv")),
    ],
)
def test_uri_to_path(uri, expected):
    assert uri_to_path(uri) == expected


def test_uri_to_path_ignores_network_streams():
    assert uri_to_path("https://example.com/stream.m3u8") is None
    assert uri_to_path("dvd://") is None
