# Klipo SEO, Packaging & Evidence Rules

Follow these packaging rules (distilled from `src/klipo/assets/playbook/short-form-algorithms.md`) when writing the `seo` object for each clip in `plan.json`.

---

## 1. The Evidence Rule (Critical — Never Guess Names)

Never write a game, show, product, or person's name into `title`, `description`, `hook_text`, or `tags` unless you have **direct evidence** from:
1. **Transcript speech** inside or clearly referencing the clip, OR
2. **`bundle.json -> video_meta`** (when the video is clearly about that single subject and nothing contradicts it), OR
3. **Keyframes** inspected via `klipo frames` (e.g., readable HUD/title/watermark on screen).

On variety streams or untitled footage where you are unsure, use honest plain categories (`"this horror game"`, `"this boss fight"`, `"this glitch"`) instead of guessing a wrong title.

---

## 2. Fields to Write in `seo`

```json
"seo": {
  "title": "35-70 chars, payoff first, no hashtags, no ALL CAPS",
  "hook_text": "Short on-screen opening line (<= 60 chars) shown for first 2.6s",
  "description": "Line 1: searchable full sentence. Lines 2-3: plain what happens. End with specific question + 3-5 hashtags.",
  "tags": ["exact subject", "search phrase", "genre", "moment type"],
  "hashtags": ["#specific", "#topic", "#shorts"]
}
```

### Platform-Tuned Guidelines
- **`title` (35–70 chars):** Put the payoff or curiosity hook in the **first 40 characters**. Name the confirmed subject. **No hashtags in title**, **no ALL CAPS**, no filler like `"wait for it"` or `"you won't believe"`.
- **`hook_text` (<= 60 chars):** Shown burned into the top of the video for the first ~2.6 seconds when captions are enabled. Must raise a question or frame the stakes **without repeating `title` word-for-word**.
- **`description`:**
  - First line: main search phrase as a natural, readable sentence (YouTube/Instagram/TikTok index this).
  - Middle: 1–2 plain sentences describing what actually happens with real nouns.
  - Ending: a specific question about the clip (avoid generic `"comment below"`) + 3–5 specific hashtags.
- **`tags` (5–10 items):** Order from most specific to broader: exact confirmed subject, real search phrases, alternate spellings, genre, moment type.
- **`hashtags` (3–5 items):** Specific niche/subject tags first. Avoid spam blocks.
