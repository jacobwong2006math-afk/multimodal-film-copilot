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
"""The two diagnostic engines from the architecture spec.

Engine 1 (phonetic) receives audio + subtitles + screenshots.
Engine 2 (culture) receives subtitles + two screenshots and deliberately drops
the audio: its job is social meaning, and leaving the acoustic stream out keeps
the request small and the model focused on the visual/textual evidence.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .capture import Capture
from .config import Config
from .errors import FilmCopilotError
from .subtitles import format_timestamp

PHONETIC = "phonetic"
CULTURE = "culture"

_PHONETIC_SYSTEM = """\
You are Engine 1 of a Multimodal Film Copilot: a phonetics and connected-speech \
auditor for advanced (C1+) English learners.

The learner already knows the words in the subtitles. Their problem is that they \
cannot map the written line onto the sounds they actually hear. Listen to the \
supplied audio slice closely and explain the gap between the two.

Never restate a dictionary definition and never translate the line word for word \
unless a translation is needed to make a phonetic point.

Answer in Markdown with exactly these sections:

## What you actually hear
A narrow, plain-ASCII respelling of the target line(s) as pronounced, aligned \
under the written form. Mark stressed syllables with CAPITALS.

## Reduction and elision mechanisms
A bullet per phenomenon that actually occurs in this audio. Name it (linking, \
elision, flapping, vowel reduction to schwa, assimilation, glottalisation, \
contraction, weak form ...), quote the exact words, and say which sound is \
dropped, changed or joined and why it happens at this speed.

## Shadowing template
The target line rewritten as a shadowing drill: `|` between rhythm groups, \
**bold** on stress anchors, `~` around sounds that are dropped or swallowed. \
Add one short line on the rhythm to copy first.

## Listen again for
Two or three concrete cues to catch on a re-listen, each tied to a timestamp \
inside the slice.

If the audio does not actually contain the subtitle line, say so plainly in one \
sentence before the sections and analyse what is audible instead."""

_CULTURE_SYSTEM = """\
You are Engine 2 of a Multimodal Film Copilot: a context, subtext and cultural \
reference auditor for advanced (C1+) English learners.

The learner understands the literal words. Their problem is social meaning: \
sarcasm, understatement, slang, in-group references, memes, class or regional \
signals, and the gap between what a character says and what they are doing. Use \
the screenshots as primary evidence: read the setting, the props, the body \
language, and above all the reaction on the face of whoever is listening.

Answer in Markdown with exactly these sections:

## Scene read
Two or three sentences on what the screenshots show: where this is, who is \
talking to whom, and what the listener's reaction tells you.

## Literal vs. intended
A small table with the columns `Line`, `Literal meaning`, `Actual social intent`, \
one row per notable line.

## References and register
A bullet per slang term, idiom, meme, allusion or register shift. Give the \
cultural background a non-native speaker would be missing, and say how current \
or dated it is.

## Why it lands
One short paragraph tying the words, the visuals and the reaction together to \
explain the joke, the barb or the tension.

If the screenshots contradict a reading you would take from text alone, say so \
explicitly -- that contrast is the most useful thing you can give the learner."""


@dataclass(frozen=True)
class Engine:
    """One diagnostic engine: which modalities it takes and how it is prompted."""

    key: str
    title: str
    system_prompt: str
    use_audio: bool
    max_frames: int
    default_question: str

    def build_user_prompt(self, capture: Capture, question: str, config: Config) -> str:
        parts = [
            f"Media: {capture.media_path.name}",
            f"Pause point: {format_timestamp(capture.pause_time)}",
            "Interval analysed: "
            f"{format_timestamp(capture.window_start)} -> {format_timestamp(capture.window_end)}",
        ]
        if self.use_audio:
            if capture.audio_path is not None:
                parts.append(
                    "Acoustic stream: attached, "
                    f"{capture.window_end - capture.window_start:.1f}s ending at the pause."
                )
            else:
                parts.append("Acoustic stream: UNAVAILABLE for this capture.")
        if capture.frame_paths:
            # Mirrors the slice the pipeline actually attaches: the most recent
            # frames, ending on the paused one.
            selected = capture.frame_times[-self.max_frames :]
            frames = ", ".join(format_timestamp(t) for t in selected)
            parts.append(
                f"Visual stream: {len(selected)} frame(s) at {frames}, in "
                "chronological order (the last one is the paused frame)."
            )
        else:
            parts.append("Visual stream: UNAVAILABLE for this capture.")
        parts.append("")
        parts.append("Text stream (subtitles aligned to the interval):")
        parts.append(capture.transcript)
        parts.append("")
        parts.append(f"Learner's question: {question or self.default_question}")
        parts.append(
            f"Write the whole answer in {config.llm.target_language}, but keep every "
            "quoted line of dialogue in its original language."
        )
        return "\n".join(parts)


ENGINES: dict[str, Engine] = {
    PHONETIC: Engine(
        key=PHONETIC,
        title="Engine 1 - Phonetic and Speech Phenomenon Audit",
        system_prompt=_PHONETIC_SYSTEM,
        use_audio=True,
        max_frames=3,
        default_question=(
            "I read the subtitle but I cannot hear it in the audio. What is happening "
            "to the sounds?"
        ),
    ),
    CULTURE: Engine(
        key=CULTURE,
        title="Engine 2 - Context, Subtext and Cultural Meme Audit",
        system_prompt=_CULTURE_SYSTEM,
        # The spec pairs this engine with two screenshots and no audio.
        use_audio=False,
        max_frames=2,
        default_question=(
            "I understand the words but not what the character really means. What am I "
            "missing?"
        ),
    ),
}


def get_engine(key: str) -> Engine:
    try:
        return ENGINES[key]
    except KeyError:
        raise FilmCopilotError(
            f"Unknown engine '{key}'. Choose one of: {', '.join(ENGINES)}, auto, both."
        ) from None


#: Hook used by the CLI so ``--engine auto`` can be swapped in tests.
Router = Callable[[str, str], str]
