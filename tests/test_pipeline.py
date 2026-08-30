# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""Engine prompt assembly, modality routing and report writing."""

from __future__ import annotations

from pathlib import Path

import pytest

from film_copilot.capture import Capture
from film_copilot.config import Config
from film_copilot.engines import CULTURE, PHONETIC, get_engine
from film_copilot.errors import FilmCopilotError
from film_copilot.pipeline import analyze, run_engine
from film_copilot.providers.base import ModelRequest, Provider
from film_copilot.subtitles import Cue


class RecordingProvider(Provider):
    """Captures the requests the pipeline builds instead of calling an API."""

    name = "recording"

    def __init__(self):
        self.requests: list[ModelRequest] = []

    def complete(self, request: ModelRequest) -> str:
        self.requests.append(request)
        return f"answer for {request.engine_key}"

    def describe(self) -> str:
        return "recording:test"


@pytest.fixture
def fake_capture(tmp_path):
    session = tmp_path / "session"
    session.mkdir()
    audio = session / "audio.wav"
    audio.write_bytes(b"RIFF----WAVEfmt ")
    frames = []
    for index in range(3):
        frame = session / f"frame{index:02d}.jpg"
        frame.write_bytes(b"\xff\xd8\xff\xd9")
        frames.append(frame)
    return Capture(
        media_path=Path("/films/Sherlock.mkv"),
        pause_time=93.5,
        window_start=81.5,
        window_end=93.5,
        session_dir=session,
        audio_path=audio,
        frame_paths=frames,
        frame_times=[87.5, 91.0, 93.5],
        cues=[Cue(90.0, 93.0, "I was gonna grab something.")],
        subtitle_source=Path("/films/Sherlock.srt"),
    )


def test_phonetic_engine_receives_audio_and_all_frames(fake_capture):
    provider = RecordingProvider()
    run_engine(get_engine(PHONETIC), fake_capture, "what did he say", Config(), provider)
    request = provider.requests[0]
    assert request.audio_path is not None
    assert len(request.image_paths) == 3
    assert request.engine_key == PHONETIC


def test_culture_engine_drops_audio_and_keeps_two_frames(fake_capture):
    provider = RecordingProvider()
    run_engine(get_engine(CULTURE), fake_capture, "why is that funny", Config(), provider)
    request = provider.requests[0]
    assert request.audio_path is None
    # The two most recent frames, ending on the paused frame.
    assert request.image_paths == fake_capture.frame_paths[-2:]


def test_prompt_frame_list_matches_the_frames_actually_attached(fake_capture):
    provider = RecordingProvider()
    run_engine(get_engine(CULTURE), fake_capture, "", Config(), provider)
    request = provider.requests[0]
    assert request.image_paths == fake_capture.frame_paths[-2:]
    # 91.0 s and 93.5 s are the two most recent frames; 87.5 s must not appear.
    assert "00:01:31.000, 00:01:33.500" in request.user_prompt
    assert "00:01:27.500" not in request.user_prompt


def test_prompt_carries_all_three_modalities_and_the_question(fake_capture):
    provider = RecordingProvider()
    run_engine(get_engine(PHONETIC), fake_capture, "what did he say", Config(), provider)
    prompt = provider.requests[0].user_prompt
    assert "Sherlock.mkv" in prompt
    assert "00:01:33.500" in prompt
    assert "I was gonna grab something." in prompt
    assert "what did he say" in prompt
    assert "Acoustic stream: attached" in prompt


def test_prompt_uses_the_engine_default_question_when_none_is_given(fake_capture):
    provider = RecordingProvider()
    run_engine(get_engine(CULTURE), fake_capture, "", Config(), provider)
    assert "what the character really means" in provider.requests[0].user_prompt


def test_prompt_requests_the_configured_answer_language(fake_capture):
    config = Config()
    config.llm.target_language = "Simplified Chinese"
    provider = RecordingProvider()
    run_engine(get_engine(PHONETIC), fake_capture, "", config, provider)
    assert "Simplified Chinese" in provider.requests[0].user_prompt


def test_missing_modalities_are_flagged_in_the_prompt(fake_capture):
    fake_capture.audio_path = None
    fake_capture.frame_paths = []
    fake_capture.frame_times = []
    provider = RecordingProvider()
    run_engine(get_engine(PHONETIC), fake_capture, "", Config(), provider)
    prompt = provider.requests[0].user_prompt
    assert "Acoustic stream: UNAVAILABLE" in prompt
    assert "Visual stream: UNAVAILABLE" in prompt


def test_unknown_engine_is_rejected():
    with pytest.raises(FilmCopilotError, match="Unknown engine"):
        get_engine("vibes")


def test_analyze_runs_both_engines_and_writes_reports(monkeypatch, fake_capture):
    provider = RecordingProvider()
    monkeypatch.setattr(
        "film_copilot.pipeline.build_capture", lambda config, target, keys: fake_capture
    )
    target = type("T", (), {"media_path": fake_capture.media_path, "pause_time": 93.5})()
    capture, results, decision = analyze(
        Config(), target, "what did he say and why is it funny", "auto", provider
    )
    assert [r.engine.key for r in results] == [PHONETIC, CULTURE]
    assert decision is not None and decision.engine == "both"
    for result in results:
        assert result.report_path is not None and result.report_path.exists()
        text = result.report_path.read_text("utf-8")
        assert result.engine.title in text
        assert "recording:test" in text
    assert (capture.session_dir / "capture.json").exists()
