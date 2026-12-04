# Klipo CLI Reference & JSON Schemas

## CLI Subcommands

| Command | Purpose |
| :--- | :--- |
| `klipo doctor [--json]` | Verify `ffmpeg`, `ffprobe`, `yt-dlp`, `faster-whisper`, `cv2`, `YuNet`, GPU encoder, Whisper device |
| `klipo prepare <source> --out <dir> [--kind ...] [--language ...] [--model ...] [--json]` | Download/load video, transcribe with Whisper, analyze audio/chat, export `bundle.json` + `chunks/*.txt` |
| `klipo snap <bundle.json> <plan.json> [--in-place \| --out <file>] [--min-sec 15] [--max-sec 90] [--json]` | Snap clips to sentence boundaries, measure audio/visual/chat signals, rescore, dedupe, attach scorecards |
| `klipo frames <source_or_bundle> --plan <plan.json> [--only 1,2] [--count 4] [--size 768] [--json]` | Extract resized JPEG keyframes per clip for optional visual inspection |
| `klipo render <source_or_bundle> --plan <plan.json> [--out <dir>] [--layout auto\|stacked\|face\|center] [--aspect 9:16\|1:1\|4:5] [--captions bold\|punch\|clean\|comic\|off] [--hook-open] [--only 1-5] [--json]` | Render cropped, captioned, auto-edited vertical clips + `manifest.json` |
| `klipo compile --plan <compile.json> --out <out.mp4> [--quality best\|1080\|720] [--no-badges] [--logo <path>] [--json]` | Render uncropped 16:9 compilation with fade transitions, -14 LUFS loudness, and lower-third chapter badges |
| `klipo cookies [status\|set <file>\|clear\|mode <auto\|file\|browser\|off>] [--json]` | Store, validate, or clear `cookies.txt` for `yt-dlp` YouTube downloads |
| `klipo ui [dir] [--port 8765] [--no-browser]` | Open local Klipo Studio UI to watch/preview rendered clips, upload to YouTube via OAuth, and manage `cookies.txt` |

**Important:** Always pass `--json` when calling from an agent so progress logs go to `stderr` and `stdout` contains only clean JSON.

---

## `bundle.json` (Produced by `klipo prepare`)

```json
{
  "ok": true,
  "source_path": "/abs/path/to/video.mp4",
  "transcript_path": "/abs/path/to/klipo_work/transcript.json",
  "work_dir": "/abs/path/to/klipo_work",
  "kind": "auto",
  "duration": 3612.4,
  "media": { "width": 1920, "height": 1080, "duration": 3612.4, "fps": 60.0, "has_audio": true },
  "video_meta": { "title": "...", "description": "...", "tags": [], "uploader": "..." },
  "signals_summary": {
    "has_audio_envelope": true,
    "top_audio_peaks": [{ "timestamp": 412.5, "strength": 0.96 }],
    "has_chat": false,
    "top_chat_spikes": []
  },
  "chunks": [
    { "index": 1, "start": 0.0, "end": 1260.0, "segment_count": 312, "file": ".../chunks/chunk_01.txt" }
  ]
}
```

---

## `plan.json` (Written by Agent, Refined by `klipo snap`, Consumed by `klipo render`)

```json
{
  "kind": "stream",
  "layout": "auto",
  "aspect_ratio": "9:16",
  "captions": "bold",
  "clips": [
    {
      "start_time": 408.2,
      "end_time": 442.8,
      "title": "Why you never trust a quiet hallway in Firewatch",
      "viral_score": 88,
      "hook_score": 84,
      "first_line": "Wait, why is the lookout tower door already open?",
      "virality_reason": "Cold-open question followed by immediate audio/reaction payoff.",
      "on_screen": "Streamer walking up to open tower door with webcam reaction.",
      "seo": {
        "title": "The Lookout Tower Was Already Open in Firewatch",
        "hook_text": "Wait... who opened the tower door?",
        "description": "Exploring the Firewatch lookout tower when something is clearly wrong. Would you go inside or turn back? #firewatch #gaming #shorts",
        "tags": ["firewatch", "firewatch scary moment", "gaming clips"],
        "hashtags": ["#firewatch", "#gaming", "#shorts"]
      }
    }
  ]
}
```

Notes:
- `start` / `end` are also accepted as aliases for `start_time` / `end_time`.
- Optional per-clip overrides supported by `klipo render`: `layout` (`stacked` | `facetrack` | `center`), `hook_open` (`true` | `false`), `captions` (`bold` | `punch` | `clean` | `comic` | `off`), `title_on_screen` (`true` | `false`).

---

## `compile.json` (Consumed by `klipo compile`)

```json
{
  "source_path": "/abs/path/to/video.mp4",
  "segments": [
    { "start_time": 408.2, "end_time": 442.8, "title": "The Open Lookout Tower" },
    { "start_time": 1210.0, "end_time": 1265.5, "title": "Radio Call Twist" }
  ]
}
```

Note: Individual segments can also specify their own `source_path` to compile clips across multiple source videos.
