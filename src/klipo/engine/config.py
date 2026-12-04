"""Runtime & persistent configuration for Klipo (env vars + settings.json + CLI overrides)."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Dict, Optional

_settings_lock = threading.RLock()
_runtime_overrides: Dict[str, str] = {}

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


def config_dir() -> Path:
    """User config/cache directory for Klipo (settings, cookies, YouTube OAuth)."""
    custom = os.getenv("KLIPO_CONFIG_DIR", "").strip()
    if custom:
        return Path(custom).expanduser()
    if os.name == "nt":
        base = os.getenv("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "klipo"
    xdg = os.getenv("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".config")
    return base / "klipo"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def load_settings() -> Dict[str, str]:
    """Read persistent user settings from `config_dir() / 'settings.json'`."""
    path = settings_path()
    with _settings_lock:
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}
    if not isinstance(raw, dict):
        return {}
    return {str(k): str(v) for k, v in raw.items() if v is not None}


def save_settings(values: Dict[str, str]) -> Path:
    """Merge `values` into `settings.json` atomically (empty string clears a key)."""
    path = settings_path()
    with _settings_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        current = load_settings()
        for k, v in values.items():
            key = str(k)
            val = "" if v is None else str(v)
            if val == "":
                current.pop(key, None)
            else:
                current[key] = val
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    return path


def get_setting(key: str, default: str = "", *env_aliases: str) -> str:
    """Precedence: runtime CLI override -> env vars -> settings.json -> default."""
    if key in _runtime_overrides and _runtime_overrides[key] != "":
        return _runtime_overrides[key]
    for env_name in (key, *env_aliases):
        val = os.getenv(env_name, "").strip()
        if val:
            return val
    saved = load_settings().get(key, "").strip()
    if saved:
        return saved
    return default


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
        _runtime_overrides["YOUTUBE_COOKIES_FILE"] = cookies_file.strip()
        _runtime_overrides["YOUTUBE_COOKIES_MODE"] = "file"
    if cookies_browser:
        _runtime_overrides["YOUTUBE_COOKIES_BROWSER"] = cookies_browser.strip()
        _runtime_overrides["YOUTUBE_COOKIES_MODE"] = "browser"
    if cookies_mode:
        _runtime_overrides["YOUTUBE_COOKIES_MODE"] = cookies_mode.strip().lower()
