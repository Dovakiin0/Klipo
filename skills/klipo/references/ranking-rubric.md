# Klipo Highlight Ranking Rubric

When reading `chunks/chunk_XX.txt` from `klipo prepare`, use these rules to pick and score clips.

---

## 1. Universal Rules (Every Video Kind)

### Cold Open Rules (First Second Decides Distribution)
- **Start on the hook, not the run-up.** Place `start_time` on the first word of the most arresting line or ~1s before an explosive reaction. Cut "so basically...", greetings, menus, walking, and dead air.
- **No 8-second setup.** If the interesting moment lands at second 8, start at second 8 (or use `--hook-open` on render only when the payoff genuinely requires brief build-up).
- **The first line must work alone** for a stranger who has never seen this channel.
- **End on the punchline/payoff**, never trailing into dead air, topic changes, or "anyway...".

### The Stranger Test
Before including a clip, verify:
1. Can a total stranger understand what is happening in the first 3 seconds?
2. Is there a clear emotional/visual/informational payoff?
3. Would someone finish it, replay it, or send it to a friend?

### Reading Signal Markers in Chunks
Chunks include automatic markers:
- `>>> AUDIO PEAK: loudness=0.92 <<<` — loudness jump (scream, laugh, explosion, crowd roar).
- `>>> CHAT SPIKE: 5.4x its usual pace <<<` — live audience reaction burst.
Use markers to spot hidden highlights, then place `start_time` on the **spoken hook or brief build-up before the marker** and `end_time` **after the reaction lands** — never start or end directly on the marker timestamp itself.

---

## 2. Scoring Scale (0–100)

Provide both `viral_score` (overall clip strength) and `hook_score` (first 2 seconds strength). `klipo snap` blends them (`0.4 * hook_score + 0.6 * viral_score`) with measured audio/visual/chat signals.
- **85–100:** Immediate cold-open hook + standalone payoff + strong reaction/insight.
- **70–84:** Strong moment with clear opening and clean ending.
- **50–69:** Good secondary clip or niche moment.
- **<50:** Reaction without visible/spoken context, setup-heavy, or inside jokes. Skip unless needed to fill count.

---

## 3. Kind-Specific Criteria

### `stream` (Gaming Live Stream / VOD)
**Important:** Transcripts mix game narration/dialogue with the streamer's microphone.
- **Hard requirement:** Every clip MUST contain the streamer's own speech/reaction (pure game cutscene/narration = worthless).
- **Prioritize:**
  1. Visible payoff + streamer reaction (clutch, multi-kill, physics chaos, jump scare, boss kill, fail with visible cause).
  2. Famous story beat with live streamer comeback.
  3. Blunt hot takes/rants about a named game or mechanic.
- **Demote (<50):** Off-screen reactions, rage with no clear cause, chat reading/subs/donations, inventory/map/loading screens.

### `podcast` (Podcast / Interview / Debate)
- **Prioritize:** Opinion bombs, surprising revelations/confessions, heated disagreement/pushback, story climaxes, witty banter, standalone quotable one-liners, concrete advice.
- **Rule:** Open on the strongest sentence of the **answer**, not the interviewer's long question (unless the question itself is the hook). Skip guest bios, intros, ad reads.

### `vlog`
- **Hard requirement:** Creator must be speaking (skip pure music/crowd/walking filler).
- **Prioritize:** Story payoffs, raw reactions, mishaps ("something goes wrong"), trying something for the first time, blunt opinions, practical travel/cost tips.

### `tutorial` (Tutorial / Explainer)
- **Prioritize:** One complete, self-contained tip: common mistake + fix, surprising before/after, counter-intuitive claim ("you've been doing this wrong"), crisp "why" explanation.
- **Rule:** Must stand alone without "as we set up earlier". Skip installs, intros, sponsor reads.

### `sports`
- **Prioritize:** Decisive plays (knockout, goal, buzzer-beater, upset) with 1–2s build-up, turnarounds, impossible skill, raw celebration/controversy, iconic commentary call.
- **Rule:** The action itself must be inside the span; skip studio talk, replays, ad breaks.
