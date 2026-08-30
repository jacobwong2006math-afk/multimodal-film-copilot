# Multimodal Film Copilot -- GPL v3. See LICENSE.
"""Dual-engine routing from the learner's question."""

from __future__ import annotations

import pytest

from film_copilot.config import Config
from film_copilot.engines import CULTURE, PHONETIC
from film_copilot.pipeline import resolve_engines
from film_copilot.router import route


@pytest.mark.parametrize(
    "question",
    [
        "I can't hear what he said, it's way too fast",
        "What did he say? I didn't catch the last word",
        "Is that flapping or is the t just dropped?",
        "这里连读了吗？完全没听清",
        "why does the pronunciation sound so different from the subtitle",
    ],
)
def test_listening_questions_go_to_engine_one(question):
    assert route(question).engine == PHONETIC


@pytest.mark.parametrize(
    "question",
    [
        "I understand the words but why is that funny?",
        "Is he being sarcastic here?",
        "What's the cultural reference behind this meme?",
        "这个梗是什么意思",
        "What does she really mean by that, it feels like subtext",
    ],
)
def test_comprehension_questions_go_to_engine_two(question):
    assert route(question).engine == CULTURE


def test_empty_question_falls_back_to_the_default_engine():
    decision = route("", default_engine=CULTURE)
    assert decision.engine == CULTURE
    assert "default" in decision.reason


def test_unmatched_question_falls_back_to_the_default_engine():
    decision = route("hmm", default_engine=PHONETIC)
    assert decision.engine == PHONETIC
    assert decision.phonetic_score == 0
    assert decision.culture_score == 0


def test_mixed_question_runs_both_engines():
    decision = route("what did he say and why is that funny?")
    assert decision.engine == "both"


def test_resolve_engines_expands_auto_and_both():
    config = Config()
    engines, decision = resolve_engines("auto", "I can't hear it", config)
    assert engines == [PHONETIC]
    assert decision is not None

    engines, decision = resolve_engines("both", "", config)
    assert engines == [PHONETIC, CULTURE]
    assert decision is None

    engines, _ = resolve_engines("culture", "anything", config)
    assert engines == [CULTURE]
