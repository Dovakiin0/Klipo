---
name: klipo
description: >-
  Use this skill when the user wants to turn a long video, stream VOD, podcast,
  vlog, or YouTube URL into vertical short-form clips (YouTube Shorts, Reels,
  TikTok) or a 16:9 compilation using local transcription, boundary snapping,
  face/webcam framing, and FFmpeg auto-editing with your existing AI agent.
---

# Klipo — Agent-Driven Local Video Clipping

Klipo splits video clipping cleanly so **local Python + FFmpeg + Whisper** handle all heavy media work while **your existing agent** performs all intelligence: reading transcripts, ranking moments, writing titles/descriptions/tags, and driving the render.

## Hard Rules

1. **NEVER load video files (`.mp4`, `.mkv`, `.webm`, `.mov`) into context.** Only pass file paths or URLs to the `klipo` CLI, then read the generated `bundle.json` and `chunks/chunk_XX.txt`.
2. **Respect the Evidence Rule** when writing titles/tags (see [references/seo-and-packaging.md](./references/seo-and-packaging.md)): never invent or guess a game, show, or person name unless supported by transcript speech, source listing metadata, or verified keyframes.
3. **Keep images lightweight:** Only run `klipo frames` when visual context is genuinely ambiguous (e.g., an untitled variety gaming VOD). If inspecting many clips, delegate image reads to a subagent that returns concise text-only notes.

---

## Step 1: Preflight (`doctor`)

Check that `klipo` and its media tools are available:

```bash
klipo doctor --json
```

If `klipo` is not on PATH yet, run it via `uvx` from the cloned repo (or ask the user to install it once with `uv tool install --python 3.13 <repo_or_path>`):

```bash
uvx --python 3.13 --from <path-or-git-url> klipo doctor --json
```

Verify `ok: true` (especially `ffmpeg.ok`, `ffprobe.ok`, `yunet.ok`). If `ffmpeg` or `ffprobe` is missing, stop and ask the user to install FFmpeg onto `PATH`.
If YouTube downloads fail with a bot-check gate, point the user to `klipo cookies set <path/to/cookies.txt>` or `klipo ui` -> Settings.

---

## Step 2: Prepare (`prepare`)

Run local download/load, `faster-whisper` transcription, audio loudness envelope analysis, and YouTube live-chat parsing:

```bash
klipo prepare "<video_path_or_youtube_url>" --out "<workdir>" --json
```

Useful flags:
- `--kind auto|stream|vlog|podcast|tutorial|sports|other`
- `--language en` (pin language when known to prevent Whisper language drift on game audio/music)
- `--model small|base|medium|large-v3` (`small` is the default and handles mixed game audio well)
- `--quality 720|1080|best` (for YouTube URLs)

Read `<workdir>/bundle.json` to inspect duration, media dimensions, `video_meta`, `signals_summary`, and the list of `chunks`.

---

## Step 3: Analyze Chunks & Write `plan.json`

Read every file listed in `bundle.json -> chunks[]` (`<workdir>/chunks/chunk_01.txt`, etc.).
- For long multi-chunk VODs, fan out across chunks in parallel (e.g., subagents) or read them sequentially and merge results.
- Each chunk already uses **absolute source seconds** (`[1234.5s] ...`) and includes `>>> AUDIO PEAK` and `>>> CHAT SPIKE` markers.
- Apply the ranking rules in [references/ranking-rubric.md](./references/ranking-rubric.md) and packaging rules in [references/seo-and-packaging.md](./references/seo-and-packaging.md).
- Write `<workdir>/plan.json` following the schema in [references/cli-and-schemas.md](./references/cli-and-schemas.md). Aim for ~2x the user's requested clip count before snapping/deduping so the strongest moments survive.

---

## Step 4: Snap Boundaries & Check Visual Opening (`snap`)

Run Klipo's deterministic boundary snapper, audio/chat rescorer, opening blackness/motion analyzer, and overlap deduper:

```bash
klipo snap "<workdir>/bundle.json" "<workdir>/plan.json" --in-place --json
```

Inspect the returned clips:
- Check `visual.opening_black` and `visual.opening_motion` — avoid clips that open on a black screen (`opening_black > 0.5`) or frozen menu unless you shift `start_time` forward.
- Check `scorecard` and `score` to pick the top `N` clips requested by the user.
- *(Optional)* If you are unsure what game/topic is on screen for a candidate clip, run:
  ```bash
  klipo frames "<workdir>/bundle.json" --plan "<workdir>/plan.json" --only 1,2 --count 3 --json
  ```
  and inspect only those small JPEGs to refine `seo.title` / `seo.hook_text` / `layout`.

---

## Step 5: Render Shorts (`render`) or 16:9 Compilation (`compile`)

### Vertical Shorts / Reels / TikTok

```bash
klipo render "<workdir>/bundle.json" --plan "<workdir>/plan.json" --out "<workdir>/shorts" --only 1-5 --json
```

Key flags:
- `--layout auto|stacked|face|center` (`auto` chooses `stacked` webcam-over-gameplay for `stream`, `facetrack` active-speaker crop for `podcast`/`vlog`/talking-head)
- `--aspect 9:16|1:1|4:5`
- `--captions bold|punch|clean|comic|off`
- `--hook-open` (adds a 2.5s cold-open replay when the loudest peak happens late in the clip)
- `--no-cuts`, `--no-punch-in`, `--no-emoji`, `--no-autoedit`

### 16:9 Landscape Compilation

Write `<workdir>/compile.json` with chronologically ordered `segments` and run:

```bash
klipo compile --plan "<workdir>/compile.json" --out "<workdir>/compilation.mp4" --json
```

---

## Step 6: Deliver Results (and Optional Review UI)

Verify rendered files exist using `<workdir>/shorts/manifest.json` (or `compile` JSON output), then present the user with:
- Exact output `.mp4` paths
- Each clip's final duration, score/reason, title, hook text, description, and tags/hashtags
- Offer to launch `klipo ui "<workdir>"` so they can preview the rendered clips in their browser and upload directly to YouTube.
