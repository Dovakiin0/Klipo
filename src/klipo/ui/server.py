"""Lightweight local HTTP server for Klipo clip review, YouTube OAuth upload, and cookies setup."""
from __future__ import annotations

import errno
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

from .. import __version__
from ..engine import config, youtube_upload, yt_access

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build"}
_manifest_lock = threading.Lock()

_CLIENT_DISCONNECT_ERRORS = (
    BrokenPipeError,
    ConnectionResetError,
    ConnectionAbortedError,
    TimeoutError,
)
_CLIENT_DISCONNECT_WINERRORS = {10053, 10054, 10038}
_CLIENT_DISCONNECT_ERRNOS = {errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED}


def _is_client_disconnect(exc: Optional[BaseException]) -> bool:
    """Return True when an exception indicates the client closed or aborted the socket."""
    if exc is None:
        return False
    if isinstance(exc, _CLIENT_DISCONNECT_ERRORS):
        return True
    if isinstance(exc, OSError):
        if getattr(exc, "winerror", None) in _CLIENT_DISCONNECT_WINERRORS:
            return True
        if getattr(exc, "errno", None) in _CLIENT_DISCONNECT_ERRNOS:
            return True
    return False


def _read_json(path: Path) -> Optional[Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _write_json_atomic(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _record_youtube_upload(manifest_path: Optional[Path], clip_path: Path, result: Dict[str, Any]) -> None:
    if not manifest_path or not manifest_path.is_file():
        return
    resolved_clip = str(clip_path.resolve())
    with _manifest_lock:
        data = _read_json(manifest_path)
        if not isinstance(data, dict):
            return
        updated = False
        for clip in data.get("clips") or []:
            if not isinstance(clip, dict):
                continue
            cand = clip.get("output_path") or clip.get("clip_url") or ""
            if cand and str(Path(cand).resolve()) == resolved_clip:
                clip["youtube"] = result
                updated = True
                break
        if updated:
            _write_json_atomic(manifest_path, data)


def _iter_run_dirs(roots: List[Path], max_depth: int = 3) -> List[Path]:
    found: List[Path] = []
    seen: set[Path] = set()

    def _walk(folder: Path, depth: int) -> None:
        if depth > max_depth or not folder.is_dir():
            return
        try:
            resolved = folder.resolve()
        except OSError:
            return
        if resolved in seen:
            return
        seen.add(resolved)
        found.append(resolved)
        if depth == max_depth:
            return
        try:
            entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return
        for entry in entries:
            if entry.is_dir() and entry.name not in _SKIP_DIRS and not entry.name.startswith("."):
                _walk(entry, depth + 1)

    for root in roots:
        _walk(root, 0)
    return found


def scan_runs(roots: List[Path]) -> List[Dict[str, Any]]:
    """Discover rendered manifests, active agent workspaces, and standalone output MP4s."""
    dirs = _iter_run_dirs(roots, max_depth=3)
    runs: List[Dict[str, Any]] = []
    seen_clip_paths: set[str] = set()
    claimed_workspaces: set[Path] = set()

    # 1. Rendered runs (manifest.json)
    for d in dirs:
        manifest_file = d / "manifest.json"
        if not manifest_file.is_file():
            continue
        data = _read_json(manifest_file)
        if not isinstance(data, dict) or not isinstance(data.get("clips"), list):
            continue

        # Check if parent folder is the prepare/plan workspace
        parent_bundle = _read_json(d.parent / "bundle.json") if (d.parent / "bundle.json").is_file() else None
        if isinstance(parent_bundle, dict):
            claimed_workspaces.add(d.parent.resolve())
        self_bundle = _read_json(d / "bundle.json") if (d / "bundle.json").is_file() else None
        bundle = self_bundle if isinstance(self_bundle, dict) else parent_bundle

        clips_out: List[Dict[str, Any]] = []
        for idx, raw_clip in enumerate(data.get("clips") or [], 1):
            if not isinstance(raw_clip, dict):
                continue
            cand = raw_clip.get("output_path") or raw_clip.get("clip_url")
            if not cand:
                continue
            clip_file = Path(str(cand))
            if not clip_file.is_absolute():
                clip_file = (d / clip_file).resolve()
            else:
                clip_file = clip_file.resolve()
            if not clip_file.is_file():
                continue

            key = str(clip_file)
            seen_clip_paths.add(key)
            stat = clip_file.stat()
            start = float(raw_clip.get("start_time") or 0.0)
            end = float(raw_clip.get("end_time") or 0.0)
            duration = round(max(0.0, end - start), 2) if end > start else 0.0
            active = youtube_upload.active_for(key)

            clips_out.append({
                "index": idx,
                "key": key,
                "path": key,
                "filename": clip_file.name,
                "manifest_path": str(manifest_file.resolve()),
                "title": str(raw_clip.get("title") or clip_file.stem),
                "score": raw_clip.get("score"),
                "hook_score": raw_clip.get("hook_score"),
                "start_time": start,
                "end_time": end,
                "duration": duration,
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "layout": raw_clip.get("layout") or {},
                "edit": raw_clip.get("edit") or {},
                "scorecard": raw_clip.get("scorecard"),
                "virality_reason": raw_clip.get("virality_reason") or "",
                "seo": raw_clip.get("seo") or {},
                "youtube": raw_clip.get("youtube"),
                "active_upload": active,
            })

        video_meta = (bundle or {}).get("video_meta") or {}
        run_title = str(video_meta.get("title") or "").strip() or (d.parent.name if parent_bundle else d.name)
        mtime = max([manifest_file.stat().st_mtime] + [c["mtime"] for c in clips_out])
        runs.append({
            "id": str(manifest_file.resolve()),
            "title": run_title,
            "stage": "rendered",
            "dir": str(d),
            "manifest_path": str(manifest_file.resolve()),
            "source_path": str(data.get("source_path") or (bundle or {}).get("source_path") or ""),
            "kind": str((bundle or {}).get("kind") or "auto"),
            "mtime": mtime,
            "clips": clips_out,
        })

    # 2. Active in-progress workspaces (bundle.json / plan.json with no manifest yet)
    for d in dirs:
        if d in claimed_workspaces:
            continue
        bundle_file = d / "bundle.json"
        plan_file = d / "plan.json"
        if not bundle_file.is_file() and not plan_file.is_file():
            continue
        bundle = _read_json(bundle_file) if bundle_file.is_file() else None
        plan = _read_json(plan_file) if plan_file.is_file() else None
        video_meta = (bundle or {}).get("video_meta") or {}
        run_title = str(video_meta.get("title") or "").strip() or d.name
        chunk_count = len((bundle or {}).get("chunks") or [])
        plan_clips = (plan or {}).get("clips") or []
        stage = "planned" if plan_clips else "prepared"
        mtime = max(
            bundle_file.stat().st_mtime if bundle_file.is_file() else 0.0,
            plan_file.stat().st_mtime if plan_file.is_file() else 0.0,
        )
        runs.append({
            "id": str(d),
            "title": run_title,
            "stage": stage,
            "dir": str(d),
            "chunk_count": chunk_count,
            "planned_count": len(plan_clips),
            "source_path": str((bundle or {}).get("source_path") or ""),
            "kind": str((plan or {}).get("kind") or (bundle or {}).get("kind") or "auto"),
            "mtime": mtime,
            "clips": [],
        })

    # 3. Standalone rendered MP4s (e.g. 16:9 compilations) not in any manifest or source/
    standalone_clips: List[Dict[str, Any]] = []
    for d in dirs:
        if d.name.lower() in ("source", "frames"):
            continue
        try:
            mp4s = sorted(d.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            continue
        for mp4 in mp4s:
            resolved = str(mp4.resolve())
            if resolved in seen_clip_paths or mp4.name.endswith(".cut.mp4") or ".edit." in mp4.name:
                continue
            stat = mp4.stat()
            standalone_clips.append({
                "index": len(standalone_clips) + 1,
                "key": resolved,
                "path": resolved,
                "filename": mp4.name,
                "manifest_path": None,
                "title": mp4.stem.replace("_", " "),
                "score": None,
                "hook_score": None,
                "start_time": 0.0,
                "end_time": 0.0,
                "duration": 0.0,
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "layout": {},
                "edit": {},
                "scorecard": None,
                "virality_reason": "",
                "seo": {"title": mp4.stem.replace("_", " ")},
                "youtube": None,
                "active_upload": youtube_upload.active_for(resolved),
            })

    if standalone_clips:
        runs.append({
            "id": "standalone-mp4s",
            "title": "Standalone Videos & Compilations",
            "stage": "rendered",
            "dir": str(roots[0]) if roots else "",
            "mtime": max(c["mtime"] for c in standalone_clips),
            "clips": standalone_clips,
        })

    runs.sort(key=lambda r: float(r.get("mtime") or 0.0), reverse=True)
    return runs


class KlipoUIState:
    """Thread-safe shared state for watched folders and server port."""

    def __init__(self, roots: List[Path], port: int = 8765) -> None:
        self.lock = threading.RLock()
        self.roots: List[Path] = []
        self.port = port
        for r in roots:
            self.add_root(str(r))

    def add_root(self, raw_path: str) -> Path:
        p = Path(raw_path).expanduser().resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"Directory does not exist: {raw_path}")
        with self.lock:
            if p not in self.roots:
                self.roots.append(p)
        return p

    def remove_root(self, raw_path: str) -> None:
        p = Path(raw_path).expanduser().resolve()
        with self.lock:
            if len(self.roots) <= 1:
                raise ValueError("Keep at least one watched folder.")
            self.roots = [r for r in self.roots if r != p]

    def list_roots(self) -> List[Path]:
        with self.lock:
            return list(self.roots)

    def is_allowed_path(self, target: Path) -> bool:
        try:
            resolved = target.resolve()
        except OSError:
            return False
        for root in self.list_roots():
            try:
                resolved.relative_to(root)
                return True
            except ValueError:
                continue
        return False


def _reveal_in_os(path: Path) -> None:
    resolved = str(path.resolve())
    if os.name == "nt":
        subprocess.Popen(["explorer", f"/select,{resolved}"])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", resolved])
    else:
        subprocess.Popen(["xdg-open", str(path.resolve().parent)])


def _callback_html(ok: bool, message: str) -> bytes:
    title = "YouTube Connected" if ok else "Connection Failed"
    accent = "#22c55e" if ok else "#ef4444"
    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>{title} — Klipo</title>
<style>
  body {{ margin: 0; font-family: system-ui, -apple-system, sans-serif; background: #0d0f12; color: #f4f4f6;
         display: grid; place-items: center; min-height: 100vh; }}
  .box {{ max-width: 420px; padding: 28px; border-radius: 14px; background: #161920; border: 1px solid #262b36; }}
  h1 {{ margin: 0 0 10px; font-size: 1.2rem; color: {accent}; }}
  p {{ margin: 0 0 18px; color: #b5bcc9; line-height: 1.5; font-size: 0.95rem; }}
  button {{ background: #262b36; color: #f4f4f6; border: 1px solid #353c4a; border-radius: 8px;
            padding: 8px 14px; cursor: pointer; font-size: 0.9rem; }}
</style></head>
<body><div class="box">
  <h1>{title}</h1>
  <p>{message}</p>
  <button onclick="window.close()">Close Tab</button>
</div>
<script>
  try {{ if (window.opener) window.opener.postMessage({{ type: "klipo-youtube-auth", ok: {str(ok).lower()} }}, "*"); }} catch (e) {{}}
  {"setTimeout(() => window.close(), 1200);" if ok else ""}
</script></body></html>"""
    return body.encode("utf-8")


def make_handler(state: KlipoUIState):
    def _prepare_upload_item(item: Dict[str, Any]) -> Tuple[Path, Optional[Path], Dict[str, Any]]:
        raw_path = str(item.get("path") or "").strip()
        if not raw_path:
            raise ValueError("Missing clip path.")
        clip_path = Path(raw_path).expanduser().resolve()
        if not state.is_allowed_path(clip_path) or not clip_path.is_file():
            raise FileNotFoundError("Clip file not found inside watched folders.")

        raw_manifest = item.get("manifest_path")
        manifest_path = Path(str(raw_manifest)).expanduser().resolve() if raw_manifest else None
        if manifest_path and not state.is_allowed_path(manifest_path):
            manifest_path = None

        meta = youtube_upload.build_metadata(
            title=str(item.get("title") or ""),
            description=str(item.get("description") or ""),
            tags=item.get("tags") or [],
            privacy=str(item.get("privacy") or "private"),
            publish_at=item.get("publish_at") or None,
            made_for_kids=bool(item.get("made_for_kids", False)),
            category=str(item.get("category") or "22"),
        )
        return clip_path, manifest_path, meta

    class KlipoHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # keep console clean

        def handle_one_request(self) -> None:
            try:
                super().handle_one_request()
            except OSError as exc:
                if _is_client_disconnect(exc):
                    self.close_connection = True
                    return
                raise

        def _send_bytes(self, status: int, content_type: str, data: bytes,
                        extra_headers: Optional[Dict[str, str]] = None) -> None:
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                if extra_headers:
                    for k, v in extra_headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
            except OSError as exc:
                if _is_client_disconnect(exc):
                    self.close_connection = True
                    return
                raise

        def _send_json(self, status: int, payload: Any) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, "application/json; charset=utf-8", raw)

        def _read_json_body(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            if length > 16 * 1024 * 1024:
                raise ValueError("Request body too large.")
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object.")
            return data

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                html_file = _STATIC_DIR / "index.html"
                if not html_file.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "UI assets missing."})
                    return
                self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html_file.read_bytes())
                return

            if path in ("/logo.png", "/favicon.ico"):
                candidates = [
                    Path(__file__).resolve().parent.parent / "assets" / "klipo.png",
                    Path(__file__).resolve().parent.parent.parent.parent / "klipo.png",
                ]
                logo_file = next((p for p in candidates if p.is_file()), None)
                if not logo_file:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Logo missing."})
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    "image/png",
                    logo_file.read_bytes(),
                    extra_headers={"Cache-Control": "public, max-age=3600"},
                )
                return

            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/runs":
                roots = state.list_roots()
                runs = scan_runs(roots)
                self._send_json(HTTPStatus.OK, {
                    "ok": True,
                    "roots": [str(r) for r in roots],
                    "runs": runs,
                })
                return

            if path == "/api/video":
                qs = parse_qs(parsed.query)
                raw_target = unquote((qs.get("path") or [""])[0])
                if not raw_target:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Missing path."})
                    return
                file_path = Path(raw_target).expanduser()
                if not state.is_allowed_path(file_path) or not file_path.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Video not found."})
                    return
                self._stream_video(file_path)
                return

            if path == "/api/settings":
                self._send_json(HTTPStatus.OK, {
                    "ok": True,
                    "version": __version__,
                    "config_dir": str(config.config_dir()),
                    "cookies": yt_access.status_summary(),
                    "youtube": youtube_upload.status(),
                })
                return

            if path == "/api/youtube":
                self._send_json(HTTPStatus.OK, {"ok": True, **youtube_upload.status()})
                return

            if path == "/api/youtube/callback":
                qs = parse_qs(parsed.query)
                cb_state = (qs.get("state") or [""])[0]
                code = (qs.get("code") or [""])[0]
                err = (qs.get("error") or [""])[0]
                problem = youtube_upload.finish_connect(cb_state, code, err)
                if problem:
                    self._send_bytes(HTTPStatus.BAD_REQUEST, "text/html; charset=utf-8",
                                     _callback_html(False, problem))
                else:
                    self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8",
                                     _callback_html(True, "Your YouTube channel is connected. Returning to Klipo."))
                return

            if path.startswith("/api/youtube/upload/"):
                uid = path.rsplit("/", 1)[-1].strip()
                st = youtube_upload.upload_status(uid)
                if not st:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Upload job not found."})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True, **st})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown route: {path}"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                body = self._read_json_body()
            except Exception as e:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)})
                return

            if path == "/api/roots":
                action = str(body.get("action") or "add").lower()
                raw_dir = str(body.get("path") or "").strip()
                try:
                    if action == "remove":
                        state.remove_root(raw_dir)
                    else:
                        state.add_root(raw_dir)
                    roots = state.list_roots()
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "roots": [str(r) for r in roots],
                        "runs": scan_runs(roots),
                    })
                except Exception as e:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)})
                return

            if path == "/api/reveal":
                raw_target = str(body.get("path") or "").strip()
                target = Path(raw_target).expanduser()
                if not raw_target or not state.is_allowed_path(target) or not target.exists():
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "File not found."})
                    return
                _reveal_in_os(target)
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/settings/cookies":
                try:
                    if "content" in body:
                        raw_text = str(body.get("content") or "")
                        if not raw_text.strip():
                            raise ValueError("Uploaded cookies.txt file is empty.")
                        res = yt_access.save_cookie_file(raw_text.encode("utf-8"))
                        if not res.get("ok"):
                            raise ValueError(res.get("reason") or "Invalid cookies.txt file.")
                        self._send_json(HTTPStatus.OK, {
                            "ok": True,
                            "cookies": yt_access.status_summary(),
                        })
                        return
                    summary = yt_access.set_cookie_settings(
                        mode=body.get("mode"),
                        browser=body.get("browser"),
                        file_path=body.get("file_path"),
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "cookies": summary})
                except Exception as e:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)})
                return

            if path == "/api/youtube/client":
                try:
                    st = youtube_upload.set_client(str(body.get("client") or ""))
                    self._send_json(HTTPStatus.OK, {"ok": True, **st})
                except Exception as e:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)})
                return

            if path == "/api/youtube/connect":
                redirect = f"http://127.0.0.1:{state.port}/api/youtube/callback"
                try:
                    auth_url = youtube_upload.begin_connect(redirect)
                    if body.get("open_browser", True):
                        threading.Thread(target=lambda: webbrowser.open(auth_url), daemon=True).start()
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "auth_url": auth_url,
                        "status": youtube_upload.status(),
                    })
                except Exception as e:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)})
                return

            if path == "/api/youtube/disconnect":
                st = youtube_upload.disconnect()
                self._send_json(HTTPStatus.OK, {"ok": True, **st})
                return

            if path == "/api/youtube/upload":
                try:
                    clip_path, manifest_path, meta = _prepare_upload_item(body)
                    key = str(clip_path)
                    uid = youtube_upload.start_upload(
                        key,
                        clip_path,
                        meta,
                        on_done=lambda res, mp=manifest_path, cp=clip_path: _record_youtube_upload(mp, cp, res),
                    )
                    self._send_json(HTTPStatus.OK, {
                        "ok": True,
                        "uid": uid,
                        "upload": youtube_upload.upload_status(uid),
                    })
                except Exception as e:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(e)})
                return

            if path == "/api/youtube/upload-batch":
                raw_items = body.get("items")
                if not isinstance(raw_items, list) or not raw_items:
                    self._send_json(HTTPStatus.BAD_REQUEST, {
                        "ok": False,
                        "error": "Provide a non-empty list of clips to upload.",
                    })
                    return
                if not youtube_upload.status().get("connected"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {
                        "ok": False,
                        "error": "YouTube isn't connected. Connect it in Settings.",
                    })
                    return

                prepared: List[Tuple[Path, Optional[Path], Dict[str, Any]]] = []
                errors: List[Dict[str, Any]] = []
                for idx, item in enumerate(raw_items, 1):
                    if not isinstance(item, dict):
                        errors.append({"index": idx, "title": "", "path": "", "error": "Invalid clip payload."})
                        continue
                    try:
                        prepared.append(_prepare_upload_item(item))
                    except Exception as e:
                        errors.append({
                            "index": idx,
                            "title": str(item.get("title") or f"Clip {idx}"),
                            "path": str(item.get("path") or ""),
                            "error": str(e),
                        })

                if errors:
                    first = errors[0]
                    self._send_json(HTTPStatus.BAD_REQUEST, {
                        "ok": False,
                        "error": f"{first['title']}: {first['error']}",
                        "errors": errors,
                    })
                    return

                started: List[Dict[str, Any]] = []
                for clip_path, manifest_path, meta in prepared:
                    key = str(clip_path)
                    uid = youtube_upload.start_upload(
                        key,
                        clip_path,
                        meta,
                        on_done=lambda res, mp=manifest_path, cp=clip_path: _record_youtube_upload(mp, cp, res),
                    )
                    started.append({
                        "key": key,
                        "uid": uid,
                        "upload": youtube_upload.upload_status(uid),
                    })
                self._send_json(HTTPStatus.OK, {
                    "ok": True,
                    "queued": len(started),
                    "items": started,
                })
                return

            if path == "/api/youtube/cancel-queue":
                cancelled = youtube_upload.cancel_queued()
                self._send_json(HTTPStatus.OK, {"ok": True, "cancelled": cancelled})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown route: {path}"})

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/api/settings/cookies":
                summary = yt_access.clear_cookie_file()
                self._send_json(HTTPStatus.OK, {"ok": True, "cookies": summary})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": f"Unknown route: {parsed.path}"})

        def _stream_video(self, file_path: Path) -> None:
            size = file_path.stat().st_size
            ctype, _ = mimetypes.guess_type(str(file_path))
            ctype = ctype or "video/mp4"
            range_header = self.headers.get("Range")

            start, end = 0, size - 1
            status = HTTPStatus.OK
            if range_header:
                m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
                if m:
                    s_raw, e_raw = m.groups()
                    if s_raw:
                        start = int(s_raw)
                        end = int(e_raw) if e_raw else size - 1
                    elif e_raw:
                        suffix = int(e_raw)
                        start = max(0, size - suffix)
                        end = size - 1
                    if start >= size or end < start:
                        self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    end = min(end, size - 1)
                    status = HTTPStatus.PARTIAL_CONTENT

            length = max(0, end - start + 1)
            chunk_size = 256 * 1024
            try:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(length))
                if status == HTTPStatus.PARTIAL_CONTENT:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()

                with open(file_path, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        buf = f.read(min(chunk_size, remaining))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        remaining -= len(buf)
            except OSError as exc:
                if _is_client_disconnect(exc):
                    self.close_connection = True
                    return
                raise

    return KlipoHandler


class _KlipoHTTPServer(ThreadingHTTPServer):
    """Threaded local HTTP server that silently ignores benign client disconnects."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        _, exc, _ = sys.exc_info()
        if _is_client_disconnect(exc):
            return
        super().handle_error(request, client_address)


def create_server(roots: List[Path], port: int = 8765) -> Tuple[ThreadingHTTPServer, KlipoUIState]:
    """Create a bound `ThreadingHTTPServer` on `127.0.0.1` (falling back to nearby ports if busy)."""
    state = KlipoUIState(roots, port=port)
    handler = make_handler(state)
    last_err: Optional[OSError] = None
    for candidate in ([port] + list(range(port + 1, port + 20))) if port else [0]:
        try:
            httpd = _KlipoHTTPServer(("127.0.0.1", candidate), handler)
            state.port = int(httpd.server_address[1])
            return httpd, state
        except OSError as e:
            last_err = e
    raise RuntimeError(f"Could not bind local UI server near port {port}: {last_err}")


def serve(watch_dir: str = ".", port: int = 8765, open_browser: bool = True) -> None:
    """Start the local Klipo review & YouTube upload studio server."""
    root = Path(watch_dir).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Directory does not exist: {watch_dir}")
    httpd, state = create_server([root], port=port)
    url = f"http://127.0.0.1:{state.port}/"
    print(f"[klipo/ui] watching {root}", flush=True)
    print(f"[klipo/ui] studio running at {url} (Ctrl+C to stop)", flush=True)
    if open_browser:
        threading.Timer(0.35, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[klipo/ui] stopped", flush=True)
    finally:
        httpd.server_close()
