"""Locate assets packaged inside the `klipo` distribution."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional


def asset_dir(name: str) -> Optional[Path]:
    """Return `assets/<name>` from the installed package or repo root, or None."""
    candidates = [
        Path(__file__).resolve().parent.parent / "assets" / name,
        Path(__file__).resolve().parent.parent.parent.parent / "assets" / name,
    ]
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        candidates.insert(0, Path(bundle) / "assets" / name)
    for path in candidates:
        if path.is_dir():
            return path
    return None
