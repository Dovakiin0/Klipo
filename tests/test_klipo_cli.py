"""Unit and end-to-end CLI smoke tests for Klipo."""
from __future__ import annotations

import errno
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import klipo

from klipo.engine import (
    boundaries,
    captions,
    chunking,
    config,
    faces,
    layout_spec,
    youtube_upload,
    yt_access,
)
from klipo.engine.bundled import asset_dir
from klipo.ui.server import _is_client_disconnect, create_server

ROOT = Path(__file__).resolve().parent.parent


def _run_klipo(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "klipo.cli", *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        check=False,
    )


def _make_synthetic_video(path: Path, duration: float = 6.0) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=24:duration={duration}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def test_bundled_assets_exist() -> None:
    assert faces.model_path() is not None
    assert faces.model_path().is_file()
    fonts = asset_dir("fonts")
    emoji = asset_dir("emoji")
    playbook = asset_dir("playbook")
    assert fonts is not None and any(fonts.glob("*.ttf"))
    assert emoji is not None and any(emoji.glob("*.png"))
    assert playbook is not None and (playbook / "short-form-algorithms.md").is_file()


def test_plugin_manifests_and_skill_frontmatter() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", klipo.__version__)

    root_manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    assert root_manifest.get("logo") == "klipo.png"
    assert (ROOT / "klipo.png").is_file()
    assert (ROOT / "src" / "klipo" / "assets" / "klipo.png").is_file()

    for rel in ("plugin.json", ".claude-plugin/plugin.json", ".codex-plugin/plugin.json"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        data = json.loads(text)
        assert data["name"] == "klipo"
        assert data.get("version") == klipo.__version__
        assert "api key" not in text.lower()

    bump = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "bump_version.py"), "--dry-run", "patch"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert f"{klipo.__version__} ->" in bump.stdout

    skill_text = (ROOT / "skills" / "klipo" / "SKILL.md").read_text(encoding="utf-8")
    assert skill_text.startswith("---")
    assert "name: klipo" in skill_text
    assert "description:" in skill_text
    assert "api key" not in skill_text.lower()

    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "api key" not in readme_text.lower()
    assert "klipo.png" in readme_text

    pyproject_text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "api key" not in pyproject_text.lower()


def test_chunking_boundaries_captions_and_layout_spec() -> None:
    transcript = {
        "duration": 1500.0,
        "segments": [
            {"start": 10.0, "end": 14.0, "text": "Wait, what just happened right there?"},
            {"start": 14.2, "end": 19.0, "text": "Nobody expected that ending at all."},
            {"start": 1220.0, "end": 1225.0, "text": "Here is the second half moment."},
        ],
    }
    chunks = chunking.chunk_transcript(transcript, chunk_seconds=1200.0, overlap_seconds=60.0)
    assert len(chunks) == 2
    txt = chunking.build_transcript_text(chunks[0])
    assert "[10.0s] Wait, what just happened right there?" in txt

    proposals = chunking.normalize_clips(
        [{"start": 10.2, "end": 18.8, "title": "Surprise ending", "score": 85}],
        duration=1500.0,
    )
    assert len(proposals) == 1
    snapped = boundaries.refine(proposals, transcript, clip_seconds=[5.0, 90.0])
    assert len(snapped) == 1
    assert snapped[0]["start_time"] <= 10.2

    spec = layout_spec.parse_layout_prompt("make 3 clips, square, with clean captions", use_llm=False)
    assert spec.aspect_ratio == "1:1"
    assert spec.captions == "clean"
    assert spec.num_clips == 3

    ass = captions.build_ass(
        [{"start": 0.0, "end": 0.5, "word": "Hello"}, {"start": 0.5, "end": 1.0, "word": "world"}],
        "bold",
        1080,
        1920,
        0.5,
    )
    assert "[Events]" in ass and "Dialogue:" in ass


def test_cli_doctor_json_pure_stdout() -> None:
    res = _run_klipo("doctor", "--json")
    assert res.returncode == 0, res.stderr
    data = json.loads(res.stdout)
    assert data["ok"] is True
    assert data["ffmpeg"]["ok"] is True
    assert data["ffprobe"]["ok"] is True
    assert data["yunet"]["ok"] is True


def test_cli_frames_render_and_compile_smoke(tmp_path: Path) -> None:
    src = tmp_path / "sample.mp4"
    _make_synthetic_video(src, duration=6.0)

    plan_path = tmp_path / "plan.json"
    plan_path.write_text(
        json.dumps({
            "kind": "other",
            "clips": [
                {"start": 0.5, "end": 4.5, "title": "Synthetic Test Moment", "score": 82}
            ],
        }),
        encoding="utf-8",
    )

    # 1. Frames extraction
    frames_dir = tmp_path / "frames"
    f_res = _run_klipo("frames", str(src), "--plan", str(plan_path), "--out", str(frames_dir), "--count", "2", "--json")
    assert f_res.returncode == 0, f_res.stderr
    f_data = json.loads(f_res.stdout)
    assert f_data["ok"] is True
    assert len(f_data["clips"][0]["frames"]) == 2
    for fr in f_data["clips"][0]["frames"]:
        assert Path(fr["path"]).is_file()

    # 2. Render 9:16 short (center crop, no autoedit to avoid whisper download in smoke test)
    shorts_dir = tmp_path / "shorts"
    r_res = _run_klipo(
        "render", str(src),
        "--plan", str(plan_path),
        "--out", str(shorts_dir),
        "--layout", "center",
        "--aspect", "9:16",
        "--quality", "720p",
        "--no-autoedit",
        "--json",
    )
    assert r_res.returncode == 0, r_res.stderr
    r_data = json.loads(r_res.stdout)
    assert r_data["ok"] is True
    assert r_data["rendered"] == 1
    out_mp4 = Path(r_data["clips"][0]["output_path"])
    assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
    assert (shorts_dir / "manifest.json").is_file()

    # 3. Compile 16:9 compilation
    comp_plan = tmp_path / "compile.json"
    comp_plan.write_text(
        json.dumps({
            "source_path": str(src),
            "segments": [
                {"start": 0.2, "end": 2.5, "title": "Part One"},
                {"start": 2.8, "end": 5.2, "title": "Part Two"},
            ],
        }),
        encoding="utf-8",
    )
    comp_out = tmp_path / "compilation.mp4"
    c_res = _run_klipo("compile", "--plan", str(comp_plan), "--out", str(comp_out), "--quality", "720", "--json")
    assert c_res.returncode == 0, c_res.stderr
    c_data = json.loads(c_res.stdout)
    assert c_data["ok"] is True
    assert comp_out.is_file() and comp_out.stat().st_size > 1000
    assert len(c_data["chapters"]) == 2


def test_persistent_settings_and_cookies(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg_dir = tmp_path / "klipo_cfg"
    monkeypatch.setenv("KLIPO_CONFIG_DIR", str(cfg_dir))

    config.save_settings({"FOO": "bar"})
    assert config.load_settings()["FOO"] == "bar"

    netscape = "\n".join([
        "# Netscape HTTP Cookie File",
        ".youtube.com\tTRUE\t/\tTRUE\t2147483647\tSID\tfake_sid_value",
        ".youtube.com\tTRUE\t/\tFALSE\t2147483647\tPREF\tf4=4000000",
    ]).encode("utf-8")

    saved = yt_access.save_cookie_file(netscape)
    assert saved["ok"] is True
    assert saved["signed_in"] is True
    assert saved["cookies"] == 2
    assert (cfg_dir / "cookies.txt").is_file()

    cleared = yt_access.clear_cookie_file()
    assert not (cfg_dir / "cookies.txt").exists()
    assert cleared["mode"] == "auto"


def test_youtube_client_parser_and_metadata_validation() -> None:
    desktop_json = json.dumps({
        "installed": {
            "client_id": "123456.apps.googleusercontent.com",
            "client_secret": "secret-xyz",
        }
    })
    parsed = youtube_upload.parse_client(desktop_json)
    assert parsed["id"] == "123456.apps.googleusercontent.com"

    web_json = json.dumps({
        "web": {
            "client_id": "123456.apps.googleusercontent.com",
            "client_secret": "secret-xyz",
        }
    })
    with pytest.raises(ValueError, match="Desktop app"):
        youtube_upload.parse_client(web_json)

    meta = youtube_upload.build_metadata(
        title="Great Clutch Moment",
        description="Plain description",
        tags="gaming, clutch",
        privacy="private",
        publish_at=None,
        made_for_kids=False,
        category="20",
    )
    assert meta["snippet"]["title"] == "Great Clutch Moment"
    assert meta["status"]["privacyStatus"] == "private"

    with pytest.raises(ValueError, match="< or >"):
        youtube_upload.build_metadata("Bad <Title>", "", [], "private", None, False, "22")


def test_klipo_ui_server_runs_and_range_streaming(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KLIPO_CONFIG_DIR", str(tmp_path / "klipo_cfg"))
    work = tmp_path / "run_one"
    shorts = work / "shorts"
    shorts.mkdir(parents=True)
    clip_file = shorts / "01_test_clip.mp4"
    _make_synthetic_video(clip_file, duration=2.0)

    (work / "bundle.json").write_text(
        json.dumps({"source_path": str(clip_file), "video_meta": {"title": "Demo Stream"}, "chunks": []}),
        encoding="utf-8",
    )
    (shorts / "manifest.json").write_text(
        json.dumps({
            "source_path": str(clip_file),
            "clips": [{
                "title": "Test Clip",
                "output_path": str(clip_file),
                "start_time": 0.0,
                "end_time": 2.0,
                "score": 90,
                "seo": {"title": "Test Clip Title", "tags": ["demo"]},
            }],
        }),
        encoding="utf-8",
    )

    httpd, state = create_server([tmp_path], port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{state.port}"
    try:
        html = urllib.request.urlopen(f"{base}/").read().decode("utf-8")
        assert "Klipo" in html and "/logo.png" in html
        assert "Upload All to YouTube" in html and "/api/youtube/upload-batch" in html

        with urllib.request.urlopen(f"{base}/logo.png") as logo_resp:
            assert logo_resp.status == 200
            assert logo_resp.headers.get("Content-Type") == "image/png"
            assert logo_resp.read(8).startswith(b"\x89PNG\r\n\x1a\n")

        runs_data = json.loads(urllib.request.urlopen(f"{base}/api/runs").read().decode("utf-8"))
        assert runs_data["ok"] is True
        assert len(runs_data["runs"]) == 1
        assert runs_data["runs"][0]["title"] == "Demo Stream"
        assert len(runs_data["runs"][0]["clips"]) == 1

        settings_data = json.loads(urllib.request.urlopen(f"{base}/api/settings").read().decode("utf-8"))
        assert settings_data["ok"] is True
        assert settings_data["version"] == klipo.__version__
        assert "cookies" in settings_data and "youtube" in settings_data

        req = urllib.request.Request(
            f"{base}/api/video?path={urllib.request.quote(str(clip_file))}",
            headers={"Range": "bytes=0-99"},
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 206
            assert resp.headers.get("Accept-Ranges") == "bytes"
            assert resp.headers.get("Content-Range", "").startswith("bytes 0-99/")
            assert len(resp.read()) == 100

        # Batch upload validation & queue cancel checks
        assert youtube_upload.cancel_queued() == 0

        def _post(route: str, payload: dict) -> tuple[int, dict]:
            r = urllib.request.Request(
                f"{base}{route}",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(r) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as err:
                return err.code, json.loads(err.read().decode("utf-8"))

        code, empty_resp = _post("/api/youtube/upload-batch", {"items": []})
        assert code == 400 and empty_resp["ok"] is False

        code, disconn_resp = _post(
            "/api/youtube/upload-batch",
            {"items": [{"path": str(clip_file), "title": "Test Clip"}]},
        )
        assert code == 400 and "connect" in disconn_resp["error"].lower()

        code, cancel_resp = _post("/api/youtube/cancel-queue", {})
        assert code == 200 and cancel_resp == {"ok": True, "cancelled": 0}
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_ui_server_ignores_client_disconnects(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _is_client_disconnect(ConnectionAbortedError("aborted")) is True
    assert _is_client_disconnect(ConnectionResetError("reset")) is True
    assert _is_client_disconnect(BrokenPipeError("broken")) is True
    assert _is_client_disconnect(TimeoutError("timed out")) is True
    assert _is_client_disconnect(OSError(errno.ECONNABORTED, "aborted")) is True
    assert _is_client_disconnect(ValueError("boom")) is False
    assert _is_client_disconnect(OSError(errno.ENOENT, "missing")) is False

    httpd, state = create_server([tmp_path], port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        try:
            raise ConnectionAbortedError(10053, "An established connection was aborted")
        except ConnectionAbortedError:
            httpd.handle_error(None, ("127.0.0.1", 12345))
        assert capsys.readouterr().err == ""

        sock = socket.create_connection(("127.0.0.1", state.port), timeout=5)
        try:
            sock.sendall(b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            buf = b""
            while b'{"ok": true}' not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
            assert b"200 OK" in buf
            linger_fmt = "HH" if os.name == "nt" else "ii"
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack(linger_fmt, 1, 0))
            except OSError:
                pass
        finally:
            sock.close()

        time.sleep(0.1)
        health = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{state.port}/api/health").read().decode("utf-8"))
        assert health == {"ok": True}
    finally:
        httpd.shutdown()
        httpd.server_close()

    captured = capsys.readouterr()
    assert "Traceback" not in captured.err
    assert "ConnectionAbortedError" not in captured.err

