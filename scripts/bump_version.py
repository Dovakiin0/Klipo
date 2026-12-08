"""Bump Klipo SemVer across src/klipo/__init__.py and all plugin manifests."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT_FILE = ROOT / "src" / "klipo" / "__init__.py"
MANIFESTS = (
    ROOT / "plugin.json",
    ROOT / ".claude-plugin" / "plugin.json",
    ROOT / ".codex-plugin" / "plugin.json",
)
SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
INIT_VERSION_RE = re.compile(r'(__version__\s*=\s*")([^"]+)(")')


def read_current_version() -> str:
    text = INIT_FILE.read_text(encoding="utf-8")
    m = INIT_VERSION_RE.search(text)
    if not m:
        raise RuntimeError(f"Could not find __version__ in {INIT_FILE}")
    return m.group(2)


def compute_next_version(current: str, target: str) -> str:
    if SEMVER_RE.fullmatch(target):
        return target
    m = SEMVER_RE.fullmatch(current)
    if not m:
        raise ValueError(f"Current version {current!r} is not X.Y.Z")
    major, minor, patch = map(int, m.groups())
    if target == "patch":
        return f"{major}.{minor}.{patch + 1}"
    if target == "minor":
        return f"{major}.{minor + 1}.0"
    if target == "major":
        return f"{major + 1}.0.0"
    raise ValueError(f"Expected patch, minor, major, or X.Y.Z; got {target!r}")


def apply_version(new_version: str, dry_run: bool = False) -> None:
    init_text = INIT_FILE.read_text(encoding="utf-8")
    updated_init = INIT_VERSION_RE.sub(rf'\g<1>{new_version}\g<3>', init_text, count=1)
    if not dry_run:
        INIT_FILE.write_text(updated_init, encoding="utf-8")

    for manifest in MANIFESTS:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["version"] = new_version
        if not dry_run:
            manifest.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Bump Klipo SemVer in lockstep across package and plugin manifests.")
    parser.add_argument("target", help="patch | minor | major | X.Y.Z")
    parser.add_argument("--dry-run", action="store_true", help="Print next version without modifying files.")
    args = parser.parse_args()

    current = read_current_version()
    nxt = compute_next_version(current, args.target.strip())
    apply_version(nxt, dry_run=args.dry_run)
    action = "would bump" if args.dry_run else "bumped"
    print(f"Klipo {action}: {current} -> {nxt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
