"""16:9 landscape compilation renderer.

Cuts uncropped landscape segments directly from the original source video(s)
using highlight timestamps, normalises resolution, frame rate and loudness
(-14 LUFS), applies smooth fade transitions, and concatenates them into a
single YouTube-ready 16:9 MP4 with exact chapter timestamps.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import accel, brand, captions, proc
from .gaming_layout import _probe_dimensions, _probe_duration
from .render import LOUDNESS_FILTER

DEFAULT_FADE_SECONDS = 0.35
BADGE_DURATION = 3.2
BADGE_FADE_IN_MS = 250
BADGE_FADE_OUT_MS = 350
BADGE_MAX_CHARS = 64


def _clean_overlay_title(title: str, max_chars: int = BADGE_MAX_CHARS) -> str:
    """Normalise a clip title for safe libass rendering in a lower-third badge."""
    text = re.sub(r"\s+", " ", str(title or "")).strip()
    text = re.sub(r"(?:\s+#\S+)+$", "", text).strip()
    text = text.replace("\\", "/").replace("{", "(").replace("}", ")")
    if len(text) > max_chars:
        trimmed = text[:max_chars - 3].rsplit(" ", 1)[0].rstrip(" ,;:-|")
        text = (trimmed or text[:max_chars - 3]) + "..."
    return text


def _build_segment_badge_ass(
    index: int,
    title: str,
    width: int,
    height: int,
    dur: float,
    fade_seconds: float,
) -> str:
    """Build an ASS script for a bottom-left dark-pill chapter badge (#N Title)."""
    safe_title = _clean_overlay_title(title)
    if not safe_title:
        return ""

    show_start = round(min(0.25, max(0.0, fade_seconds * 0.5)), 2)
    show_end = round(min(dur - max(0.2, fade_seconds), show_start + BADGE_DURATION), 2)
    if show_end - show_start < 0.8:
        return ""

    preset = captions.look("clean") or {}
    font_name = preset.get("font") or "Montserrat ExtraBold"
    font_size = max(18, int(round(height * 0.032)))
    pad = round(font_size * 0.38, 1)
    margin_l = int(round(width * 0.042))
    margin_r = int(round(width * 0.28))
    margin_v = int(round(height * 0.075))

    white = captions._ass_colour("FFFFFF")
    accent = captions._ass_colour("FFE14D")
    # Solid dark pill avoids seam artifacts between accent and title colour runs;
    # \fad handles smooth transparency fade-in and fade-out.
    box_col = captions._ass_colour("12141A", 0x00)

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Badge,{font_name},{font_size},{white},{white},{box_col},{box_col},"
        f"0,0,0,0,100,100,0.3,0,3,{pad},0,1,{margin_l},{margin_r},{margin_v},1\n"
        "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    event = (
        f"Dialogue: 0,{captions._ass_time(show_start)},{captions._ass_time(show_end)},"
        f"Badge,,0,0,0,,{{\\fad({BADGE_FADE_IN_MS},{BADGE_FADE_OUT_MS})}}"
        f"{{\\1c{accent}}}#{index}{{\\1c{white}}}  {safe_title}\n"
    )
    return header + event


def _probe_audio_and_fps(source_path: str) -> Tuple[bool, int]:
    """Return (has_audio, target_fps_30_or_60) for a source video."""
    has_audio = False
    fps = 30
    try:
        out = proc.run_checked(
            ["ffprobe", "-v", "error", "-show_entries",
             "stream=codec_type,r_frame_rate", "-of", "json", source_path],
            what="ffprobe (compilation source)", capture_stdout=True,
        ).stdout
        streams = json.loads(out).get("streams") or []
        for s in streams:
            ctype = s.get("codec_type")
            if ctype == "audio":
                has_audio = True
            elif ctype == "video" and s.get("r_frame_rate"):
                rate = str(s["r_frame_rate"])
                if "/" in rate:
                    num, den = rate.split("/", 1)
                    val = float(num) / max(1.0, float(den))
                else:
                    val = float(rate)
                if val >= 50.0:
                    fps = 60
    except Exception:
        pass
    return has_audio, fps


def _choose_output_size(sources: List[str], quality: str = "best") -> Tuple[int, int]:
    """Choose 16:9 output dimensions from quality preference and source sizes."""
    q = (quality or "best").strip().lower()
    if q == "720":
        return 1280, 720
    if q == "1080":
        return 1920, 1080

    # "best": climb to 2560x1440 only if every source has at least ~1440p.
    dims: List[Tuple[int, int]] = []
    for src in dict.fromkeys(sources):
        try:
            dims.append(_probe_dimensions(src))
        except Exception:
            pass
    if dims and all(w >= int(2560 * 0.85) and h >= int(1440 * 0.85) for w, h in dims):
        return 2560, 1440
    return 1920, 1080


def _render_segment(
    source_path: str,
    start: float,
    end: float,
    out_path: str,
    width: int,
    height: int,
    fps: int,
    has_audio: bool,
    fade_seconds: float,
    index: int = 1,
    title: str = "",
    tmp_dir: Optional[Path] = None,
    fonts_dir: str = "",
    overlay_title: bool = True,
    logo_path: Optional[str] = None,
    logo_corner: str = brand.DEFAULT_CORNER,
) -> float:
    """Cut and normalise one 16:9 landscape segment, returning its duration."""
    dur = max(0.5, float(end) - float(start))
    fade = fade_seconds if (fade_seconds > 0 and dur > fade_seconds * 2.5) else 0.0
    abs_src = str(Path(source_path).resolve())
    abs_out = str(Path(out_path).resolve())

    inputs: List[str] = ["-ss", f"{max(0.0, start):.3f}", "-t", f"{dur:.3f}", "-i", abs_src]
    next_in = 1
    chains: List[str] = [
        f"[0:v:0]scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        f"fps={fps},format=yuv420p,setsar=1[v0]"
    ]
    cur_v = "v0"

    if has_audio:
        a_chain = (
            f"[0:a:0]{LOUDNESS_FILTER},"
            f"aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo"
        )
        if fade > 0:
            fade_out_at = max(0.0, dur - fade)
            a_chain += (
                f",afade=t=in:st=0:d={fade:.3f}"
                f",afade=t=out:st={fade_out_at:.3f}:d={fade:.3f}"
            )
        a_chain += "[a]"
    else:
        inputs.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
        a_chain = f"[{next_in}:a]atrim=duration={dur:.3f}[a]"
        next_in += 1

    if logo_path and os.path.isfile(logo_path):
        abs_logo = str(Path(logo_path).resolve())
        inputs.extend(["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", abs_logo])
        logo_idx = next_in
        next_in += 1
        box = max(16, int(min(width, height) * brand.SIZE) // 2 * 2)
        mx = int(round(width * 0.032))
        my = int(round(height * 0.045))
        corner = (logo_corner or brand.DEFAULT_CORNER).strip().lower()
        lx = f"W-w-{mx}" if corner.endswith("right") else str(mx)
        ly = f"H-h-{my}" if corner.startswith("bottom") else str(my)
        chains.append(
            f"[{logo_idx}:v]scale={box}:{box}:force_original_aspect_ratio=decrease,"
            f"format=rgba,colorchannelmixer=aa={brand.OPACITY}[logo_pic]"
        )
        chains.append(f"[{cur_v}][logo_pic]overlay=x={lx}:y={ly}:eof_action=pass[vlogo]")
        cur_v = "vlogo"

    encode_cwd: Optional[str] = None
    if overlay_title and tmp_dir is not None:
        ass_text = _build_segment_badge_ass(index, title, width, height, dur, fade)
        if ass_text:
            badge_file = Path(tmp_dir) / f"badge_{index:04d}.ass"
            badge_file.write_text(ass_text, encoding="utf-8")
            sub_opt = f"subtitles={badge_file.name}" + (
                f":fontsdir={fonts_dir}" if fonts_dir else ""
            )
            chains.append(f"[{cur_v}]{sub_opt}[vsub]")
            cur_v = "vsub"
            encode_cwd = str(Path(tmp_dir).resolve())

    if fade > 0:
        fade_out_at = max(0.0, dur - fade)
        chains.append(
            f"[{cur_v}]fade=t=in:st=0:d={fade:.3f},"
            f"fade=t=out:st={fade_out_at:.3f}:d={fade:.3f}[v]"
        )
    else:
        chains.append(f"[{cur_v}]null[v]")

    filt = ";".join(chains + [a_chain])

    accel.run_encode(lambda enc: [
        "ffmpeg", "-y", "-loglevel", "error",
        *inputs,
        "-filter_complex", filt,
        "-map", "[v]", "-map", "[a]",
        *enc,
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        abs_out,
    ], what="ffmpeg (16:9 compilation segment)", crf=20, cwd=encode_cwd)

    actual = _probe_duration(abs_out)
    return actual if actual > 0 else dur


def render_compilation(
    segments: List[Dict],
    out_path: str,
    quality: str = "best",
    fade_seconds: float = DEFAULT_FADE_SECONDS,
    on_progress: Optional[Callable[[int, int, str], None]] = None,
    overlay_titles: bool = True,
    logo_path: Optional[str] = None,
    logo_corner: Optional[str] = None,
) -> Dict:
    """Render an uncropped 16:9 landscape compilation video from `segments`.

    Each entry in `segments` must provide:
      - `source_path`: existing path to the original uncropped video
      - `start_time`: segment start in seconds
      - `end_time`: segment end in seconds
      - `title`: human-readable chapter title

    When `logo_path` is None, the channel's configured Settings logo (`brand.logo_path()`)
    is used if present; pass `""` to disable the watermark explicitly.

    Returns a dict with `output_path`, `duration`, `width`, `height`, and
    `chapters` (`[{"offset": float, "title": str, ...}]`).
    """
    if not segments:
        raise ValueError("No segments provided for compilation.")

    for seg in segments:
        src = seg.get("source_path") or ""
        title = seg.get("title") or "clip"
        if not src or not os.path.isfile(src):
            raise FileNotFoundError(
                f"Original video not found for '{title}'. "
                "Keep the original downloaded/uploaded video on disk to compile in 16:9."
            )

    sources = [str(s["source_path"]) for s in segments]
    width, height = _choose_output_size(sources, quality=quality)

    meta_by_src: Dict[str, Tuple[bool, int]] = {}
    fps_votes: List[int] = []
    for src in dict.fromkeys(sources):
        has_audio, src_fps = _probe_audio_and_fps(src)
        meta_by_src[src] = (has_audio, src_fps)
        fps_votes.append(src_fps)
    target_fps = 60 if (fps_votes and max(fps_votes) >= 60 and min(fps_votes) >= 50) else 30

    print(f"[compile] rendering {len(segments)} segment(s) at {width}x{height} "
          f"{target_fps}fps (fade={fade_seconds:.2f}s)", flush=True)

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="klipo_compile_"))

    chapters: List[Dict] = []
    part_paths: List[Path] = []
    offset = 0.0

    try:
        resolved_logo: Optional[str]
        if logo_path is None:
            lp = brand.logo_path()
            resolved_logo = str(lp) if lp else None
        else:
            resolved_logo = logo_path or None
        resolved_corner = logo_corner or brand.corner()

        fonts_dir = ""
        if overlay_titles and captions.copy_font("clean", tmp_dir / "fonts"):
            fonts_dir = "fonts"

        total = len(segments)
        for i, seg in enumerate(segments, 1):
            proc.raise_if_cancelled()
            src = str(seg["source_path"])
            start = float(seg["start_time"])
            end = float(seg["end_time"])
            title = str(seg.get("title") or f"Clip {i}").strip()
            has_audio, _ = meta_by_src[src]

            if on_progress:
                on_progress(i, total, title)
            print(f"[compile] {i}/{total}: {title} ({start:.1f}s -> {end:.1f}s)", flush=True)

            part = tmp_dir / f"part_{i:04d}.mp4"
            actual_dur = _render_segment(
                src, start, end, str(part),
                width=width, height=height, fps=target_fps,
                has_audio=has_audio, fade_seconds=fade_seconds,
                index=i, title=title, tmp_dir=tmp_dir,
                fonts_dir=fonts_dir, overlay_title=overlay_titles,
                logo_path=resolved_logo, logo_corner=resolved_corner,
            )
            part_paths.append(part)
            chapters.append({
                "index": i,
                "offset": round(offset, 2),
                "duration": round(actual_dur, 2),
                "title": title,
                "start_time": start,
                "end_time": end,
                "source_job_id": seg.get("source_job_id"),
            })
            offset += actual_dur

        proc.raise_if_cancelled()
        concat_list = tmp_dir / "concat.txt"
        lines = []
        for p in part_paths:
            escaped = str(p.resolve()).replace("'", "'\\''")
            lines.append(f"file '{escaped}'")
        concat_list.write_text("\n".join(lines), encoding="utf-8")

        tmp_out = out_file.with_suffix(".tmp.mp4")
        proc.run_checked([
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", "-movflags", "+faststart",
            str(tmp_out),
        ], what="ffmpeg (concat 16:9 compilation)")
        os.replace(tmp_out, out_file)

        total_dur = _probe_duration(str(out_file)) or offset
        print(f"[compile] ready: {out_file.name} ({total_dur:.1f}s, {len(chapters)} chapters)",
              flush=True)
        return {
            "output_path": str(out_file),
            "duration": round(total_dur, 1),
            "width": width,
            "height": height,
            "fps": target_fps,
            "chapters": chapters,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
