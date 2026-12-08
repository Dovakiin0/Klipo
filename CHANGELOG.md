# Changelog

All notable changes to Klipo are documented in this file.

## [0.2.0] - 2026-12-04

### Added
- **Klipo Studio UI (`klipo ui`):** Local 3-zone screening studio for watching rendered shorts and 16:9 compilations inline (HTTP `Range` streaming), editing metadata, and uploading directly to YouTube.
- **YouTube OAuth & Resumable Upload:** Desktop App PKCE OAuth 2.0 sign-in, single-clip and bulk ("Upload All") sequential 8 MiB chunked resumable YouTube Data API v3 uploader with optional staggered scheduling, queue cancellation, and `manifest.json` persistence.
- **Persistent `cookies.txt` Management (`klipo cookies`):** Global per-user `settings.json` + validated `cookies.txt` storage in `%APPDATA%\klipo\` (or `~/.config/klipo/`), configurable via CLI or Settings drawer.
- **Brand Identity & Versioning:** Bundled `klipo.png` logo across the Antigravity plugin, wheel assets, UI header/favicon, and README; single-source dynamic versioning in `src/klipo/__init__.py` with `scripts/bump_version.py`.

## [0.1.0] - 2026-12-04

### Added
- Initial extraction of the local deterministic media engine (`yt-dlp`, `faster-whisper`, audio/chat signals, boundary snapping, YuNet/Haar face & webcam tracking, word-level ASS captions, pause jump-cuts, punch-ins, emoji overlays, cold-open hook replays, and 16:9 compilations).
- JSON-first CLI (`doctor`, `prepare`, `snap`, `frames`, `render`, `compile`).
- Cross-agent `SKILL.md` runbook, references, and plugin manifests (`plugin.json`, `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`).
