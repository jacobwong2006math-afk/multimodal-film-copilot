# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""Subtitle parsing, alignment and window selection."""

from __future__ import annotations

from film_copilot.config import SubtitleConfig
from film_copilot.subtitles import (
    Cue,
    cues_in_window,
    find_sidecar,
    format_timestamp,
    parse_subtitles,
    render_transcript,
)

SRT = """\ufeff1
00:00:01,000 --> 00:00:03,500
Did you eat yet?

2
00:00:04,000 --> 00:00:07,250
<i>I was gonna grab something,</i>
but I got caught up.

3
00:00:20,000 --> 00:00:22,000
Sure you did.
"""

VTT = """WEBVTT

00:00:01.000 --> 00:00:03.500
Did you eat yet?

00:00:04.000 --> 00:00:07.250
Not yet.
"""

ASS = """[Script Info]
Title: sample

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.50,Default,,0,0,0,,Did you eat yet?
Dialogue: 0,0:00:04.00,0:00:07.25,Default,,0,0,0,,{\\i1}Nope,{\\i0} not yet.
"""


def test_parses_srt_with_bom_tags_and_multiline(tmp_path):
    path = tmp_path / "scene.srt"
    path.write_text(SRT, "utf-8")
    cues = parse_subtitles(path)
    assert len(cues) == 3
    assert cues[0] == Cue(1.0, 3.5, "Did you eat yet?")
    assert cues[1].text == "I was gonna grab something,\nbut I got caught up."


def test_parses_vtt(tmp_path):
    path = tmp_path / "scene.vtt"
    path.write_text(VTT, "utf-8")
    cues = parse_subtitles(path)
    assert [c.text for c in cues] == ["Did you eat yet?", "Not yet."]


def test_parses_ass_and_strips_override_tags(tmp_path):
    path = tmp_path / "scene.ass"
    path.write_text(ASS, "utf-8")
    cues = parse_subtitles(path)
    assert len(cues) == 2
    # The comma inside the dialogue text must survive field splitting.
    assert cues[1].text == "Nope, not yet."


def test_window_keeps_overlapping_cues_only(tmp_path):
    path = tmp_path / "scene.srt"
    path.write_text(SRT, "utf-8")
    cues = parse_subtitles(path)
    config = SubtitleConfig(pad_before=0.0, pad_after=0.0)
    selected = cues_in_window(cues, 0.0, 8.0, config)
    assert [c.text.split(",")[0] for c in selected] == [
        "Did you eat yet?",
        "I was gonna grab something",
    ]


def test_window_applies_subtitle_offset(tmp_path):
    path = tmp_path / "scene.srt"
    path.write_text(SRT, "utf-8")
    cues = parse_subtitles(path)
    # Subtitles run 19 s ahead: cue 3 (at 20 s) lands at 1 s of media time.
    config = SubtitleConfig(offset_seconds=19.0, pad_before=0.0, pad_after=0.0)
    selected = cues_in_window(cues, 0.5, 2.0, config)
    assert [c.text for c in selected] == ["Sure you did."]
    assert selected[0].start == 1.0


def test_padding_pulls_in_a_cue_that_starts_just_after_the_window(tmp_path):
    path = tmp_path / "scene.srt"
    path.write_text(SRT, "utf-8")
    cues = parse_subtitles(path)
    tight = cues_in_window(cues, 0.0, 3.9, SubtitleConfig(pad_before=0.0, pad_after=0.0))
    padded = cues_in_window(cues, 0.0, 3.9, SubtitleConfig(pad_before=0.0, pad_after=1.0))
    assert len(tight) == 1
    assert len(padded) == 2


def test_find_sidecar_prefers_exact_stem_then_language(tmp_path):
    media = tmp_path / "The Movie.mkv"
    media.write_bytes(b"")
    (tmp_path / "The Movie.zho.srt").write_text("", "utf-8")
    (tmp_path / "The Movie.eng.srt").write_text("", "utf-8")
    assert find_sidecar(media, "eng").name == "The Movie.eng.srt"

    (tmp_path / "The Movie.srt").write_text("", "utf-8")
    assert find_sidecar(media).name == "The Movie.srt"


def test_find_sidecar_ignores_unrelated_files(tmp_path):
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"")
    (tmp_path / "other.srt").write_text("", "utf-8")
    assert find_sidecar(media) is None


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00.000"
    assert format_timestamp(3723.456) == "01:02:03.456"
    assert format_timestamp(-5) == "00:00:00.000"


def test_render_transcript_handles_empty():
    assert "no subtitle cues" in render_transcript([])
