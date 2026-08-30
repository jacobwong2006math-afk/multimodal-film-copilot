# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""Request payload shapes and response extraction for each backend."""

from __future__ import annotations

import base64

import pytest

from film_copilot.config import LLMConfig
from film_copilot.errors import ConfigError, ProviderError
from film_copilot.providers import build_provider
from film_copilot.providers.base import ModelRequest
from film_copilot.providers.gemini import GeminiProvider
from film_copilot.providers.openai_compat import OpenAICompatibleProvider


@pytest.fixture
def request_with_media(tmp_path):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"RIFFwave")
    frame = tmp_path / "frame00.jpg"
    frame.write_bytes(b"\xff\xd8jpeg")
    return ModelRequest(
        system_prompt="you are engine 1",
        user_prompt="explain this",
        image_paths=[frame],
        audio_path=audio,
        engine_key="phonetic",
    )


def capture_post(monkeypatch, module, response):
    sent = {}

    def fake_post(url, payload, headers, timeout):
        sent["url"] = url
        sent["payload"] = payload
        sent["headers"] = headers
        return response

    monkeypatch.setattr(f"{module}.post_json", fake_post)
    return sent


def test_openai_payload_carries_image_and_audio_parts(monkeypatch, request_with_media):
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "test-key")
    sent = capture_post(
        monkeypatch,
        "film_copilot.providers.openai_compat",
        {"choices": [{"message": {"content": "the answer"}}]},
    )
    provider = OpenAICompatibleProvider(LLMConfig(provider="openai", model="m"))
    assert provider.complete(request_with_media) == "the answer"

    assert sent["url"] == "https://api.openai.com/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer test-key"
    messages = sent["payload"]["messages"]
    assert messages[0] == {"role": "system", "content": "you are engine 1"}
    kinds = [part["type"] for part in messages[1]["content"]]
    assert kinds == ["text", "image_url", "input_audio"]
    audio_part = messages[1]["content"][2]["input_audio"]
    assert audio_part["format"] == "wav"
    assert base64.b64decode(audio_part["data"]) == b"RIFFwave"


def test_openai_omits_audio_when_the_engine_does_not_use_it(monkeypatch, request_with_media):
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "test-key")
    request_with_media.audio_path = None
    sent = capture_post(
        monkeypatch,
        "film_copilot.providers.openai_compat",
        {"choices": [{"message": {"content": "ok"}}]},
    )
    OpenAICompatibleProvider(LLMConfig(model="m")).complete(request_with_media)
    kinds = [part["type"] for part in sent["payload"]["messages"][1]["content"]]
    assert "input_audio" not in kinds


def test_openai_falls_back_to_the_audio_transcript(monkeypatch, request_with_media):
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "test-key")
    capture_post(
        monkeypatch,
        "film_copilot.providers.openai_compat",
        {"choices": [{"message": {"content": "", "audio": {"transcript": "spoken answer"}}}]},
    )
    provider = OpenAICompatibleProvider(LLMConfig(model="m"))
    assert provider.complete(request_with_media) == "spoken answer"


def test_openai_rejects_an_unsupported_audio_container(monkeypatch, request_with_media, tmp_path):
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "test-key")
    weird = tmp_path / "audio.opus"
    weird.write_bytes(b"x")
    request_with_media.audio_path = weird
    with pytest.raises(ProviderError, match="not accepted"):
        OpenAICompatibleProvider(LLMConfig(model="m")).complete(request_with_media)


def test_openai_reports_an_empty_response(monkeypatch, request_with_media):
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "test-key")
    capture_post(monkeypatch, "film_copilot.providers.openai_compat", {"choices": []})
    with pytest.raises(ProviderError, match="no choices"):
        OpenAICompatibleProvider(LLMConfig(model="m")).complete(request_with_media)


def test_gemini_payload_uses_inline_data_parts(monkeypatch, request_with_media):
    monkeypatch.setenv("FILM_COPILOT_API_KEY", "test-key")
    sent = capture_post(
        monkeypatch,
        "film_copilot.providers.gemini",
        {"candidates": [{"content": {"parts": [{"text": "gemini answer"}]}}]},
    )
    config = LLMConfig(
        provider="gemini",
        model="gemini-2.0-flash",
        base_url="https://generativelanguage.googleapis.com/v1beta",
    )
    assert GeminiProvider(config).complete(request_with_media) == "gemini answer"
    assert sent["url"].endswith("/models/gemini-2.0-flash:generateContent")
    assert sent["headers"]["x-goog-api-key"] == "test-key"
    parts = sent["payload"]["contents"][0]["parts"]
    assert parts[0]["text"] == "explain this"
    assert parts[1]["inline_data"]["mime_type"] == "image/jpeg"
    assert parts[2]["inline_data"]["mime_type"] == "audio/wav"
    assert sent["payload"]["systemInstruction"]["parts"][0]["text"] == "you are engine 1"


def test_mock_provider_needs_no_key_and_describes_the_bundle(request_with_media, monkeypatch):
    monkeypatch.delenv("FILM_COPILOT_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    provider = build_provider(LLMConfig(provider="mock"))
    answer = provider.complete(request_with_media)
    assert "audio.wav" in answer
    assert "frame00.jpg" in answer
    assert "phonetic" in answer
    assert "explain this" in answer


def test_unknown_provider_is_rejected():
    with pytest.raises(ConfigError, match="Unknown provider"):
        build_provider(LLMConfig(provider="telepathy"))
