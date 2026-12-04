"""Extract resized JPEG keyframes from source video spans for optional visual checks."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from . import proc

FRAMES_PER_CLIP = 4
FRAME_LONG_SIDE = 768


def _duration(path: str) -> float:
    try:
        out = proc.run_checked(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path],
            what="ffprobe (clip duration)", capture_stdout=True,
        ).stdout
        return float((out or "0").strip())
    except Exception:
        return 0.0


def grab_frame(path: str, t: float, long_side: int = FRAME_LONG_SIDE) -> Optional[bytes]:
    """One JPEG frame at `t` seconds, scaled so its long side is `long_side`."""
    scale = f"scale='if(gt(iw,ih),{long_side},-2)':'if(gt(iw,ih),-2,{long_side})'"
    try:
        out = proc.run(
            ["ffmpeg", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", path,
             "-frames:v", "1", "-vf", scale, "-q:v", "4",
             "-f", "image2pipe", "-c:v", "mjpeg", "-"],
            capture_output=True,
        ).stdout
    except Exception:
        return None
    return out or None


def sample_frames(
    path: str,
    start: float,
    end: float,
    count: int = FRAMES_PER_CLIP,
    long_side: int = FRAME_LONG_SIDE,
) -> List[tuple[float, bytes]]:
    """`count` `(timestamp, jpeg_bytes)` frames spread evenly inside `[start, end]`."""
    if end <= start:
        end = start + (_duration(path) or 30.0)
    step = (end - start) / (max(1, count) + 1)
    out: List[tuple[float, bytes]] = []
    for i in range(1, max(1, count) + 1):
        ts = round(start + step * i, 3)
        jpg = grab_frame(path, ts, long_side=long_side)
        if jpg:
            out.append((ts, jpg))
    return out


def extract_clip_frames(
    source_path: str,
    clips: List[Dict],
    out_dir: str | Path,
    count: int = FRAMES_PER_CLIP,
    long_side: int = FRAME_LONG_SIDE,
    only_indices: Optional[set[int]] = None,
) -> List[Dict]:
    """Write resized JPEG frames to `out_dir` for each selected clip and return metadata."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    extracted: List[Dict] = []

    for idx, clip in enumerate(clips, 1):
        if only_indices is not None and idx not in only_indices:
            continue
        start = float(clip.get("start_time", clip.get("start", 0.0)) or 0.0)
        end = float(clip.get("end_time", clip.get("end", 0.0)) or 0.0)
        samples = sample_frames(source_path, start, end, count=count, long_side=long_side)
        frame_entries: List[Dict] = []
        for f_idx, (ts, data) in enumerate(samples, 1):
            filename = f"clip_{idx:02d}_f{f_idx}.jpg"
            frame_path = target_dir / filename
            frame_path.write_bytes(data)
            frame_entries.append({"timestamp": ts, "path": str(frame_path.resolve())})
        extracted.append({
            "clip_index": idx,
            "title": str(clip.get("title") or f"Clip {idx}"),
            "start_time": start,
            "end_time": end,
            "frames": frame_entries,
        })

    return extracted
