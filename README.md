<p align="center">
  <img src="./src/klipo/assets/klipo.png" alt="Klipo" width="160" />
</p>

<h1 align="center">Klipo</h1>

<p align="center">
  <strong>Turn your existing AI coding agent into a local video clipping studio.</strong><br/>
  Built for Antigravity, Claude Code, OpenAI Codex, and any <code>SKILL.md</code>-compatible agent.
</p>

---

Klipo pairs your existing coding agent with a fast local Python + FFmpeg + Whisper media engine so you can go from raw VODs or YouTube links to edited vertical shorts, 16:9 compilations, and direct YouTube uploads right from your terminal.

- **Your agent handles the editorial judgment:** It reads timestamped transcript chunks enriched with audio loudness peaks and YouTube live-chat reaction spikes (never raw video files), picks the strongest hooks, applies viral ranking rubrics, and crafts titles, descriptions, and tags.
- **Klipo handles all local media & ML:**
  - `yt-dlp` video + live-chat replay download (with persistent `cookies.txt` support)
  - `faster-whisper` transcription (CPU or NVIDIA CUDA) with `.srt` caching
  - Sentence-boundary snapping, audio/chat signal rescoring, and overlap deduplication
  - OpenCV + YuNet face detection, webcam-over-gameplay stacking, and two-speaker mouth tracking
  - Word-level burned-in ASS captions (11 bundled fonts, 4 presets), pause jump-cuts, emphasis punch-ins, reaction emoji overlays, cold-open hook replays, and 16:9 compilations
  - Lightweight Studio UI (`klipo ui`) to preview finished clips and upload directly to YouTube

---

## How the Agent Workflow Works

1. **You ask your agent:** _"Use klipo to make 5 vertical shorts from `F:\videos\stream.mp4`"_ (or paste a YouTube URL).
2. **`klipo prepare`** downloads/loads the video, transcribes locally with Whisper, extracts audio & chat spikes, and writes `bundle.json` + chunked `.txt` transcripts.
3. **Your agent analyzes & ranks** the chunks using `skills/klipo/references/ranking-rubric.md` and writes `plan.json`.
4. **`klipo snap`** locks timestamps onto clean sentence boundaries, checks opening brightness/motion, and scores each candidate.
5. **`klipo render` / `klipo compile`** cuts, reframes, captions, and edits the final `.mp4` files.
6. **`klipo ui`** opens the local Screening Studio so you can watch every clip inline and publish to YouTube.

---

## Prerequisites

1. **`uv`** (manages Python 3.13 and isolated CLI environments automatically)
2. **`ffmpeg` and `ffprobe`** installed and available on `PATH`
3. _(Optional)_ An NVIDIA GPU with `klipo[nvidia]` for CUDA-accelerated Whisper transcription (NVENC video encoding works automatically via your NVIDIA driver)

---

## Installation

Install `klipo` globally from GitHub with `uv`:

```bash
# Windows / Linux with NVIDIA GPU (recommended if you have CUDA):
uv tool install --python 3.13 "klipo[nvidia] @ git+https://github.com/Dovakiin0/Klipo.git"

# Standard CPU / macOS install:
uv tool install --python 3.13 "git+https://github.com/Dovakiin0/Klipo.git"
```

Verify your tools, bundled models, and GPU acceleration:

```bash
klipo doctor
```

---

## Add Klipo to Your Existing Agent

### Antigravity

Install directly as a plugin:

```bash
agy plugin install https://github.com/Dovakiin0/Klipo
```

_(Or from a local clone: `agy plugin install /path/to/Klipo`.)_

### Drop-in Skill (Antigravity, Codex, Claude Code, `.agents/skills`)

Clone this repository and copy or symlink `skills/klipo` into your agent's skills directory:

- **Workspace (cross-agent):** `.agents/skills/klipo/`
- **Antigravity global:** `~/.gemini/config/skills/klipo/`
- **Claude Code:** `.claude/skills/klipo/` (or `~/.claude/skills/klipo/`)

Native plugin manifests are included at the repo root (`plugin.json`, `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`).

---

## Preview Clips, Upload to YouTube & Manage `cookies.txt`

Launch the local Studio UI pointed at your workspace or output folder:

```bash
klipo ui klipo_work
```

Inside **Klipo Studio**:

- **Watch rendered clips & 16:9 compilations** inline as your agent finishes them (auto-refreshes watched folders, with **Reveal in Folder**).
- **Upload directly to YouTube** with title/description/tag counters, category, visibility (`Public` / `Unlisted` / `Private`), optional scheduling, and resumable chunked uploads.
- **Settings drawer:**
  - **YouTube OAuth:** Paste or drop your Google Cloud _Desktop app_ OAuth client JSON and click **Connect YouTube**.
  - **`yt-dlp` Cookies (`cookies.txt`):** Drag-and-drop your `cookies.txt` file (or configure via CLI).

Credentials and cookies are stored globally per user (`%APPDATA%\klipo\` on Windows, `~/.config/klipo/` on macOS/Linux). Set `KLIPO_CONFIG_DIR` if you want separate profiles.

```bash
# Manage cookies from the terminal as well:
klipo cookies set path/to/cookies.txt
klipo cookies status
klipo cookies clear
```

---

## CLI Reference

| Command                                                        | Description                                                                                          |
| :------------------------------------------------------------- | :--------------------------------------------------------------------------------------------------- |
| `klipo doctor [--json]`                                        | Check `ffmpeg`, `ffprobe`, `yt-dlp`, Whisper, OpenCV, YuNet, GPU encoder, cookies, and YouTube OAuth |
| `klipo prepare <source> --out <dir> [--json]`                  | Download/load video, transcribe locally, analyze audio/chat spikes, export `bundle.json` + chunks    |
| `klipo snap <bundle.json> <plan.json> [--in-place] [--json]`   | Snap clip spans to sentence boundaries, measure audio/visual signals, score & dedupe                 |
| `klipo frames <source_or_bundle> --plan <plan.json> [--json]`  | Extract resized JPEG keyframes for optional visual verification                                      |
| `klipo render <source_or_bundle> --plan <plan.json> [--json]`  | Cut, reframe (`9:16` / `1:1` / `4:5`), caption, and auto-edit clips + write `manifest.json`          |
| `klipo compile --plan <compile.json> --out <out.mp4> [--json]` | Render an uncropped 16:9 compilation with fades, `-14 LUFS` loudness, and chapter badges             |
| `klipo ui [dir] [--port 8765]`                                 | Launch the local Studio UI for clip review, YouTube upload, and `cookies.txt` settings               |
| `klipo cookies [status\|set <file>\|clear\|mode <...>]`        | Configure and validate `yt-dlp` cookies                                                              |
