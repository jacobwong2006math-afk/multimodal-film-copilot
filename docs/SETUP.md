# Setup and usage

The copilot is a command line tool. It reads the playback position from a
local VLC, slices the surrounding audio/frames/subtitles with FFmpeg, and sends
the bundle to a multimodal model.

The core has **no Python dependencies** — only the standard library, FFmpeg and
VLC.

---

## 1. Requirements

| Component | Why | Check |
| --- | --- | --- |
| Python 3.11+ | `tomllib` and modern typing | `python3 --version` |
| FFmpeg + FFprobe | audio slicing, frame grabbing, subtitle demux | `ffmpeg -version` |
| VLC 3.x | reports the pause point over HTTP | `vlc --version` |
| A multimodal model | the analysis itself | optional, see step 4 |

Install FFmpeg and VLC:

```bash
# Debian / Ubuntu
sudo apt install ffmpeg vlc

# macOS
brew install ffmpeg
brew install --cask vlc

# Windows (winget)
winget install Gyan.FFmpeg VideoLAN.VLC
```

## 2. Install the copilot

```bash
git clone https://github.com/jacobwong2006math-afk/multimodal-film-copilot.git
cd multimodal-film-copilot

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -e .                 # add [hotkey] for global hotkey support
```

Verify without touching VLC or the network — this builds a small clip with
FFmpeg and runs the entire pipeline offline:

```bash
film-copilot selftest
```

## 3. Enable VLC's HTTP interface

The copilot never controls VLC's internals; it just asks it "where are you?"
over HTTP.

**Quick way** — start VLC from a terminal with the interface enabled:

```bash
vlc --extraintf http --http-host 127.0.0.1 --http-port 8080 --http-password mypassword
```

**Permanent way** — in VLC:

1. `Tools -> Preferences`, set *Show settings* to **All** (bottom left).
2. `Interface -> Main interfaces`: tick **Web**.
3. `Interface -> Main interfaces -> Lua`: set a **Lua HTTP password**.
4. Restart VLC.

The password is required; VLC 3 refuses connections without one. Keep
`--http-host` at `127.0.0.1` so the interface is not exposed to your network.

Then check the connection:

```bash
export FILM_COPILOT_VLC_PASSWORD=mypassword
film-copilot doctor
film-copilot status
```

`status` should print the current position and the file being played.

## 4. Point it at a model

Copy `.env.example` to `.env`, fill it in, and load it. `.env` is gitignored,
and API keys are only ever read from the environment — a config file cannot
hold one.

```bash
cp .env.example .env
$EDITOR .env
set -a && source .env && set +a
```

| Provider | Set | Notes |
| --- | --- | --- |
| `mock` | nothing | Default. Prints the bundle instead of analysing it. |
| `openai` | `FILM_COPILOT_MODEL=gpt-4o-audio-preview` | Engine 1 needs an **audio-capable** model. |
| `gemini` | `FILM_COPILOT_MODEL=gemini-2.0-flash` | Takes audio and images inline. |
| `openai-compatible` | `FILM_COPILOT_BASE_URL=http://127.0.0.1:8000/v1` | Any local llama.cpp / vLLM / LM Studio server. |

Engine 2 only needs vision, so a vision-only model such as `gpt-4o` works for
`--engine culture` even if it cannot hear audio.

## 5. Use it

Pause the film in VLC, then in a terminal:

```bash
# Let the router pick the engine from your question
film-copilot ask "what did he actually say there, I can't hear it"
film-copilot ask "why is that funny? is he being sarcastic?"

# Force an engine
film-copilot ask --engine phonetic
film-copilot ask --engine culture "what's the reference"
film-copilot ask --engine both "what did he say and why is it funny"

# Analyse a specific moment without VLC at all
film-copilot ask --media ~/films/scene.mkv --at 1:12:33 "explain the slang"

# Pause VLC as part of the capture
film-copilot ask --pause-vlc "say that again slowly"

# Just slice, don't call a model
film-copilot capture

# Hotkey loop: analyse whenever you press ctrl+alt+a
film-copilot watch --pause-vlc
```

Each run writes a session directory (default
`~/.cache/film-copilot/sessions/<timestamp>_<title>_<position>/`) containing:

```
audio.wav        the acoustic slice ending at the pause point
frame00.jpg      oldest context frame
frame01.jpg      ...
frame02.jpg      the paused frame
capture.json     manifest: timings, subtitle cues, paths
phonetic.md      Engine 1 report
culture.md       Engine 2 report
```

## 6. Tuning

```bash
film-copilot ask --audio-seconds 15                # longer acoustic window
film-copilot ask --frame-offsets "0,-1.5,-4,-8"    # more visual context
film-copilot ask --subtitle-offset 2.5             # subs run 2.5 s ahead
film-copilot ask --subtitles ~/films/scene.en.srt  # explicit subtitle file
film-copilot ask --language "Simplified Chinese"   # answer language
film-copilot ask --audio-format mp3                # smaller upload
```

Audio is uploaded inline as base64, so a 12 s WAV slice costs roughly 500 KB on
the wire. `--audio-format mp3` brings that down to about 190 KB with no
meaningful loss for phonetic analysis; keep WAV only if your backend rejects
MP3.

Persist any of these in `film-copilot.toml` (see
`film-copilot.example.toml`) or in `~/.config/film-copilot/config.toml`.
Precedence is: defaults < config file < environment < CLI flags.

## Troubleshooting

**`Cannot reach VLC at http://127.0.0.1:8080`**
The web interface is off, or on another port. Re-check step 3 and confirm with
`curl -u :mypassword http://127.0.0.1:8080/requests/status.xml`.

**`VLC rejected the password`**
`FILM_COPILOT_VLC_PASSWORD` does not match VLC's `--http-password`. VLC's HTTP
auth uses an *empty* username, which is why the `curl` command above starts
with `-u :`.

**`VLC is running but did not report a local file path`**
You are playing a network stream, or VLC and the copilot see different mount
points. Pass `--media /local/path/to/file.mkv`.

**`No subtitle track was found`**
Put an `.srt`/`.vtt`/`.ass` next to the video with a matching name
(`Movie.mkv` + `Movie.srt` or `Movie.en.srt`), or pass `--subtitles`. Embedded
text tracks are demuxed automatically; bitmap subtitles (PGS/VobSub) cannot be
read without OCR.

**Subtitles do not match what is said**
The track is out of sync. Measure the drift and pass `--subtitle-offset`
(positive when the subtitles run ahead of the audio).

**Global hotkeys do nothing**
`pip install 'film-copilot[hotkey]'`. On macOS grant your terminal
Accessibility permission; on Wayland, global grabs are often blocked, in which
case `watch` falls back to "press Enter".

**The model says it cannot hear the audio**
Engine 1 needs an audio-capable model. `gpt-4o` cannot accept
`input_audio`; `gpt-4o-audio-preview` and Gemini can.

## Running the tests

```bash
pip install -e ".[dev]"
pytest          # capture tests are skipped if FFmpeg is missing
ruff check .
```

The suite covers subtitle parsing, VLC XML parsing, engine routing, provider
payload shapes, and two integration paths: real FFmpeg captures, and the VLC
client against a local HTTP server that imitates VLC's web interface.
