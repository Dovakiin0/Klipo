"""Transcript chunking, audio/chat annotation, boundary snapping, and scoring (no LLM calls)."""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from . import boundaries, scorecard, signals, visual
from .signals import AudioTrack

HOOK_SCORE_WEIGHT = 0.4
MAX_CLIP_SECONDS = 90.0
CHUNK_SIZE_SECONDS = 1200.0
CHUNK_OVERLAP_SECONDS = 60.0
CHAT_SPIKES_PER_CHUNK = 6
AUDIO_PEAKS_PER_CHUNK = 6
MAX_SHARED_FRACTION = 0.25
MAX_SHARED_SECONDS = 6.0


def _coerce_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _coerce_int(value: object, default: int = 0) -> int:
    try:
        return int(round(float(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _clip_ceiling(clip_seconds: Optional[List[float]]) -> float:
    if clip_seconds and len(clip_seconds) == 2:
        return max(MAX_CLIP_SECONDS, float(clip_seconds[1]) * 1.2)
    return MAX_CLIP_SECONDS


def top_audio_peaks(
    audio: Optional[AudioTrack],
    start: float,
    end: float,
    limit: int = AUDIO_PEAKS_PER_CHUNK,
    min_gap: float = 25.0,
) -> List[Tuple[float, float]]:
    """Return strongest non-overlapping `(timestamp, normalized_spike)` peaks in `[start, end]`."""
    if not audio or not audio.rms or end <= start or audio._p95 <= 0:
        return []
    a = audio._index(start)
    b = audio._index(end)
    floor = max(audio._p50 * 1.6, audio._p95 * 0.65)
    candidates: List[Tuple[float, float]] = []
    for i in range(a, b + 1):
        val = audio.rms[i]
        if val >= floor:
            t = round(i * audio.window, 1)
            strength = round(min(1.0, val / audio._p95), 2)
            candidates.append((strength, t))
    candidates.sort(reverse=True)
    chosen: List[Tuple[float, float]] = []
    for strength, t in candidates:
        if any(abs(t - kept_t) < min_gap for kept_t, _ in chosen):
            continue
        chosen.append((t, strength))
        if len(chosen) >= limit:
            break
    chosen.sort(key=lambda pair: pair[0])
    return chosen


def build_transcript_text(
    transcript: Dict,
    chat=None,
    offset: float = 0.0,
    audio: Optional[AudioTrack] = None,
) -> str:
    """Format timestamped transcript lines in source seconds, with chat & audio markers."""
    segments = transcript.get("segments", [])
    if not segments:
        return ""

    lines: List[Tuple[float, str]] = [
        (float(s["start"]), f"[{float(s['start']):.1f}s] {str(s.get('text') or '').strip()}")
        for s in segments
    ]
    win_start = float(transcript.get("_offset", offset) or 0.0)
    win_end = float(transcript.get("_end") or max(win_start + float(transcript.get("duration") or 0.0), float(segments[-1]["end"])))

    if chat:
        for t, ratio in chat.spikes(win_start, win_end, limit=CHAT_SPIKES_PER_CHUNK):
            lines.append((float(t), f"[{float(t):.1f}s] >>> CHAT SPIKE: {ratio}x its usual pace <<<"))

    if audio:
        for t, strength in top_audio_peaks(audio, win_start, win_end, limit=AUDIO_PEAKS_PER_CHUNK):
            lines.append((float(t), f"[{float(t):.1f}s] >>> AUDIO PEAK: loudness={strength:.2f} <<<"))

    lines.sort(key=lambda pair: pair[0])
    return "\n".join(line for _, line in lines)


def chunk_transcript(
    transcript: Dict,
    chunk_seconds: float = CHUNK_SIZE_SECONDS,
    overlap_seconds: float = CHUNK_OVERLAP_SECONDS,
) -> List[Dict]:
    """Split a transcript into overlapping windows, keeping segment timestamps in source seconds."""
    segments = transcript.get("segments", [])
    duration = float(transcript.get("duration") or (segments[-1]["end"] if segments else 0.0))
    if not segments or duration <= 0:
        return []

    chunk_seconds = max(120.0, float(chunk_seconds))
    overlap_seconds = max(0.0, min(chunk_seconds * 0.4, float(overlap_seconds)))

    chunks: List[Dict] = []
    start = 0.0
    step = max(60.0, chunk_seconds - overlap_seconds)
    while start < duration:
        end = min(start + chunk_seconds, duration)
        seg_end = min(end + overlap_seconds, duration)
        chunk_segs = [
            s for s in segments
            if float(s["start"]) >= start and float(s["end"]) <= seg_end
        ]
        if chunk_segs:
            chunk = dict(transcript)
            chunk["segments"] = [dict(seg) for seg in chunk_segs]
            chunk["duration"] = seg_end - start
            chunk["_offset"] = start
            chunk["_end"] = seg_end
            chunks.append(chunk)
        if seg_end >= duration:
            break
        start += step
    return chunks


def normalize_clips(
    raw_clips: object,
    duration: float = 0.0,
    clip_seconds: Optional[List[float]] = None,
) -> List[Dict]:
    """Normalize agent-supplied clip proposals into Klipo's canonical dict shape."""
    if not isinstance(raw_clips, list):
        return []
    ceiling = _clip_ceiling(clip_seconds)
    max_end = duration if duration > 0 else float("inf")
    cleaned: List[Dict] = []

    for item in raw_clips:
        if not isinstance(item, dict):
            continue
        start = _coerce_float(item.get("start_time", item.get("start")), default=-1.0)
        end = _coerce_float(item.get("end_time", item.get("end")), default=-1.0)
        if start < 0 or end <= start:
            continue
        if (end - start) > ceiling:
            continue
        if max_end != float("inf"):
            start = min(start, max_end)
            end = min(end, max_end)
            if end <= start:
                continue

        viral = max(0, min(100, _coerce_int(item.get("viral_score", item.get("score")), default=75)))
        hook = max(0, min(100, _coerce_int(item.get("hook_score"), default=viral)))
        blended = int(round(HOOK_SCORE_WEIGHT * hook + (1.0 - HOOK_SCORE_WEIGHT) * viral))

        entry = dict(item)
        entry.pop("start", None)
        entry.pop("end", None)
        entry.update({
            "title": str(item.get("title") or "Untitled Clip").strip(),
            "start_time": start,
            "end_time": end,
            "score": blended,
            "viral_score": viral,
            "hook_score": hook,
            "first_line": str(item.get("first_line") or "").strip(),
            "hook_sentence": str(item.get("hook_sentence") or item.get("first_line") or "").strip(),
            "virality_reason": str(item.get("virality_reason") or item.get("reason") or "").strip(),
            "on_screen": str(item.get("on_screen") or "").strip()[:200],
            "ask": max(0, _coerce_int(item.get("ask"), default=0)),
        })
        cleaned.append(entry)

    return cleaned


def dedupe_highlights(highlights: List[Dict]) -> List[Dict]:
    """Drop lower-scoring clips that share real footage with a higher-scoring kept clip."""
    ranked = sorted(highlights, key=lambda x: int(x.get("score", 0) or 0), reverse=True)
    kept: List[Dict] = []
    for h in ranked:
        h_start = float(h["start_time"])
        h_end = float(h["end_time"])
        h_dur = h_end - h_start
        overlapping = False
        for k in kept:
            latest_start = max(h_start, float(k["start_time"]))
            earliest_end = min(h_end, float(k["end_time"]))
            overlap = earliest_end - latest_start
            shorter = min(h_dur, float(k["end_time"]) - float(k["start_time"]))
            if overlap > 0 and (
                overlap > MAX_SHARED_FRACTION * shorter or overlap > MAX_SHARED_SECONDS
            ):
                overlapping = True
                break
        if not overlapping:
            kept.append(h)
    return kept


def finalize(
    highlights: List[Dict],
    transcript: Dict,
    clip_seconds: Optional[List[float]] = None,
    audio: Optional[AudioTrack] = None,
    content_type: str = "",
    reserve_seconds: float = 0.0,
    source_path: Optional[str] = None,
    chat=None,
    dedupe: bool = True,
    measure_visual: bool = True,
) -> List[Dict]:
    """Snap clip boundaries, measure visual & audio signals, rescore, dedupe, and attach scorecards."""
    snapped = boundaries.refine(
        highlights,
        transcript,
        clip_seconds=clip_seconds,
        audio=audio,
        content_type=content_type,
        reserve_seconds=reserve_seconds,
    )
    if measure_visual and source_path:
        visual.measure_all(snapped, source_path)
    signals.rescore(snapped, transcript, audio, chat, None)
    if dedupe:
        snapped = dedupe_highlights(snapped)
    snapped.sort(key=lambda h: int(h.get("score", 0) or 0), reverse=True)
    scorecard.attach(snapped)
    return snapped
