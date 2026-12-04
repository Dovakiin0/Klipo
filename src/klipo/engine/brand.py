"""Optional channel watermark / logo overlay configuration for Klipo."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
DEFAULT_CORNER = "top-right"

SIZE = 0.16
OPACITY = 0.85

_logo_override: Optional[Path] = None
_corner_override: str = DEFAULT_CORNER


def configure(logo_path: Optional[str] = None, corner: Optional[str] = None) -> None:
    """Set the active logo file and corner for the current render."""
    global _logo_override, _corner_override
    if logo_path:
        p = Path(logo_path).expanduser().resolve()
        _logo_override = p if p.is_file() and p.stat().st_size > 0 else None
    elif logo_path == "":
        _logo_override = None

    if corner:
        c = corner.strip().lower()
        _corner_override = c if c in CORNERS else DEFAULT_CORNER


def logo_path() -> Optional[Path]:
    if _logo_override and _logo_override.is_file() and _logo_override.stat().st_size > 0:
        return _logo_override
    return None


def corner() -> str:
    return _corner_override if _corner_override in CORNERS else DEFAULT_CORNER
