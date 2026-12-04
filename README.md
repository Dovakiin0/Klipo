# Klipo

**Local-first video clipping CLI + cross-agent `SKILL.md` — no LLM API keys required.**

Klipo extracts the deterministic media, transcription, computer-vision framing, and FFmpeg editing engine from ClipMint into a clean CLI designed to be driven by your own AI coding agent (**Antigravity**, **Claude Code**, **OpenAI Codex**, or any `SKILL.md`-compatible harness).

- **Local media & ML:** `yt-dlp`, `faster-whisper` (CTranslate2 CPU/CUDA), OpenCV + YuNet face/webcam/active-speaker tracking, audio loudness envelope & YouTube live-chat spike analysis, sentence-boundary snapping, burned-in word-level ASS captions, pause jump-cuts, zoom punch-ins, reaction emoji overlays, cold-open hook replays, and 16:9 compilations.
- **Zero API keys / zero external LLM calls:** Your agent reads only timestamped transcript chunks + signal summaries (never raw `.mp4` files), ranks clips, writes SEO metadata, and calls `klipo snap` / `klipo render` / `klipo compile`.

---

## Prerequisites

1. **`uv`** (manages Python 3.13 and isolated tools automatically)
2. **`ffmpeg` and `ffprobe`** installed and on `PATH`
3. *(Optional)* NVIDIA GPU + `klipo[nvidia]` extra for CUDA-accelerated Whisper transcription

---

## Installation

### Option A: Install `klipo` globally with `uv` (recommended)

```bash
# CPU / macOS / standard install:
uv tool install --python 3.13 "git+https://github.com/Dovakiin0/Klipo.git"

# Windows / Linux with NVIDIA GPU (adds CUDA libraries for ~5x faster Whisper):
uv tool install --python 3.13 "klipo[nvidia] @ git+https://github.com/Dovakiin0/Klipo.git"
```

Verify everything is ready:

```bash
klipo doctor
```

---

## Installing the Skill / Plugin in Your Agent

### Drop-in Skill (works across Antigravity, Codex, Claude Code, and `.agents/` agents)

Clone Klipo and copy (or symlink) `skills/klipo` into your workspace or global skills folder:

- **Workspace (Antigravity / Codex / cross-agent):** `.agents/skills/klipo/`
- **Antigravity global:** `~/.gemini/config/skills/klipo/`
- **Claude Code:** `.claude/skills/klipo/` (or `~/.claude/skills/klipo/`)

### Plugin Manifests

This repo includes native manifests for all three ecosystems with zero JavaScript required:
- **Antigravity:** `plugin.json` (`agy plugin install /path/to/Klipo`)
- **Claude Code:** `.claude-plugin/plugin.json`
- **OpenAI Codex:** `.codex-plugin/plugin.json`

Once installed, just ask your agent:
> *"Use klipo to make 5 vertical shorts from `F:\videos\stream.mp4` with bold captions."*

---

## Manual CLI Workflow

```bash
# 1. Prepare transcript chunks + audio/chat signal bundle
klipo prepare "F:\videos\stream.mp4" --out klipo_work --json

# 2. (Agent writes klipo_work/plan.json from chunks/chunk_*.txt)

# 3. Snap timestamps to sentence boundaries, check visual openings, score & dedupe
klipo snap klipo_work/bundle.json klipo_work/plan.json --in-place --json

# 4. Optional: extract small JPEG keyframes if visual context is ambiguous
klipo frames klipo_work/bundle.json --plan klipo_work/plan.json --only 1,2 --json

# 5. Render edited 9:16 shorts
klipo render klipo_work/bundle.json --plan klipo_work/plan.json --out klipo_work/shorts --only 1-5 --json

# Or render a 16:9 compilation
klipo compile --plan klipo_work/compile.json --out klipo_work/compilation.mp4 --json

# 6. Open the lightweight Studio UI to preview clips & upload to YouTube
klipo ui klipo_work
```

---

## Clip Review UI, YouTube Upload & `cookies.txt`

Klipo includes a focused local web UI (`klipo ui`) whose only job is:
- **Live clip preview** (auto-watches your working directory for rendered shorts & 16:9 compilations)
- **Direct YouTube upload** (resumable Data API v3 upload using your Google Desktop App OAuth client JSON)
- **`yt-dlp` `cookies.txt` management** (drag-and-drop `cookies.txt` in Settings, or run `klipo cookies set path/to/cookies.txt`)
