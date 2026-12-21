"""A small M3U/M3U8 reader for tests that read back a set list the app wrote.

The app writes M3U8 files (Prepare) but never reads one, so this lives with the tests.
"""

from __future__ import annotations

from pathlib import Path


def parse_m3u(playlist_path: str) -> list[tuple[str, str | None, str | None]]:
    """Return (path, title, artist) per entry of a UTF-8 M3U8 file."""
    lines = Path(playlist_path).read_text(encoding="utf-8").splitlines()
    entries: list[tuple[str, str | None, str | None]] = []
    title: str | None = None
    artist: str | None = None
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#EXTM3U"):
            continue
        if line.upper().startswith("#EXTINF:"):
            display = line.split(",", 1)[1].strip() if "," in line else ""
            title, artist = display or None, None
            if " - " in display:
                artist_text, title_text = display.split(" - ", 1)
                artist, title = artist_text.strip() or None, title_text.strip() or None
            continue
        if line.startswith("#"):
            continue
        entries.append((line, title, artist))
        title = artist = None
    return entries
