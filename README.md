# Multimodal Film Copilot

An AI-assisted video player architecture designed to help advanced English learners (C1 level and above) fully understand the pronunciation, subtext, and cultural context of films and television series.

---

## Core Pain Points

At an advanced stage of language learning, traditional tools like dictionary lookups or full-sentence translations no longer solve the primary obstacles. Learners frequently encounter two main barriers:

1. **Fast Connected Speech (Listening Barriers):** Actors speak at rapid speeds, involving phonetic phenomena such as vowel reduction, elision, and flapping. Even when learners recognize every word in the subtitles, they often cannot distinguish the actual pronunciation in the audio track, even after multiple playbacks.
2. **Cultural Context and Subtext (Comprehension Barriers):** The literal meaning of a line may be simple, but the actor might use sarcasm, slang, local subcultures, or internet memes. Because text-only large language models cannot see the visual track, they provide rigid literal translations, leaving learners unable to understand the humor or true social intentions.

Most existing video learning extensions function essentially as advanced electronic dictionaries with minimal AI integration. Meanwhile, current AI media players only send subtitle text to the model, stripping away the necessary visual and acoustic context.

---

## Core Design: Synchronized Audio, Subtitles, and Screenshots

To address these pain points, this project designs a multimodal, real-time diagnostic pipeline.

When a user encounters connected speech or a cultural reference they do not understand and presses the pause button, the system automatically packages the three-dimensional modal data from the preceding time interval and sends it to a native multimodal large language model:

1. **Acoustic Stream:** Automatically extracts a 10–15 second audio slice from the track leading up to the pause.
2. **Text Stream:** Automatically extracts the subtitle text aligned with that specific time interval.
3. **Visual Stream:** Automatically captures several keyframe screenshots (the current paused frame and environmental interaction frames from a few seconds prior).

By simultaneously analyzing the audio, text, micro-expressions, and physical environment, the model performs a more accurate cross-modal analysis.

---

## Architecture and Dual-Engine Workflow

The first phase of the system uses a local execution path to minimize engineering complexity. It retrieves the playback progress of a local VLC media player via HTTP requests. When a hotkey is pressed, it calls local FFmpeg scripts to handle the audio slicing and image capturing.

Depending on the user's specific query, the system routes the data to one of two independent linguistic diagnostic engines:

### Engine 1: Phonetic and Speech Phenomenon Audit (For listening difficulties)
* **Inputs:** Audio + Subtitles + Screenshots.
* **Outputs:** 
  * An analysis of the acoustic reduction and elision mechanisms in the dialogue (explaining which sounds are omitted or linked).
  * A structured shadowing template highlighting stress anchors and dropped sounds.

### Engine 2: Context, Subtext, and Cultural Meme Audit (For comprehension difficulties)
* **Inputs:** Subtitles + Two Screenshots (providing physical environment, body language, and micro-expressions).
* **Outputs:** 
  * An explanation of the sarcasm, metaphors, or sociocultural background behind the dialogue.
  * An analysis comparing the literal meaning of the words against the speaker's actual social intent (subtext), integrated with the visual feedback of the listener in the scene.

---

## Implementation

A first working version of the local execution path described above now lives in
this repository as a command line tool. Full instructions are in
[`docs/SETUP.md`](docs/SETUP.md).

### Quick start

```bash
pip install -e .

# Verify the whole pipeline offline: this builds a short clip with FFmpeg,
# slices it, routes it, and prints the bundle. No VLC and no API key needed.
film-copilot selftest

# Point VLC at the copilot, then pause a film and ask
vlc --extraintf http --http-host 127.0.0.1 --http-port 8080 --http-password mypassword
export FILM_COPILOT_VLC_PASSWORD=mypassword
film-copilot doctor

film-copilot ask "what did he actually say, I can't hear it"   # -> Engine 1
film-copilot ask "why is that funny? is he being sarcastic?"   # -> Engine 2
```

### What happens on each invocation

1. **Position.** `film_copilot/vlc_client.py` reads `requests/status.xml` and
   `requests/playlist.xml` from VLC's HTTP interface to get the pause point and
   the path of the file being played.
2. **Capture.** `film_copilot/capture.py` calls FFmpeg to cut a 12 s audio slice
   ending at the pause point, grab the paused frame plus two earlier frames, and
   align the subtitle cues covering that interval. Everything lands in one
   session directory next to a `capture.json` manifest.
3. **Routing.** `film_copilot/router.py` scores the learner's question for
   listening cues against comprehension cues and picks an engine. A mixed
   question runs both. `--engine` overrides it.
4. **Analysis.** The selected engine builds its prompt and ships the bundle to a
   multimodal backend. Reports are printed and saved as Markdown in the session
   directory.

### Commands

| Command | Purpose |
| --- | --- |
| `film-copilot doctor` | Check FFmpeg, VLC connectivity and credentials |
| `film-copilot status` | Show what VLC is currently playing |
| `film-copilot capture` | Slice audio/frames/subtitles without calling a model |
| `film-copilot ask [question]` | Capture and run a diagnostic engine |
| `film-copilot watch` | Run `ask` whenever a global hotkey is pressed |
| `film-copilot route <question>` | Show which engine a question would go to |
| `film-copilot selftest` | Exercise the full pipeline offline |

### Backends

`openai` (and any OpenAI-compatible server such as llama.cpp, vLLM or
LM Studio), `gemini`, and `mock`. The default is `mock`, which runs the entire
capture and routing path and reports the bundle it would have uploaded — useful
for checking subtitle alignment and capture quality before spending tokens.
Engine 1 needs an audio-capable model, for example `gpt-4o-audio-preview` or
Gemini; Engine 2 only needs vision.

API keys are read from the environment only. Config files deliberately cannot
carry them, and `.env` is gitignored.

### Design decisions where the spec left room

- **Engine 2 receives no audio.** The spec lists its inputs as subtitles plus two
  screenshots, so the acoustic stream is dropped for that engine. This keeps the
  request small and the model's attention on visual and textual evidence.
- **Routing is a local keyword scorer, not a model call.** It has to run before
  the expensive request, it must work offline, and a wrong guess costs nothing
  because `--engine` overrides it. English and Chinese cues are both recognised.
- **A CLI over VLC's HTTP interface, not a VLC plugin.** The HTTP interface is
  the documented, version-stable integration point, and it keeps the capture
  logic reusable if another player is added later.
- **12 s acoustic window and three frames** at `0 / -2.5 / -6` seconds, the
  midpoint of the 10-15 s the spec asks for. Both are configurable.
- **The media path comes from `playlist.xml`,** because `status.xml` reports only
  a display title. `--media` overrides it for network streams or when VLC and
  the copilot see different mount points.

---

## Project Status

The local VLC/FFmpeg execution path and both diagnostic engines are implemented
and covered by tests. Remaining ideas, and contributions that would help most:

- An overlay or GUI so results appear next to the player instead of a terminal.
- OCR for bitmap subtitle tracks (PGS/VobSub), which cannot be read as text.
- Forced alignment so the phonetic engine can point at exact word boundaries.
- Support for players other than VLC (mpv exposes a comparable IPC interface).

The author's primary effort remains research within their university's Haptic
Sensing Lab. At a fundamental level, the logic of this media plugin
(text + audio + vision = contextual grounding) shares the same core principles of
multimodal sensor fusion as embodied AI (commands + haptics + vision = physical
grounding).

Pull Requests and Issues discussing architectural details are welcome.

---

## License

GNU General Public License v3.0 (GPL v3) - This project is open-sourced under the GPL v3 license. Any project modified or derived based on this code must remain open source and cannot be commercialized as closed-source software.
