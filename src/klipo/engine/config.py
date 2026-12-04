"""Runtime configuration for Klipo (env vars + CLI overrides, no UI config files)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

LOCAL_OUTPUT_DIR = os.getenv("KLIPO_OUTPUT_DIR", "output").strip() or "output"
LOCAL_OUTPUT_RESOLUTION = os.getenv("KLIPO_OUTPUT_RESOLUTION", "").strip().lower()

LOCAL_WHISPER_MODEL = os.getenv("KLIPO_WHISPER_MODEL", "small").strip() or "small"
LOCAL_WHISPER_DEVICE = os.getenv("KLIPO_WHISPER_DEVICE", "auto").strip().lower() or "auto"
PROCESSOR = os.getenv("KLIPO_PROCESSOR", "auto").strip().lower() or "auto"

LOCAL_WHISPER_VAD_FILTER = (
    os.getenv("KLIPO_WHISPER_VAD_FILTER", "false").strip().lower() == "true"
)
_vad_params_env = os.getenv("KLIPO_WHISPER_VAD_PARAMETERS", "").strip()
LOCAL_WHISPER_VAD_PARAMETERS = json.loads(_vad_params_env) if _vad_params_env else None

YOUTUBE_COOKIES_MODE = os.getenv("KLIPO_COOKIES_MODE", "auto").strip().lower() or "auto"
YOUTUBE_COOKIES_BROWSER = os.getenv("KLIPO_COOKIES_BROWSER", "").strip()
YOUTUBE_COOKIES_FILE = (
    os.getenv("KLIPO_COOKIES_FILE", "").strip()
    or os.getenv("YTDLP_COOKIES", "").strip()
)


def config_dir() -> Path:
    """User config/cache directory for Klipo (cookies, temporary working files)."""
    custom = os.getenv("KLIPO_CONFIG_DIR", "").strip()
    if custom:
        return Path(custom).expanduser()
    if os.name == "nt":
        base = os.getenv("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "klipo"
    xdg = os.getenv("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "klipo"


def output_root() -> Path:
    return Path(LOCAL_OUTPUT_DIR).expanduser().resolve()


def current_processor() -> str:
    return PROCESSOR


def set_runtime_overrides(
    *,
    whisper_model: Optional[str] = None,
    whisper_device: Optional[str] = None,
    processor: Optional[str] = None,
    output_dir: Optional[str] = None,
    output_resolution: Optional[str] = None,
    cookies_file: Optional[str] = None,
    cookies_browser: Optional[str] = None,
    cookies_mode: Optional[str] = None,
) -> None:
    """Apply CLI flags for the current process without mutating user files."""
    global LOCAL_WHISPER_MODEL, LOCAL_WHISPER_DEVICE, PROCESSOR
    global LOCAL_OUTPUT_DIR, LOCAL_OUTPUT_RESOLUTION
    global YOUTUBE_COOKIES_FILE, YOUTUBE_COOKIES_BROWSER, YOUTUBE_COOKIES_MODE

    if whisper_model:
        LOCAL_WHISPER_MODEL = whisper_model.strip()
    if whisper_device:
        LOCAL_WHISPER_DEVICE = whisper_device.strip().lower()
    if processor:
        PROCESSOR = processor.strip().lower()
    if output_dir:
        LOCAL_OUTPUT_DIR = output_dir.strip()
    if output_resolution is not None:
        LOCAL_OUTPUT_RESOLUTION = output_resolution.strip().lower()
    if cookies_file:
        YOUTUBE_COOKIES_FILE = cookies_file.strip()
        YOUTUBE_COOKIES_MODE = "file"
    if cookies_browser:
        YOUTUBE_COOKIES_BROWSER = cookies_browser.strip()
        YOUTUBE_COOKIES_MODE = "browser"
    if cookies_mode:
        YOUTUBE_COOKIES_MODE = cookies_mode.strip().lower()
