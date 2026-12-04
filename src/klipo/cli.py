"""Klipo CLI — JSON-first local video clipping & compilation tool."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import __version__
from .engine import (
    accel,
    brand,
    captions,
    chat,
    chunking,
    compilation,
    config,
    content_kinds,
    downloader,
    faces,
    frames,
    layout_spec,
    proc,
    render as render_mod,
    signals,
    transcriber,
    youtube_upload,
    yt_access,
)
from .engine.bundled import asset_dir


def _slug(text: str, limit: int = 48) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return (cleaned[:limit].rstrip("_")) or "clip"


def _parse_only(raw: Optional[str]) -> Optional[Set[int]]:
    if not raw or not raw.strip():
        return None
    out: Set[int] = set()
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            a, b = token.split("-", 1)
            lo, hi = int(a), int(b)
            for idx in range(min(lo, hi), max(lo, hi) + 1):
                out.add(idx)
        else:
            out.add(int(token))
    return out or None


def _probe_video_meta(source_path: str) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "width": 0,
        "height": 0,
        "duration": 0.0,
        "fps": 0.0,
        "has_audio": False,
    }
    try:
        out = proc.run_checked(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
                "-of", "json", source_path,
            ],
            what="ffprobe (source metadata)",
            capture_stdout=True,
        ).stdout
        data = json.loads(out or "{}")
        fmt = data.get("format") or {}
        if fmt.get("duration") is not None:
            meta["duration"] = round(float(fmt["duration"]), 3)
        for s in data.get("streams") or []:
            ctype = s.get("codec_type")
            if ctype == "audio":
                meta["has_audio"] = True
            elif ctype == "video" and not meta["width"]:
                meta["width"] = int(s.get("width") or 0)
                meta["height"] = int(s.get("height") or 0)
                rate = str(s.get("r_frame_rate") or "")
                if "/" in rate:
                    num, den = rate.split("/", 1)
                    meta["fps"] = round(float(num) / max(1.0, float(den)), 2)
                elif rate:
                    meta["fps"] = round(float(rate), 2)
    except Exception:
        pass
    return meta


def _resolve_source_arg(source_or_bundle: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Return `(source_video_path, bundle_dict_or_None)`."""
    p = Path(source_or_bundle).expanduser()
    if p.is_file() and p.suffix.lower() == ".json":
        bundle = json.loads(p.read_text(encoding="utf-8-sig"))
        src = str(bundle.get("source_path") or "")
        if not src or not os.path.isfile(src):
            raise FileNotFoundError(
                f"Bundle {p} points to missing source_path: {src!r}"
            )
        return src, bundle
    if not p.exists():
        raise FileNotFoundError(f"Source file not found: {source_or_bundle}")
    return str(p.resolve()), None


def _run_json_aware(
    as_json: bool,
    fn: Callable[[], Dict[str, Any]],
    human_printer: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> int:
    real_stdout = sys.stdout
    try:
        if as_json:
            with contextlib.redirect_stdout(sys.stderr):
                payload = fn()
            real_stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            real_stdout.flush()
        else:
            payload = fn()
            if human_printer:
                human_printer(payload)
            else:
                real_stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return 0 if payload.get("ok", True) else 1
    except Exception as exc:
        if as_json:
            err_payload = {"ok": False, "error": str(exc), "error_type": type(exc).__name__}
            real_stdout.write(json.dumps(err_payload, indent=2, ensure_ascii=False) + "\n")
            real_stdout.flush()
        else:
            sys.stderr.write(f"[klipo] error: {exc}\n")
        return 1


# ----------------------------------------------------------------- subcommands

def _cmd_doctor(_args: argparse.Namespace) -> Dict[str, Any]:
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    ffmpeg_ver = ""
    if ffmpeg_path:
        try:
            out = proc.run(["ffmpeg", "-version"], capture_output=True, text=True, timeout=10).stdout
            ffmpeg_ver = (out or "").splitlines()[0].strip() if out else ""
        except Exception:
            pass

    def _check_mod(name: str) -> Dict[str, Any]:
        try:
            mod = __import__(name)
            return {"ok": True, "version": getattr(mod, "__version__", "")}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    yt_dlp_info = _check_mod("yt_dlp")
    if yt_dlp_info["ok"]:
        try:
            import yt_dlp.version  # type: ignore
            yt_dlp_info["version"] = getattr(yt_dlp.version, "__version__", "")
        except Exception:
            pass

    fw_info = _check_mod("faster_whisper")
    ct2_info = _check_mod("ctranslate2")
    cv2_info = _check_mod("cv2")
    if cv2_info["ok"]:
        import cv2  # type: ignore
        cv2_info["yunet_supported"] = hasattr(cv2, "FaceDetectorYN")

    yunet_path = faces.model_path()
    fonts_dir = asset_dir("fonts")
    emoji_dir = asset_dir("emoji")
    playbook_dir = asset_dir("playbook")

    fonts_count = len(list(fonts_dir.glob("*.ttf"))) if fonts_dir else 0
    emoji_count = len(list(emoji_dir.glob("*.png"))) if emoji_dir else 0
    playbook_ok = bool(playbook_dir and (playbook_dir / "short-form-algorithms.md").is_file())

    hw_enc = accel.probe_video() if ffmpeg_path else None
    w_device, w_reason = accel.whisper_device(transcriber._register_cuda_dlls)
    cookies_info = yt_access.status_summary()
    yt_info = youtube_upload.status()

    all_ok = bool(
        ffmpeg_path
        and ffprobe_path
        and yt_dlp_info["ok"]
        and fw_info["ok"]
        and ct2_info["ok"]
        and cv2_info["ok"]
        and yunet_path is not None
    )

    hints: List[str] = []
    if not ffmpeg_path or not ffprobe_path:
        hints.append("Install ffmpeg & ffprobe and ensure both are on PATH.")
    if w_device == "cpu" and "CUDA libraries are not installed" in w_reason:
        hints.append("Install CUDA add-on for faster GPU transcription: uv tool install 'klipo[nvidia]'")

    return {
        "ok": all_ok,
        "version": __version__,
        "python": sys.version.split()[0],
        "ffmpeg": {"ok": bool(ffmpeg_path), "path": ffmpeg_path or "", "version": ffmpeg_ver},
        "ffprobe": {"ok": bool(ffprobe_path), "path": ffprobe_path or ""},
        "packages": {
            "yt_dlp": yt_dlp_info,
            "faster_whisper": fw_info,
            "ctranslate2": ct2_info,
            "opencv": cv2_info,
        },
        "yunet": {"ok": yunet_path is not None, "path": str(yunet_path) if yunet_path else ""},
        "assets": {
            "fonts": fonts_count,
            "emoji": emoji_count,
            "playbook": playbook_ok,
        },
        "acceleration": {
            "video_encoder": hw_enc[0] if hw_enc else accel.CPU_ENCODER,
            "video_label": hw_enc[1] if hw_enc else accel.CPU_LABEL,
            "whisper_device": w_device,
            "whisper_reason": w_reason,
        },
        "cookies": cookies_info,
        "youtube": {
            "client": yt_info.get("client"),
            "connected": yt_info.get("connected"),
            "channel_title": yt_info.get("channel_title", ""),
        },
        "config_dir": str(config.config_dir()),
        "hints": hints,
    }


def _print_doctor(data: Dict[str, Any]) -> None:
    print(f"Klipo v{data['version']} (Python {data['python']})")
    print(f"  ffmpeg:         {'OK' if data['ffmpeg']['ok'] else 'MISSING'} {data['ffmpeg'].get('path', '')}")
    print(f"  ffprobe:        {'OK' if data['ffprobe']['ok'] else 'MISSING'} {data['ffprobe'].get('path', '')}")
    for pkg, info in data["packages"].items():
        status = f"OK ({info.get('version') or 'installed'})" if info["ok"] else f"MISSING ({info.get('error', '')})"
        print(f"  {pkg + ':':15s} {status}")
    print(f"  yunet model:    {'OK' if data['yunet']['ok'] else 'MISSING'} {data['yunet'].get('path', '')}")
    print(f"  bundled assets: {data['assets']['fonts']} fonts, {data['assets']['emoji']} emoji")
    acc = data["acceleration"]
    print(f"  video encoder:  {acc['video_label']} ({acc['video_encoder']})")
    print(f"  whisper device: {acc['whisper_device']} ({acc['whisper_reason']})")
    ck = data.get("cookies") or {}
    ck_check = ck.get("check") or {}
    ck_desc = (
        f"{ck_check.get('cookies', 0)} cookies ({ck.get('active_file')})"
        if ck_check.get("ok")
        else f"mode={ck.get('mode', 'auto')} (no active cookies.txt)"
    )
    print(f"  yt cookies:     {ck_desc}")
    yt = data.get("youtube") or {}
    yt_desc = (
        f"connected ({yt.get('channel_title') or 'channel'})"
        if yt.get("connected")
        else ("client ready" if yt.get("client") else "not configured")
    )
    print(f"  youtube oauth:  {yt_desc}")
    for h in data.get("hints") or []:
        print(f"  hint:           {h}")


def _cmd_prepare(args: argparse.Namespace) -> Dict[str, Any]:
    config.set_runtime_overrides(
        whisper_model=args.model,
        whisper_device=args.device,
        cookies_file=args.cookies,
        cookies_browser=args.cookies_browser,
    )

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    source_dir = out_dir / "source"
    chunks_dir = out_dir / "chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    source_input = args.source.strip()
    is_url = source_input.startswith(("http://", "https://"))
    video_meta: Dict[str, Any] = {}
    if is_url:
        try:
            video_meta = downloader.fetch_video_meta(source_input)
        except Exception:
            video_meta = {}
        source_path = downloader.download_youtube_local(
            source_input, fmt=args.quality, out_dir=str(source_dir)
        )
    else:
        source_path = downloader.download_youtube_local(source_input, fmt=args.quality)
        video_meta = {"title": Path(source_path).stem, "description": "", "tags": [], "uploader": ""}

    source_path = str(Path(source_path).resolve())
    media_meta = _probe_video_meta(source_path)

    lang = None if not args.language or args.language.lower() == "auto" else args.language
    transcript = transcriber.transcribe_local(source_path, language=lang)
    segments = transcript.get("segments") or []
    if not segments:
        raise RuntimeError(
            "Whisper produced no speech segments. Check audio track or try a larger --model."
        )

    duration = float(transcript.get("duration") or media_meta.get("duration") or segments[-1]["end"])
    transcript["duration"] = duration

    audio = signals.analyse_audio(source_path, duration)
    chat_track = None if args.no_chat else chat.load(source_path, source_input if is_url else "")
    if chat_track:
        chat_track.ignore_requests(transcript)

    chunk_seconds = max(2.0, float(args.chunk_minutes)) * 60.0
    if duration <= chunk_seconds * 1.25:
        chunks = [{
            **transcript,
            "_offset": 0.0,
            "_end": duration,
        }]
    else:
        chunks = chunking.chunk_transcript(
            transcript,
            chunk_seconds=chunk_seconds,
            overlap_seconds=chunking.CHUNK_OVERLAP_SECONDS,
        )
        if not chunks:
            chunks = [{**transcript, "_offset": 0.0, "_end": duration}]

    # Clear stale chunk files if re-preparing into the same folder
    for old in chunks_dir.glob("chunk_*.txt"):
        old.unlink(missing_ok=True)

    chunk_manifest: List[Dict[str, Any]] = []
    for idx, ch in enumerate(chunks, 1):
        ch_start = float(ch.get("_offset", 0.0))
        ch_end = float(ch.get("_end", duration))
        txt = chunking.build_transcript_text(ch, chat=chat_track, offset=ch_start, audio=audio)
        ch_file = chunks_dir / f"chunk_{idx:02d}.txt"
        ch_file.write_text(txt + "\n", encoding="utf-8")
        chunk_manifest.append({
            "index": idx,
            "start": round(ch_start, 2),
            "end": round(ch_end, 2),
            "segment_count": len(ch.get("segments") or []),
            "file": str(ch_file.resolve()),
        })

    transcript_path = out_dir / "transcript.json"
    transcript_path.write_text(
        json.dumps(transcript, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    audio_peaks = [
        {"timestamp": t, "strength": s}
        for t, s in chunking.top_audio_peaks(audio, 0.0, duration, limit=15)
    ]
    chat_spikes = (
        [{"timestamp": round(float(t), 1), "ratio": ratio}
         for t, ratio in chat_track.spikes(0.0, duration, limit=15)]
        if chat_track else []
    )

    kind = content_kinds.normalise(args.kind)
    bundle = {
        "ok": True,
        "klipo_version": __version__,
        "source_input": source_input,
        "source_path": source_path,
        "transcript_path": str(transcript_path.resolve()),
        "work_dir": str(out_dir),
        "kind": kind,
        "language": lang or "auto",
        "duration": round(duration, 3),
        "media": media_meta,
        "video_meta": video_meta,
        "signals_summary": {
            "has_audio_envelope": bool(audio),
            "top_audio_peaks": audio_peaks,
            "has_chat": bool(chat_track),
            "chat_messages": int(chat_track.messages) if chat_track else 0,
            "top_chat_spikes": chat_spikes,
        },
        "total_segments": len(segments),
        "chunks": chunk_manifest,
    }
    bundle_path = out_dir / "bundle.json"
    bundle_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
    bundle["bundle_path"] = str(bundle_path.resolve())
    return bundle


def _load_plan(plan_path: Path) -> Dict[str, Any]:
    data = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        return {"clips": data}
    if not isinstance(data, dict):
        raise ValueError(f"Plan file {plan_path} must be a JSON object or list of clips.")
    return data


def _cmd_snap(args: argparse.Namespace) -> Dict[str, Any]:
    bundle_path = Path(args.bundle).expanduser().resolve()
    plan_path = Path(args.plan).expanduser().resolve()

    bundle = json.loads(bundle_path.read_text(encoding="utf-8-sig"))
    transcript_path = Path(bundle["transcript_path"])
    transcript = json.loads(transcript_path.read_text(encoding="utf-8-sig"))
    source_path = str(bundle["source_path"])
    duration = float(transcript.get("duration") or bundle.get("duration") or 0.0)

    plan_data = _load_plan(plan_path)
    raw_clips = plan_data.get("clips") or plan_data.get("highlights") or []
    clip_seconds = [float(args.min_sec), float(args.max_sec)] if (args.min_sec or args.max_sec) else None
    normalized = chunking.normalize_clips(raw_clips, duration=duration, clip_seconds=clip_seconds)

    audio = signals.analyse_audio(source_path, duration) if os.path.isfile(source_path) else None
    chat_track = chat.load(source_path, "") if os.path.isfile(source_path) else None

    content_type = str(plan_data.get("content_type") or plan_data.get("kind") or bundle.get("kind") or "")
    snapped = chunking.finalize(
        normalized,
        transcript,
        clip_seconds=clip_seconds,
        audio=audio,
        content_type=content_type,
        source_path=source_path if os.path.isfile(source_path) else None,
        chat=chat_track,
        dedupe=not args.no_dedupe,
        measure_visual=not args.no_visual,
    )

    out_plan = dict(plan_data)
    out_plan.pop("highlights", None)
    out_plan["clips"] = snapped

    if args.in_place:
        target_path = plan_path
    elif args.out:
        target_path = Path(args.out).expanduser().resolve()
    else:
        target_path = plan_path.with_name(plan_path.stem + ".snapped.json")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(json.dumps(out_plan, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "ok": True,
        "plan_path": str(target_path),
        "input_count": len(raw_clips),
        "output_count": len(snapped),
        "clips": snapped,
    }


def _cmd_frames(args: argparse.Namespace) -> Dict[str, Any]:
    source_path, bundle = _resolve_source_arg(args.source)
    plan_path = Path(args.plan).expanduser().resolve()
    plan_data = _load_plan(plan_path)
    raw_clips = plan_data.get("clips") or plan_data.get("highlights") or []
    if not raw_clips:
        raise ValueError(f"No clips found in {plan_path}")

    only = _parse_only(args.only)
    out_dir = (
        Path(args.out).expanduser().resolve()
        if args.out
        else (Path(bundle["work_dir"]) / "frames" if bundle and bundle.get("work_dir") else plan_path.parent / "frames")
    )
    extracted = frames.extract_clip_frames(
        source_path,
        raw_clips,
        out_dir=out_dir,
        count=max(1, int(args.count)),
        long_side=max(256, int(args.size)),
        only_indices=only,
    )
    return {
        "ok": True,
        "source_path": source_path,
        "frames_dir": str(out_dir),
        "clips": extracted,
    }


def _resolve_layout_name(raw_layout: str, kind: str) -> str:
    val = (raw_layout or "auto").strip().lower()
    if val == "face":
        return "facetrack"
    if val == "auto":
        return "stacked" if content_kinds.normalise(kind) == content_kinds.STREAM else "facetrack"
    return val


def _apply_quality(spec: layout_spec.LayoutSpec, quality: str) -> None:
    q = (quality or "source").strip().lower()
    if q in ("source", "best"):
        spec.match_source_quality = True
        spec.quality = "best"
    elif q in ("1080", "1080p"):
        spec.match_source_quality = False
        spec.quality = "1080"
    elif q in ("720", "720p"):
        spec.match_source_quality = False
        spec.quality = "720"


def _cmd_render(args: argparse.Namespace) -> Dict[str, Any]:
    config.set_runtime_overrides(processor=args.processor)
    accel.reset_run()

    source_path, bundle = _resolve_source_arg(args.source)
    plan_path = Path(args.plan).expanduser().resolve()
    plan_data = _load_plan(plan_path)
    raw_clips = plan_data.get("clips") or plan_data.get("highlights") or []
    if not raw_clips:
        raise ValueError(f"No clips found in {plan_path}")

    only = _parse_only(args.only)
    selected: List[Tuple[int, Dict[str, Any]]] = []
    for idx, item in enumerate(raw_clips, 1):
        if only is not None and idx not in only:
            continue
        clip = dict(item)
        clip["start_time"] = float(clip.get("start_time", clip.get("start", 0.0)))
        clip["end_time"] = float(clip.get("end_time", clip.get("end", 0.0)))
        if clip["end_time"] <= clip["start_time"]:
            continue
        clip["_plan_index"] = idx
        selected.append((idx, clip))

    if not selected:
        raise ValueError("No valid clips matched selection.")

    kind = content_kinds.normalise(
        args.kind if args.kind != "auto" else (plan_data.get("kind") or (bundle or {}).get("kind") or "other")
    )
    lang = None if not args.language or args.language.lower() == "auto" else args.language

    out_dir = (
        Path(args.out).expanduser().resolve()
        if args.out
        else (Path(bundle["work_dir"]) / "shorts" if bundle and bundle.get("work_dir") else Path("output").resolve())
    )
    out_dir.mkdir(parents=True, exist_ok=True)

    logo_path = args.logo or plan_data.get("logo")
    logo_corner = args.logo_corner or plan_data.get("logo_corner") or brand.DEFAULT_CORNER
    brand.configure(logo_path=logo_path, corner=logo_corner)

    base_layout = _resolve_layout_name(
        args.layout if args.layout != "auto" else str(plan_data.get("layout") or "auto"),
        kind,
    )
    aspect = args.aspect or str(plan_data.get("aspect_ratio") or "9:16")
    caption_style = captions.OFF if args.no_autoedit else captions.normalise(
        args.captions if args.captions is not None else str(plan_data.get("captions") or captions.DEFAULT)
    )

    # Group clips only if a clip sets its own layout/hook_open override; preserves batch efficiency
    rendered_results: List[Dict[str, Any]] = []
    for idx, clip in selected:
        clip_layout = _resolve_layout_name(str(clip.get("layout") or base_layout), kind)
        spec = layout_spec.LayoutSpec(
            layout=clip_layout,
            aspect_ratio=str(clip.get("aspect_ratio") or aspect),
            webcam_corner=str(clip.get("webcam_corner") or args.webcam_corner or layout_spec.AUTO_CORNER),
            cam_panel_fraction=float(clip.get("cam_panel_fraction") or args.cam_panel_fraction),
            face_zoom=float(clip.get("face_zoom") or args.face_zoom),
            content_kind=kind,
            captions=captions.OFF if args.no_autoedit else captions.normalise(
                str(clip.get("captions") or clip.get("caption_style") or caption_style)
            ),
            caption_font=str(clip.get("caption_font") or args.caption_font or ""),
            caption_color=str(clip.get("caption_color") or args.caption_color or ""),
            caption_text_color=str(clip.get("caption_text_color") or args.caption_text_color or ""),
            caption_position=str(clip.get("caption_position") or args.caption_position or "auto"),
            cut_pauses=False if (args.no_autoedit or args.no_cuts) else bool(clip.get("cut_pauses", True)),
            punch_ins=False if (args.no_autoedit or args.no_punch_in) else bool(clip.get("punch_ins", True)),
            emoji=False if (args.no_autoedit or args.no_emoji) else bool(clip.get("emoji", True)),
            broll=False,
            logo=bool(brand.logo_path()),
            hook_replay=bool(clip.get("hook_open", args.hook_open)),
            title_on_screen=bool(clip.get("title_on_screen", args.title_on_screen)),
        )
        _apply_quality(spec, str(clip.get("quality") or args.quality))
        spec.validate()

        res = render_mod.render_highlights(
            source_path,
            [clip],
            spec,
            out_dir=str(out_dir),
            name_prefix=f"raw_{idx:02d}",
            language=lang,
            kind=kind,
        )
        if res:
            item = res[0]
            raw_path = item.get("clip_url")
            if raw_path and os.path.isfile(raw_path):
                seo_title = (item.get("seo") or {}).get("title") or item.get("title") or f"clip_{idx:02d}"
                final_name = f"{idx:02d}_{_slug(seo_title)}.mp4"
                final_path = out_dir / final_name
                if final_path.exists():
                    final_path.unlink()
                os.replace(raw_path, final_path)
                item["clip_url"] = str(final_path)
                item["output_path"] = str(final_path)
            rendered_results.append(item)

    manifest = {
        "ok": all(bool(r.get("output_path")) for r in rendered_results),
        "source_path": source_path,
        "out_dir": str(out_dir),
        "count": len(rendered_results),
        "rendered": sum(1 for r in rendered_results if r.get("output_path")),
        "failed": sum(1 for r in rendered_results if not r.get("output_path")),
        "clips": rendered_results,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def _cmd_compile(args: argparse.Namespace) -> Dict[str, Any]:
    config.set_runtime_overrides(processor=args.processor)
    accel.reset_run()

    plan_path = Path(args.plan).expanduser().resolve()
    data = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    raw_segments = data if isinstance(data, list) else (data.get("segments") or data.get("clips") or [])
    if not raw_segments:
        raise ValueError(f"No segments found in {plan_path}")

    default_source = data.get("source_path") or data.get("source") if isinstance(data, dict) else ""
    segments: List[Dict[str, Any]] = []
    for idx, seg in enumerate(raw_segments, 1):
        src = str(seg.get("source_path") or seg.get("source") or default_source or "")
        start = float(seg.get("start_time", seg.get("start", 0.0)))
        end = float(seg.get("end_time", seg.get("end", 0.0)))
        title = str(seg.get("title") or f"Clip {idx}")
        if end <= start:
            continue
        segments.append({
            "source_path": str(Path(src).expanduser().resolve()) if src else "",
            "start_time": start,
            "end_time": end,
            "title": title,
        })

    logo_path = args.logo if args.logo is not None else (data.get("logo") if isinstance(data, dict) else None)
    logo_corner = args.logo_corner or (data.get("logo_corner") if isinstance(data, dict) else None) or brand.DEFAULT_CORNER
    brand.configure(logo_path=logo_path or "", corner=logo_corner)

    quality = (args.quality or "best").strip().lower().rstrip("p")
    out_path = str(Path(args.out).expanduser().resolve())
    result = compilation.render_compilation(
        segments,
        out_path=out_path,
        quality=quality,
        fade_seconds=float(args.fade),
        overlay_titles=not args.no_badges,
        logo_path=logo_path if logo_path is not None else "",
        logo_corner=logo_corner,
    )
    return {"ok": True, **result}


def _cmd_cookies(args: argparse.Namespace) -> Dict[str, Any]:
    action = getattr(args, "cookies_cmd", None) or "status"
    if action == "set":
        src = Path(args.path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Cookies file not found: {args.path}")
        res = yt_access.save_cookie_file(src.read_bytes())
        if not res.get("ok"):
            raise ValueError(res.get("reason") or "Invalid cookies.txt file.")
        return {"ok": True, "cookies": yt_access.status_summary()}
    if action == "clear":
        return {"ok": True, "cookies": yt_access.clear_cookie_file()}
    if action == "mode":
        summary = yt_access.set_cookie_settings(mode=args.mode, browser=args.browser)
        return {"ok": True, "cookies": summary}
    return {"ok": True, "cookies": yt_access.status_summary()}


def _print_cookies(data: Dict[str, Any]) -> None:
    ck = data.get("cookies") or {}
    print(f"Mode: {ck.get('mode', 'auto')}")
    print(f"Config dir: {config.config_dir()}")
    if ck.get("active_file"):
        chk = ck.get("check") or {}
        print(f"Active file: {ck['active_file']}")
        print(f"Valid: {chk.get('ok')} (cookies={chk.get('cookies', 0)}, signed_in={chk.get('signed_in', False)})")
        if chk.get("reason"):
            print(f"Note: {chk['reason']}")
    else:
        print("Active file: none")


# ------------------------------------------------------------------ parser

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="klipo",
        description="Klipo — local-first video clipping CLI for AI agents (no API keys required).",
    )
    parser.add_argument("--version", action="version", version=f"klipo {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check ffmpeg, whisper, OpenCV, YuNet, and GPU acceleration.")
    p_doc.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # prepare
    p_prep = sub.add_parser("prepare", help="Download/load video, transcribe, analyze audio/chat, export chunks + bundle.json.")
    p_prep.add_argument("source", help="Local video path or YouTube URL.")
    p_prep.add_argument("--out", default="klipo_work", help="Working output directory (default: klipo_work).")
    p_prep.add_argument("--kind", default="auto", choices=["auto", *content_kinds.KINDS], help="Content kind hint.")
    p_prep.add_argument("--language", default="auto", help="Spoken language ISO-639-1 code or 'auto'.")
    p_prep.add_argument("--model", default=None, help="Whisper model (tiny, base, small, medium, large-v3).")
    p_prep.add_argument("--device", default=None, choices=["auto", "cpu", "cuda"], help="Whisper device.")
    p_prep.add_argument("--quality", default="720", choices=["360", "480", "720", "1080", "best"], help="YouTube download quality.")
    p_prep.add_argument("--chunk-minutes", type=float, default=20.0, help="Transcript chunk window in minutes (default: 20).")
    p_prep.add_argument("--no-chat", action="store_true", help="Skip YouTube live chat replay fetch.")
    p_prep.add_argument("--cookies", default=None, help="Path to Netscape cookies.txt for yt-dlp.")
    p_prep.add_argument("--cookies-browser", default=None, help="Browser name (or browser:profile) for yt-dlp cookies.")
    p_prep.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # snap
    p_snap = sub.add_parser("snap", help="Snap agent clip timestamps to sentence boundaries, measure audio/visual signals, score & dedupe.")
    p_snap.add_argument("bundle", help="Path to bundle.json from `klipo prepare`.")
    p_snap.add_argument("plan", help="Path to agent-written plan.json.")
    p_snap.add_argument("--out", default=None, help="Output snapped plan JSON path.")
    p_snap.add_argument("--in-place", action="store_true", help="Overwrite the input plan.json.")
    p_snap.add_argument("--no-visual", action="store_true", help="Skip opening blackness/motion visual check.")
    p_snap.add_argument("--no-dedupe", action="store_true", help="Keep overlapping clip candidates.")
    p_snap.add_argument("--min-sec", type=float, default=15.0, help="Minimum target clip duration (seconds).")
    p_snap.add_argument("--max-sec", type=float, default=90.0, help="Maximum target clip duration (seconds).")
    p_snap.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # frames
    p_frames = sub.add_parser("frames", help="Extract resized JPEG keyframes for optional visual verification.")
    p_frames.add_argument("source", help="Source video path or bundle.json.")
    p_frames.add_argument("--plan", required=True, help="Path to plan.json.")
    p_frames.add_argument("--out", default=None, help="Output folder for JPEGs.")
    p_frames.add_argument("--count", type=int, default=4, help="Frames per clip (default: 4).")
    p_frames.add_argument("--size", type=int, default=768, help="Long side in pixels (default: 768).")
    p_frames.add_argument("--only", default=None, help="Comma/range list of 1-based clip indices (e.g. 1,3-4).")
    p_frames.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # render
    p_ren = sub.add_parser("render", help="Cut, reframe (9:16/1:1/4:5), caption, and auto-edit clips from plan.json.")
    p_ren.add_argument("source", help="Source video path or bundle.json.")
    p_ren.add_argument("--plan", required=True, help="Path to plan.json.")
    p_ren.add_argument("--out", default=None, help="Output directory for rendered clips.")
    p_ren.add_argument("--layout", default="auto", choices=["auto", "stacked", "face", "facetrack", "center"], help="Framing layout.")
    p_ren.add_argument("--aspect", default="9:16", choices=["9:16", "1:1", "4:5"], help="Output aspect ratio.")
    p_ren.add_argument("--quality", default="source", choices=["source", "best", "1080p", "1080", "720p", "720"], help="Output resolution preset.")
    p_ren.add_argument("--kind", default="auto", choices=["auto", *content_kinds.KINDS], help="Content kind.")
    p_ren.add_argument("--captions", default=None, choices=["bold", "punch", "clean", "comic", "off"], help="Caption preset.")
    p_ren.add_argument("--caption-font", default=None, help="Override caption font.")
    p_ren.add_argument("--caption-color", default=None, help="Active word hex colour (RRGGBB).")
    p_ren.add_argument("--caption-text-color", default=None, help="Base word hex colour (RRGGBB).")
    p_ren.add_argument("--caption-position", default=None, choices=["auto", "top", "middle", "bottom"], help="Caption vertical position.")
    p_ren.add_argument("--webcam-corner", default=None, choices=["auto", "top-left", "top-right", "bottom-left", "bottom-right"], help="Webcam overlay corner for stacked layout.")
    p_ren.add_argument("--cam-panel-fraction", type=float, default=0.42, help="Webcam panel height fraction (0.15-0.75).")
    p_ren.add_argument("--face-zoom", type=float, default=5.0, help="Webcam crop width multiple of face width (2.0-12.0).")
    p_ren.add_argument("--language", default="auto", help="Spoken language ISO-639-1 code or 'auto'.")
    p_ren.add_argument("--processor", default="auto", choices=["auto", "gpu", "cpu"], help="Encoder processor.")
    p_ren.add_argument("--no-autoedit", action="store_true", help="Disable all auto-edit (captions, cuts, punch-ins, emoji).")
    p_ren.add_argument("--no-cuts", action="store_true", help="Keep pauses (disable jump cuts).")
    p_ren.add_argument("--no-punch-in", action="store_true", help="Disable emphasis zoom punch-ins.")
    p_ren.add_argument("--no-emoji", action="store_true", help="Disable reaction emoji overlays.")
    p_ren.add_argument("--hook-open", action="store_true", help="Add 2.5s cold-open replay of late peak.")
    p_ren.add_argument("--title-on-screen", action="store_true", help="Keep clip title across top of frame.")
    p_ren.add_argument("--logo", default=None, help="Optional PNG/JPEG watermark path.")
    p_ren.add_argument("--logo-corner", default="top-right", choices=list(brand.CORNERS), help="Watermark corner.")
    p_ren.add_argument("--only", default=None, help="Comma/range list of 1-based clip indices (e.g. 1,2).")
    p_ren.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # compile
    p_cmp = sub.add_parser("compile", help="Render an uncropped 16:9 landscape compilation from segments.")
    p_cmp.add_argument("--plan", required=True, help="Path to compile.json (or segments list).")
    p_cmp.add_argument("--out", required=True, help="Output .mp4 path.")
    p_cmp.add_argument("--quality", default="best", choices=["best", "1080p", "1080", "720p", "720"], help="Output 16:9 quality.")
    p_cmp.add_argument("--fade", type=float, default=compilation.DEFAULT_FADE_SECONDS, help="Fade transition seconds.")
    p_cmp.add_argument("--no-badges", action="store_true", help="Disable lower-third chapter title badges.")
    p_cmp.add_argument("--logo", default=None, help="Optional PNG/JPEG watermark path.")
    p_cmp.add_argument("--logo-corner", default="top-right", choices=list(brand.CORNERS), help="Watermark corner.")
    p_cmp.add_argument("--processor", default="auto", choices=["auto", "gpu", "cpu"], help="Encoder processor.")
    p_cmp.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # cookies
    p_ck = sub.add_parser("cookies", help="Manage yt-dlp cookies.txt and YouTube cookie mode.")
    ck_sub = p_ck.add_subparsers(dest="cookies_cmd")
    p_ck_st = ck_sub.add_parser("status", help="Show current cookies.txt and cookie mode status.")
    p_ck_st.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")
    p_ck_set = ck_sub.add_parser("set", help="Copy and validate a Netscape cookies.txt file into Klipo's config dir.")
    p_ck_set.add_argument("path", help="Path to exported cookies.txt file.")
    p_ck_set.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")
    p_ck_clr = ck_sub.add_parser("clear", help="Remove saved cookies.txt from Klipo's config dir.")
    p_ck_clr.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")
    p_ck_mode = ck_sub.add_parser("mode", help="Set cookie mode (auto|file|browser|off) and optional browser.")
    p_ck_mode.add_argument("mode", choices=list(yt_access.MODES))
    p_ck_mode.add_argument("--browser", default=None, help="Browser name or browser:profile.")
    p_ck_mode.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")
    p_ck.add_argument("--json", action="store_true", help="Emit pure JSON on stdout.")

    # ui
    p_ui = sub.add_parser("ui", help="Open local Klipo Studio UI to preview rendered clips, upload to YouTube, and configure OAuth/cookies.")
    p_ui.add_argument("dir", nargs="?", default=".", help="Workspace/output folder to watch (default: current directory).")
    p_ui.add_argument("--port", type=int, default=8765, help="Local HTTP port (default: 8765).")
    p_ui.add_argument("--no-browser", action="store_true", help="Do not automatically open the browser.")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "json", False))

    if args.command == "doctor":
        return _run_json_aware(as_json, lambda: _cmd_doctor(args), _print_doctor)
    if args.command == "prepare":
        return _run_json_aware(as_json, lambda: _cmd_prepare(args))
    if args.command == "snap":
        return _run_json_aware(as_json, lambda: _cmd_snap(args))
    if args.command == "frames":
        return _run_json_aware(as_json, lambda: _cmd_frames(args))
    if args.command == "render":
        return _run_json_aware(as_json, lambda: _cmd_render(args))
    if args.command == "compile":
        return _run_json_aware(as_json, lambda: _cmd_compile(args))
    if args.command == "cookies":
        return _run_json_aware(as_json, lambda: _cmd_cookies(args), _print_cookies)
    if args.command == "ui":
        from .ui.server import serve
        serve(watch_dir=args.dir, port=args.port, open_browser=not args.no_browser)
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
