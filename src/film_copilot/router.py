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
"""Pick a diagnostic engine from the learner's question.

Deliberately a keyword scorer rather than a model call: routing has to run
before the expensive request, must work offline, and a wrong guess is cheap to
override with ``--engine``. English and Chinese cues are both recognised
because the target user is a Chinese-speaking advanced English learner.
"""

from __future__ import annotations

from dataclasses import dataclass

from .engines import CULTURE, PHONETIC

# (keyword, weight) -- multi-word phrases are stronger signals than bare words.
_PHONETIC_CUES: tuple[tuple[str, float], ...] = (
    ("what did he say", 3.0),
    ("what did she say", 3.0),
    ("what did they say", 3.0),
    ("did not catch", 2.5),
    ("didn't catch", 2.5),
    ("can't hear", 2.5),
    ("cannot hear", 2.5),
    ("can't make out", 2.5),
    ("connected speech", 3.0),
    ("too fast", 2.0),
    ("speaks fast", 2.0),
    ("linking", 2.0),
    ("elision", 3.0),
    ("elide", 2.5),
    ("reduction", 2.5),
    ("reduced", 1.5),
    ("flapping", 3.0),
    ("assimilation", 2.5),
    ("schwa", 3.0),
    ("weak form", 2.5),
    ("liaison", 2.5),
    ("pronounc", 2.0),
    ("pronunciation", 2.0),
    ("accent", 1.5),
    ("intonation", 2.0),
    ("stress", 1.5),
    ("syllable", 2.0),
    ("mumbl", 2.5),
    ("slur", 2.0),
    ("swallow", 1.5),
    ("hear", 1.5),
    ("heard", 1.2),
    ("listen", 1.2),
    ("sound", 1.2),
    ("audio", 1.2),
    ("shadow", 1.5),
    ("听不清", 3.0),
    ("听不懂", 2.5),
    ("没听清", 3.0),
    ("连读", 3.0),
    ("吞音", 3.0),
    ("弱读", 3.0),
    ("发音", 2.5),
    ("语音", 2.0),
    ("口音", 2.0),
    ("语速", 2.5),
    ("重音", 2.0),
)

_CULTURE_CUES: tuple[tuple[str, float], ...] = (
    ("what does he mean", 3.0),
    ("what does she mean", 3.0),
    ("what do they mean", 3.0),
    ("what does that mean", 2.5),
    ("why is that funny", 3.0),
    ("why is this funny", 3.0),
    ("what's the joke", 3.0),
    ("dont get the joke", 3.0),
    ("don't get the joke", 3.0),
    ("sarcas", 3.0),
    ("ironic", 2.5),
    ("irony", 2.5),
    ("subtext", 3.0),
    ("implication", 2.5),
    ("imply", 2.0),
    ("innuendo", 3.0),
    ("euphemism", 2.5),
    ("metaphor", 2.5),
    ("idiom", 2.5),
    ("slang", 3.0),
    ("meme", 3.0),
    ("reference", 2.0),
    ("allusion", 2.5),
    ("cultur", 2.5),
    ("background", 1.5),
    ("context", 1.5),
    ("insult", 2.0),
    ("rude", 1.8),
    ("polite", 1.8),
    ("tone", 1.5),
    ("attitude", 1.8),
    ("body language", 2.5),
    ("expression", 1.5),
    ("why", 1.2),
    ("mean", 1.2),
    ("joke", 2.0),
    ("funny", 2.0),
    ("什么意思", 3.0),
    ("梗", 3.0),
    ("笑点", 3.0),
    ("讽刺", 3.0),
    ("反讽", 3.0),
    ("潜台词", 3.0),
    ("言外之意", 3.0),
    ("文化", 2.5),
    ("俚语", 3.0),
    ("双关", 2.5),
    ("为什么", 1.5),
    ("暗示", 2.5),
)


@dataclass(frozen=True)
class RoutingDecision:
    engine: str
    reason: str
    phonetic_score: float
    culture_score: float


def _score_against(text: str, cues: tuple[tuple[str, float], ...]) -> float:
    """Sum the weights of matching cues, longest phrase first.

    Matched text is consumed so that "why is that funny" scores once rather
    than also collecting the weights of the bare words "why" and "funny" it
    contains. Without this, a question with one long phrase per category would
    never come out even and mixed questions could not route to both engines.
    """
    remaining = text
    total = 0.0
    for cue, weight in sorted(cues, key=lambda item: -len(item[0])):
        if cue in remaining:
            remaining = remaining.replace(cue, " ")
            total += weight
    return total


def score(question: str) -> tuple[float, float]:
    text = (question or "").lower()
    return _score_against(text, _PHONETIC_CUES), _score_against(text, _CULTURE_CUES)


def route(question: str, default_engine: str = PHONETIC) -> RoutingDecision:
    """Choose between the phonetic and the culture engine."""
    phonetic, culture = score(question)
    if not (question or "").strip():
        return RoutingDecision(
            engine=default_engine,
            reason="no question supplied, using the configured default engine",
            phonetic_score=phonetic,
            culture_score=culture,
        )
    if phonetic == 0 and culture == 0:
        return RoutingDecision(
            engine=default_engine,
            reason="no routing cues matched, using the configured default engine",
            phonetic_score=phonetic,
            culture_score=culture,
        )
    if abs(phonetic - culture) < 0.5:
        # A genuinely mixed question ("what did he say and why is it funny?")
        # is better served by both reports than by a coin flip.
        return RoutingDecision(
            engine="both",
            reason=f"question scores evenly ({phonetic:.1f} vs {culture:.1f})",
            phonetic_score=phonetic,
            culture_score=culture,
        )
    engine = PHONETIC if phonetic > culture else CULTURE
    return RoutingDecision(
        engine=engine,
        reason=(
            f"listening cues {phonetic:.1f} vs comprehension cues {culture:.1f}"
        ),
        phonetic_score=phonetic,
        culture_score=culture,
    )
