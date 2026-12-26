# ClipForge

[![CI](https://github.com/divshettyy/clipforge/actions/workflows/ci.yml/badge.svg)](https://github.com/divshettyy/clipforge/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](requirements.txt)

**YouTube URL in, viral vertical clips out.** A local, self-hosted pipeline
that downloads a YouTube video, transcribes it, picks the best moments, and
renders burned-caption 9:16 clips — then lets you refine each one with plain
English, export it, or upload it straight to YouTube. No paid editor needed:
the ffmpeg render is the final product, not a draft for another tool.

> Built as a local alternative to opus.pro / submagic / klap.app style tools —
> same core loop (download → transcribe → auto-clip → caption → export), but
> running on your own machine against your own Claude subscription.



## Try the offline render

To inspect a finished render, open a recent successful [CI run on main](https://github.com/divshettyy/clipforge/actions/workflows/ci.yml?query=branch%3Amain), then download `clipforge-demo` under **Artifacts** while signed in to GitHub. The archive contains the synthetic vertical MP4 and the FFprobe output used to check its dimensions, audio stream and duration.

To reproduce it with the project dependencies and FFmpeg installed, run `python -m pipeline.offline_demo clipforge-demo.mp4` from the repository root. It generates one second of test video and audio, runs the production renderer and saves a vertical MP4 to the new filename. It needs no downloaded footage or model account.

## What it does

Point it at a YouTube URL and it runs one pipeline per job:

**download → extract audio → transcribe → pick highlights → render clips**

all driven from a single-page web UI with live status polling. Each rendered
clip can then be edited with a natural-language instruction ("make the hook
shorter", "switch to the Hormozi caption style"), re-rendered, exported, or
uploaded to YouTube — without leaving the UI.

## Features

- **Framing** — blur-pad, centre-crop, and active-speaker **face-track
  reframe** (ONNX, Ultraface RFB-320) that follows whoever is talking.
- **Virality ranking** — the highlight picker scores every candidate clip
  0–100 with a hook / payoff / retention-risk breakdown, best first.
- **Captions** — 4 burned styles (word-pop, karaoke sweep, Hormozi box,
  big-word), power-word emphasis, auto-emoji, and translation to any language.
- **Silence jump-cuts** — dead-air removal with caption and reframe timing
  remapped to match.
- **Hook punch-in** zoom, hook title cards, B-roll cutaways, ducked music bed,
  audio enhance.
- **Multi-aspect export** — 9:16 / 4:5 / 1:1 / 16:9 in one batch.
- **Colour grading** — a built-in LUT pack (`assets/luts/`) plus any `.cube`
  you drop in.
- **Natural-language clip editing** — re-spec a rendered clip in plain
  English via the shared Claude backend.
- **One-click "Make viral"** autopilot presets (viral / Hormozi / clean).
- **SEO metadata generator** — YouTube Shorts title/description/tags tuned to
  a goal (funnel / growth / monetisation).
- **Optional legacy Resolve push** — off the main flow and not required;
  if you already use DaVinci Resolve, clips can be sent to its timeline via
  a token-authenticated local bridge (`resolve/README.md`). Free-editor
  export (Kdenlive/Shotcut MLT, EDL/FCPXML) is available; CapCut draft
  export is an experimental, disabled guard only (no writer) — see
  `docs/trim-verifier-capcut.md`.
- **Boundary verifier + trim/nudge** — opt-in verifier demotes clips that
  start/end abruptly; nudge cuts by 0.1s or extend to the sentence end
  (`docs/trim-verifier-capcut.md`).
- **YouTube upload** — resumable upload via the YouTube Data API v3.
- Parallel rendering with live progress, SRT/ASS caption export, thumbnail
  generator and per-job clip editing.

## Check caption readability

Open a clip, expand Studio and choose **Check SRT readability** under
Export extras. The preview lists cue numbers and times relative to the
start of the exported subtitle file. The editor can then check the same
cue in the SRT download.

The default review flags cues below 700 milliseconds, above 20 characters
per second or longer than 42 characters. These are editing heuristics.
Language, screen size and context affect readability. The review uses the
same grouping and millisecond rounding as SRT export, leaves the transcript
and exported files alone and does not assess styled ASS captions.

## Tech stack

| Layer | Tech |
|---|---|
| Backend | Python, FastAPI, Uvicorn |
| Video/audio | ffmpeg, yt-dlp |
| Transcription | faster-whisper |
| Face tracking | ONNX Runtime (Ultraface RFB-320) |
| LLM (highlights, NL edit, SEO, assists) | Claude (via Claude Code CLI subscription, or the `anthropic` SDK) |
| Frontend | Single-file vanilla JS/HTML/CSS (`static/index.html`) |
| Integrations | YouTube Data API v3; optional legacy DaVinci Resolve bridge |

## Prerequisites

- Python 3.10+
- `ffmpeg` / `ffprobe` on `PATH`
- Either:
  - the `claude` CLI on `PATH` and an active Claude subscription (default,
    no API key needed), **or**
  - an Anthropic API key, if you set `CLIPFORGE_LLM=api`
- Optional: a Google Cloud OAuth client for YouTube upload (see
  `youtube/SETUP.md`). DaVinci Resolve is **not** required.

## Install

```bash
git clone https://github.com/divshettyy/clipforge.git
cd clipforge
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
```

(If you already have a pre-built virtualenv elsewhere, just point the run
command below at its `python` instead.)

## Configure

Copy the example env file and fill in what you need — most people only need
to decide the LLM backend:

```bash
cp .env.example .env
```

| Variable | Purpose | Default |
|---|---|---|
| `CLIPFORGE_LLM` | LLM backend: `cli` (local Claude Code CLI, no API key) or `api` (Anthropic SDK, pay-per-token) | `cli` |
| `ANTHROPIC_API_KEY` | Anthropic API key — only read when `CLIPFORGE_LLM=api` | *(empty)* |
| `CLIPFORGE_MODEL` | Claude model id used by both backends | `claude-opus-4-8` |
| `CLIPFORGE_WIN_HOST` | Windows host IP for the optional legacy Resolve bridge; blank = auto-detect (WSL2 gateway, else loopback) | *(auto)* |
| `CLIPFORGE_RESOLVE_PORT` | Port the Resolve bridge listens on (Windows side) | `8765` |
| `CLIPFORGE_WIN_SHARE` | WSL path to the Windows-visible drop folder for the legacy Resolve push | `/mnt/c/Users/Public/ClipForge` |
| `CLIPFORGE_BRIDGE_TOKEN` | Shared secret the legacy Resolve bridge requires on every request (same value both sides) | *(required for bridge)* |

`config.py` auto-loads `.env` from the project root on import. Values already
set in your shell environment take precedence over the file. **Never commit
`.env`** — it's git-ignored, along with `youtube/client_secret*.json` and any
`*token*.json`.

## Run

```bash
cd clipforge
venv/bin/python -m uvicorn server:app --host 127.0.0.1 --port 8800
```

Open **http://127.0.0.1:8800/**. A fresh checkout starts without media jobs. Create a job using a video you have permission to process.

## Usage walkthrough

1. Paste a YouTube URL into the UI and submit — a job is created and the
   pipeline runs in the background (`queued → downloading → transcribing →
   picking → rendering → ready`).
2. Watch clip candidates appear as they render, each with a virality score
   and hook/payoff/retention read-out.
3. Pick a clip and either:
   - type a natural-language edit ("trim the first 2 seconds", "bigger
     captions") and re-render, or
   - run a one-click autopilot preset, or
   - export it to another aspect ratio, grab SRT/ASS captions, or generate a
     thumbnail.
4. Generate SEO metadata for the clip, then export it or upload it directly
   to YouTube from the same card.

### HTTP API

- `POST /api/jobs` `{"url","n"?,"guidance"?}` → `{"job_id"}`
- `GET /api/jobs` → `[{id,title,status}]`
- `GET /api/jobs/{id}` → job fields + clips
- `DELETE /api/jobs/{id}` → delete the job dir (409 while mid-run)
- `POST /api/jobs/{id}/reclip` `{"prompt"?,"n"?}` — re-pick + re-render from the existing transcript
- `GET /api/jobs/{id}/media/{path}` — serves files under the job dir
- `POST /api/jobs/{id}/clips/{slug}/edit` `{"instruction"}`
- `POST /api/jobs/{id}/clips/{slug}/render`
- `POST /api/jobs/{id}/clips/{slug}/variants` `{"aspects"?}`
- `POST /api/jobs/{id}/clips/{slug}/metadata` `{"goal"?}`
- `GET /api/jobs/{id}/clips/{slug}/srt?fmt=srt|ass`
- `POST /api/jobs/{id}/clips/{slug}/thumbnail` `{"text"?}`
- `POST /api/jobs/{id}/clips/{slug}/assist` `{"kind"}` — broll | music | thumbtext | improve
- `GET /api/autopilot` → preset list (viral | hormozi | clean)
- `POST /api/jobs/{id}/clips/{slug}/autopilot` `{"preset"?}`
- `GET /api/assets` → available LUTs, music, b-roll, caption styles, aspects
- `POST /api/jobs/{id}/resolve` `{"slugs"?}` — optional legacy push to DaVinci Resolve
- `POST /api/jobs/{id}/clips/{slug}/youtube` `{"title"?,"description"?,"tags"?,"privacy"?}`

The server imports the pipeline/editor/youtube/resolve modules lazily — if one
is missing or broken, the server still starts and serves existing jobs, and
only the affected endpoint returns `503`.

## Layout

- `server.py` — FastAPI app, HTTP API, and static site host.
- `pipeline/` — `download.py`, `transcribe.py`, `highlight.py`, `render.py`,
  `reframe.py` (face-track), `silence.py` (jump-cuts), `lutgen.py` (LUT pack),
  `subtitles.py` (SRT/ASS), `metadata.py` (SEO), `assist.py` (creative copilot).
- `editor/nl_edit.py` — natural-language clip editing via the shared LLM backend.
- `llm.py` — shared Claude backend (CLI subscription or API SDK).
- `youtube/upload.py` — YouTube Data API v3 resumable upload (`youtube/SETUP.md`).
- `resolve/` — optional legacy DaVinci Resolve bridge + push client (`resolve/README.md`).
- `config.py` — shared constants and paths; import from here, don't hardcode.
- `data/jobs/<job_id>/` — per-job working dir (gitignored).
- `static/index.html` — single-file vanilla-JS UI.
- `CONTRACT.md` — ground-truth module/schema contract for anyone extending the pipeline.

## Roadmap

- [x] Automated unit tests (`tests/`, run in CI) plus an offline demo render
- [x] CI pipeline (unit tests + offline render artifact on push)
- [x] Free-editor export (Kdenlive/Shotcut MLT, EDL/FCPXML)
- [x] Boundary verifier + trim/nudge UI/API
- [ ] CapCut draft export (experimental guard only, disabled; blocked on
  pinned version + sanitised fixture + Windows open-test)
- [ ] Sentence-aware clip boundaries from word timestamps (never mid-sentence)
- [ ] Dockerfile / one-command setup (currently assumes a local Python + ffmpeg env)
- [ ] Batch job queue / multi-video playlists
- [ ] Pluggable transcription/LLM backends beyond Whisper + Claude

## Known limitations

- Single-machine, single-user design — no auth, no multi-tenant job isolation.
- The optional legacy DaVinci Resolve push assumes a WSL2 → Windows host
  setup; the bridge binds loopback and requires a token by default, and
  WSL2 NAT needs an explicit wider bind — see `resolve/README.md`.
- `run_smoke.py` is an informal end-to-end smoke test (downloads a real
  video); the hermetic unit tests live in `tests/`.

## License

MIT — see [LICENSE](LICENSE).
