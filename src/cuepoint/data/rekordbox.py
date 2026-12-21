#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Rekordbox XML parsing utilities.

This module provides data access functions for parsing Rekordbox XML export files.
It extracts track information and playlist definitions from the XML structure.

Key Functions:
    parse_rekordbox(): Main parser that extracts tracks and playlists from XML
    extract_artists_from_title(): Extracts artist names from title when artist
        field is empty

Data Classes:
    RBTrack: Represents a single track from Rekordbox with track_id, title, and artists

Example:
    >>> from cuepoint.data.rekordbox import parse_rekordbox
    >>> tracks, playlists = parse_rekordbox("collection.xml")
    >>> print(f"Found {len(tracks)} tracks and {len(playlists)} playlists")
    >>> for track_id, track in tracks.items():
    ...     print(f"{track.title} by {track.artists}")
"""

import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple
from urllib.parse import unquote

import os

from cuepoint.data.rekordbox_marks import dot_decimal, read_track_marks  # noqa: E402
from cuepoint.exceptions.cuepoint_exceptions import ValidationError  # noqa: E402
from cuepoint.models.compat import track_from_rbtrack  # noqa: E402
from cuepoint.models.library_track import LibraryTrack  # noqa: E402
from cuepoint.models.rekordbox_playlist import (  # noqa: E402
    KIND_FOLDER,
    KIND_PLAYLIST,
    RekordboxPlaylist,
    build_path,
)
from cuepoint.models.playlist import Playlist  # noqa: E402
from cuepoint.models.track import Track  # noqa: E402
from cuepoint.models.track_marks import ReadMarks  # noqa: E402
from cuepoint.utils.errors import error_xml_parsing  # noqa: E402
from cuepoint.utils.quoting import quoted

_logger = logging.getLogger(__name__)

# Design 4.70: Cap XML file size to mitigate DoS (entity expansion, huge files).
#
# One limit per kind of reader (PYTHON-1H). A reader that builds the whole tree
# (``parse_rekordbox`` and the other CLI readers) uses five to seven times the
# file in memory, so it keeps the small limit. The readers the desktop app uses
# stream: they keep nothing that grows with the file, so they take the library
# limit, which is only a fast "this is the wrong file" guard that also bounds the
# import's time (about twelve minutes) and the library's size (about 1 GB of
# database per GB of XML).
MAX_XML_SIZE_BYTES = 100 * 1024 * 1024  # 100 MiB
MAX_LIBRARY_XML_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB

#: The error code of a file over its reader's limit. It is in
#: ``reporting.expected``: a file that is too big is the user's to fix, not a bug.
XML_TOO_LARGE_CODE = "LIBRARY_XML_TOO_LARGE"


class XmlTooLargeError(ValidationError, ValueError):
    """A Rekordbox XML larger than the reader that was asked to read it will take.

    Still a ``ValueError``, so a caller that caught the old refusal (the CLI)
    behaves as before. A :class:`ValidationError` with its own code, so the
    import, refresh and export keep that code and the user is shown the message,
    which says what to check and carries neither the path nor a byte count.
    """

    def __init__(self, message: str, size_bytes: int = 0, limit_bytes: int = 0) -> None:
        super().__init__(
            message,
            error_code=XML_TOO_LARGE_CODE,
            context={"size_bytes": size_bytes, "limit_bytes": limit_bytes},
        )
        self.size_bytes = size_bytes
        self.limit_bytes = limit_bytes

    def __reduce__(self):
        # The base class's own state is not what this constructor takes, so a
        # pickle or deepcopy would call it with the wrong arguments.
        return (type(self), (self.message, self.size_bytes, self.limit_bytes))


def _size_phrase(size: int, *, limit: bool = False) -> str:
    """A size a person reads: "2.6 GB", "250 MB". Decimal units, as the OS shows.

    A limit is rounded down to a whole unit ("4 GB" for 4 GiB), so a file over
    it never reads as the same size as the limit it is over.
    """
    if size >= 10**9:
        if limit:
            return f"{size // 10**9} GB"
        tenths = round(size / 10**9 * 10)
        whole, part = divmod(tenths, 10)
        return f"{whole}.{part} GB" if part else f"{whole} GB"
    megabytes = size // 10**6 if limit else round(size / 10**6)
    return f"{megabytes} MB"


def _refuse_if_too_large(xml_path: str, limit: int) -> None:
    """Raise :class:`XmlTooLargeError` when the file is over ``limit`` bytes.

    The one place every reader's size check goes through, so they cannot drift
    on what they say. The limit is passed in, read from this module when the
    check runs.
    """
    size = os.path.getsize(xml_path)
    if size > limit:
        if limit == MAX_XML_SIZE_BYTES:
            raise XmlTooLargeError(
                f"This file is {_size_phrase(size)}, larger than the "
                f"{limit // (1024 * 1024)} MB the command line reads. "
                "Import it in the CuePoint app instead.",
                size_bytes=size,
                limit_bytes=limit,
            )
        raise XmlTooLargeError(
            f"This file is {_size_phrase(size)}, larger than the "
            f"{_size_phrase(limit, limit=True)} CuePoint can read. "
            "Check that it is your Rekordbox collection export "
            "(File > Export Collection in xml format).",
            size_bytes=size,
            limit_bytes=limit,
        )


# Report progress every N tracks during streaming parse (and on first track)
_PARSE_PROGRESS_INTERVAL = 100


def playlist_path_for_display(path: str) -> str:
    """Return path with ROOT/ or ROOT prefix stripped for display and filenames.

    Use for CSV filenames, UI labels, etc., so we show "Untitled Playlist" not
    "ROOT/Untitled Playlist" or "ROOTUntitled Playlist".
    """
    if not path:
        return path
    p = path.strip()
    if p.upper() == "ROOT":
        return ""
    if p.upper().startswith("ROOT/"):
        return p[5:].lstrip()
    if p.upper().startswith("ROOT"):
        return p[4:].lstrip()
    return p


@dataclass
class RBTrack:
    """Rekordbox track data structure.

    Represents a single track extracted from a Rekordbox XML export file.

    Attributes:
        track_id: Unique track ID from Rekordbox (string format).
        title: Track title (may contain prefixes like [F], [3]).
        artists: Artist string (may be empty if artist info is in title).
    """

    track_id: str
    title: str
    artists: str


def parse_rekordbox(xml_path: str) -> Dict[str, Playlist]:
    """
    Parse Rekordbox XML export file and extract playlists with tracks.

    Rekordbox XML structure:
    - COLLECTION: Contains all tracks
    - PLAYLISTS: Contains playlist definitions
    - Each playlist (NODE with Type="1") contains TRACK references

    Args:
        xml_path: Path to Rekordbox XML export file

    Returns:
        Dictionary mapping playlist name -> Playlist object.
        Each Playlist contains Track objects (converted from RBTrack).

    Raises:
        FileNotFoundError: If XML file doesn't exist
        ET.ParseError: If XML parsing fails

    Example:
        >>> playlists = parse_rekordbox("collection.xml")
        >>> print(f"Found {len(playlists)} playlists")
        >>> for name, playlist in playlists.items():
        ...     print(f"{name}: {playlist.get_track_count()} tracks")
    """
    # Check if file exists first
    import os

    if not os.path.exists(xml_path):
        raise FileNotFoundError(f"XML file not found: {quoted(xml_path)}")

    # Design 4.70: Limit XML file size (safe parsing)
    _refuse_if_too_large(xml_path, MAX_XML_SIZE_BYTES)

    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except ET.ParseError as e:
        # Try to get line number from error if available
        line_number = None
        if hasattr(e, "position"):
            # ElementTree ParseError position is (line, column)
            if isinstance(e.position, tuple) and len(e.position) > 0:
                line_number = e.position[0]
        elif hasattr(e, "lineno"):
            line_number = e.lineno

        # Create comprehensive error message and raise a custom exception
        # We'll format it but need to preserve the original error
        formatted_msg = error_xml_parsing(xml_path, e, line_number)
        # Create a new exception with formatted message but preserve original
        formatted_error = ET.ParseError(formatted_msg)
        formatted_error.__cause__ = e
        raise formatted_error from e
    except Exception as e:
        # Handle any other parsing-related exceptions
        if isinstance(e, (FileNotFoundError, ET.ParseError)):
            raise
        # For other exceptions, provide generic error
        formatted_msg = error_xml_parsing(xml_path, e, None)
        new_error = Exception(formatted_msg)
        new_error.__cause__ = e
        raise new_error from e

    # First, parse all tracks into RBTrack objects (for XML parsing)
    tracks_by_id: Dict[str, RBTrack] = {}
    playlist_data: Dict[str, List[str]] = {}  # Temporary: playlist name -> track IDs

    # Design 5.15, 5.44: Skip malformed track entries, log and continue (audit trail)
    collection = root.find(".//COLLECTION")
    if collection is not None:
        for t in collection.findall("TRACK"):
            tid = (t.get("TrackID") or t.get("ID") or t.get("Key") or "").strip()
            title = (t.get("Name") or t.get("Title") or "").strip()
            artists = (t.get("Artist") or t.get("Artists") or "").strip()
            if not tid:
                _logger.debug(
                    "[reliability] Skipping TRACK with missing TrackID in %s", xml_path
                )
                continue
            if not title:
                _logger.debug(
                    "[reliability] Skipping TRACK id=%s (missing title) in %s",
                    tid,
                    xml_path,
                )
                continue
            tracks_by_id[tid] = RBTrack(track_id=tid, title=title, artists=artists)

    # Parse playlist definitions (playlist name -> list of track IDs)
    playlists_root = root.find(".//PLAYLISTS")
    if playlists_root is not None:
        for node in playlists_root.findall(".//NODE"):
            typ = (node.get("Type") or node.get("type") or "").strip()
            if typ == "1":  # playlist
                pname = node.get("Name") or node.get("name") or "Unnamed Playlist"
                track_ids: List[str] = []
                for tr in node.findall("./TRACK"):
                    ref = tr.get("Key") or tr.get("TrackID") or tr.get("ID")
                    if ref:
                        track_ids.append(ref)
                # Always add playlist, even if empty (empty playlists are valid)
                playlist_data[pname] = track_ids

    # Convert to Playlist objects with Track objects
    playlists: Dict[str, Playlist] = {}
    for playlist_name, track_ids in playlist_data.items():
        # Convert RBTrack objects to Track objects and create Playlist
        tracks: List[Track] = []
        for idx, track_id in enumerate(track_ids, start=1):
            rbtrack = tracks_by_id.get(track_id)
            if rbtrack:
                # Convert RBTrack to Track
                track = track_from_rbtrack(rbtrack)
                # Set position in playlist
                track.position = idx
                tracks.append(track)

        # Create Playlist object
        playlist = Playlist(name=playlist_name, tracks=tracks)
        playlists[playlist_name] = playlist

    return playlists


# Tree node: dict with "type" ("folder"|"playlist"), "name", "path"; folder has "children", playlist has "track_count"
def parse_playlist_tree(
    xml_path: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Playlist]]:
    """Parse Rekordbox XML preserving folder/playlist hierarchy.

    NODE Type="0" = folder, Type="1" = playlist. Folders contain NODE children;
    playlists contain TRACK references. Returns tree roots and path-keyed playlists.

    Args:
        xml_path: Path to Rekordbox XML export file.

    Returns:
        (tree_roots, playlists_by_path). tree_roots is a list of node dicts;
        each node has "type" ("folder"|"playlist"), "name", "path"; folders have
        "children", playlists have "track_count". playlists_by_path maps full path
        (e.g. "Folder/SubFolder/Playlist Name") to Playlist. Root-level playlists
        have path = name (no slash).
    """
    if not os.path.exists(xml_path):
        raise FileNotFoundError(f"XML file not found: {quoted(xml_path)}")
    _refuse_if_too_large(xml_path, MAX_XML_SIZE_BYTES)
    tree = ET.parse(xml_path)
    root = tree.getroot()
    tracks_by_id: Dict[str, RBTrack] = {}
    collection = root.find(".//COLLECTION")
    if collection is not None:
        for t in collection.findall("TRACK"):
            tid = (t.get("TrackID") or t.get("ID") or t.get("Key") or "").strip()
            title = (t.get("Name") or t.get("Title") or "").strip()
            artists = (t.get("Artist") or t.get("Artists") or "").strip()
            if not tid or not title:
                continue
            tracks_by_id[tid] = RBTrack(track_id=tid, title=title, artists=artists)

    playlists_by_path: Dict[str, Playlist] = {}

    def _parse_nodes(parent_elem: ET.Element, path_prefix: str) -> List[Dict[str, Any]]:
        nodes: List[Dict[str, Any]] = []
        for node_elem in parent_elem.findall("NODE"):
            name = (node_elem.get("Name") or node_elem.get("name") or "Unnamed").strip()
            typ = (node_elem.get("Type") or node_elem.get("type") or "0").strip()
            full_path = f"{path_prefix}/{name}".lstrip("/") if path_prefix else name
            if typ == "1":
                track_refs = [
                    (tr.get("Key") or tr.get("TrackID") or tr.get("ID") or "").strip()
                    for tr in node_elem.findall("TRACK")
                ]
                track_ids = [r for r in track_refs if r]
                tracks = []
                for idx, track_id in enumerate(track_ids, start=1):
                    rbtrack = tracks_by_id.get(track_id)
                    if rbtrack:
                        track = track_from_rbtrack(rbtrack)
                        track.position = idx
                        tracks.append(track)
                pl = Playlist(name=name, tracks=tracks)
                playlists_by_path[full_path] = pl
                nodes.append(
                    {
                        "type": "playlist",
                        "name": name,
                        "path": full_path,
                        "track_count": len(track_ids),
                    }
                )
            else:
                children = _parse_nodes(node_elem, full_path)
                nodes.append(
                    {
                        "type": "folder",
                        "name": name,
                        "path": full_path,
                        "children": children,
                    }
                )
        return nodes

    playlists_root = root.find(".//PLAYLISTS")
    tree_roots: List[Dict[str, Any]] = []
    if playlists_root is not None:
        tree_roots = _parse_nodes(playlists_root, "")
    return (tree_roots, playlists_by_path)


def resolve_playlist_key(
    playlist_name: str, playlists_by_path: Dict[str, Playlist]
) -> Optional[str]:
    """Resolve a user-provided playlist name to the path key used in playlists_by_path.

    Accepts full path (e.g. ROOT/My Playlist), short name (My Playlist), or
    path without ROOT prefix. Returns the key to use for lookup, or None if not found.

    Args:
        playlist_name: Name or path provided by user/CLI.
        playlists_by_path: Dict from parse_playlist_tree (path -> Playlist).

    Returns:
        The key to use in playlists_by_path, or None.
    """
    if not playlist_name or not playlists_by_path:
        return None
    if playlist_name in playlists_by_path:
        return playlist_name
    path_without_root = playlist_name.strip()
    if path_without_root.upper().startswith("ROOT/"):
        path_without_root = path_without_root[5:].lstrip()
    elif path_without_root.upper().startswith("ROOT"):
        path_without_root = path_without_root[4:].lstrip()
    if path_without_root and path_without_root in playlists_by_path:
        return path_without_root
    if path_without_root:
        canonical = f"ROOT/{path_without_root}"
        if canonical in playlists_by_path:
            return canonical
    name_only = (
        path_without_root
        if path_without_root
        else (
            playlist_name.split("/")[-1].strip()
            if "/" in playlist_name
            else playlist_name
        )
    )
    for path, pl in playlists_by_path.items():
        if pl.name == playlist_name or pl.name == name_only:
            return path
    return None


def extract_artists_from_title(title: str) -> Optional[Tuple[str, str]]:
    """Extract artist names from title if title follows "Artists - Title" format.

    Some Rekordbox tracks have artist information embedded in the title field
    instead of the artist field. This function attempts to extract it by
    parsing common title formats.

    Args:
        title: Title string that may contain artist information. May include
            prefixes like [F], [3], or numeric prefixes that are stripped.

    Returns:
        Tuple of (artists, cleaned_title) if extraction successful, None otherwise.
        The cleaned_title has artist info, feat. clauses, and parentheses removed.

    Example:
        >>> extract_artists_from_title("John Smith - Never Sleep Again")
        ('John Smith', 'Never Sleep Again')
        >>> extract_artists_from_title("[F] Artist - Track (feat. Other)")
        ('Artist', 'Track')
        >>> extract_artists_from_title("Just a Title")
        None
    """
    if not title:
        return None
    t = title.strip()
    t = re.sub(r"^\s*(?:[\[(]?\d+[\])\.]?|\(F\))\s*[-–—:\s]\s*", "", t, flags=re.I)
    parts = re.split(r"\s*[-–—:]\s*", t, maxsplit=1)
    if len(parts) != 2:
        return None
    artists, rest = parts[0].strip(), parts[1].strip()
    rest = re.sub(r"\s*\((?:feat\.?|ft\.?|featuring)\s+[^\)]*\)", " ", rest, flags=re.I)
    rest = re.sub(r"\s*\[(?:feat\.?|ft\.?|featuring)\s+[^\]]*\]", " ", rest, flags=re.I)
    rest = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", rest)
    rest = re.sub(r"\s{2,}", " ", rest).strip()
    return (artists, rest) if (artists and rest) else None


def read_playlist_index(xml_path: str) -> Tuple[Dict[str, int], List[str]]:
    """Return a mapping of playlist names to track counts, plus duplicates.

    This is a lightweight helper for preflight validation. It only reads
    playlist nodes and track references, without expanding full track data.

    Returns:
        (playlist_counts, duplicate_names)

    Raises:
        XmlTooLargeError: If the file exceeds :data:`MAX_XML_SIZE_BYTES`; this
            builds the whole tree.
    """
    _refuse_if_too_large(xml_path, MAX_XML_SIZE_BYTES)
    tree = ET.parse(xml_path)
    root = tree.getroot()

    playlist_counts: Dict[str, int] = {}
    duplicate_names: List[str] = []

    playlists_root = root.find(".//PLAYLISTS")
    if playlists_root is None:
        return playlist_counts, duplicate_names

    for node in playlists_root.findall(".//NODE"):
        typ = (node.get("Type") or node.get("type") or "").strip()
        if typ != "1":
            continue
        name = node.get("Name") or node.get("name") or "Unnamed Playlist"
        track_count = len(node.findall("./TRACK"))
        if name in playlist_counts and name not in duplicate_names:
            duplicate_names.append(name)
        playlist_counts[name] = track_count

    return playlist_counts, duplicate_names


def get_track_locations(xml_path: str) -> Dict[str, str]:
    """Return mapping of track_id to local file path from Rekordbox XML Location attribute.

    Rekordbox stores paths as file://localhost/D:/Music/track.mp3 (URL-encoded).
    Tracks without a Location attribute are omitted.

    Decoding is :func:`location_to_path`; this function adds what a *local*
    lookup needs on top of it — separators in the host platform's form, and
    ``resolve()`` against the real filesystem — because its job is finding a
    file on this machine to write tags to, not storing a portable value.

    It used to decode inline, and cut the result at the first ``?`` or ``#`` to
    "strip a query string or fragment". Rekordbox writes neither, and both are
    ordinary characters in a track name: in one real 3,880-track collection,
    seven files (``Is This A Dream?``, ``f#m - Open Air``, ``C's Movement #1``)
    lost their extension that way and could not be found at all.

    Args:
        xml_path: Path to Rekordbox XML export file.

    Returns:
        Dict mapping track_id (str) to local filesystem path (str).

    Raises:
        FileNotFoundError: If xml_path does not exist.
        XmlTooLargeError: If xml_path exceeds MAX_XML_SIZE_BYTES.
        ET.ParseError: If XML parsing fails.
    """
    if not os.path.exists(xml_path):
        raise FileNotFoundError(f"XML file not found: {quoted(xml_path)}")
    _refuse_if_too_large(xml_path, MAX_XML_SIZE_BYTES)
    tree = ET.parse(xml_path)
    root = tree.getroot()
    collection = root.find(".//COLLECTION")
    if collection is None:
        return {}
    result: Dict[str, str] = {}
    for elem in collection.findall("TRACK"):
        tid = (elem.get("TrackID") or elem.get("ID") or elem.get("Key") or "").strip()
        location = (elem.get("Location") or "").strip()
        if not tid or not location:
            continue
        location = location_to_path(location)
        if not location:
            continue
        # On Windows, normalize so DriveLetter:\ is consistent (e.g. S:/ or /S:/ -> S:\)
        normalized = location.replace("/", os.sep)
        normalized = os.path.normpath(normalized)
        path = Path(normalized)
        try:
            result[tid] = str(path.resolve())
        except (OSError, RuntimeError):
            result[tid] = str(path)
    return result


def inspect_rekordbox_xml(xml_path: str) -> Dict[str, object]:
    """Inspect XML structure for preflight integrity checks.

    Raises:
        XmlTooLargeError: If the file exceeds :data:`MAX_XML_SIZE_BYTES`; this
            builds the whole tree.
    """
    _refuse_if_too_large(xml_path, MAX_XML_SIZE_BYTES)
    tree = ET.parse(xml_path)
    root = tree.getroot()
    root_tag = root.tag if root is not None else ""

    playlists_root = root.find(".//PLAYLISTS")
    has_playlists = playlists_root is not None
    playlist_nodes = (
        playlists_root.findall(".//NODE") if playlists_root is not None else []
    )

    playlist_names: List[str] = []
    playlist_name_duplicates: List[str] = []
    playlist_name_empty: List[str] = []
    playlist_track_counts: Dict[str, int] = {}

    for node in playlist_nodes:
        typ = (node.get("Type") or node.get("type") or "").strip()
        if typ != "1":
            continue
        name = node.get("Name") or node.get("name") or ""
        if not name.strip():
            playlist_name_empty.append(name)
        if name in playlist_names and name not in playlist_name_duplicates:
            playlist_name_duplicates.append(name)
        playlist_names.append(name)
        playlist_track_counts[name] = len(node.findall("./TRACK"))

    collection = root.find(".//COLLECTION")
    track_nodes = collection.findall("TRACK") if collection is not None else []
    has_tracks = len(track_nodes) > 0
    tracks_missing_title = 0
    tracks_missing_artist = 0
    for track in track_nodes:
        title = track.get("Name") or track.get("Title") or ""
        artist = track.get("Artist") or track.get("Artists") or ""
        if not title.strip():
            tracks_missing_title += 1
        if not artist.strip():
            tracks_missing_artist += 1

    return {
        "root_tag": root_tag,
        "has_playlists": has_playlists,
        "has_tracks": has_tracks,
        "playlist_names": playlist_names,
        "playlist_duplicates": playlist_name_duplicates,
        "playlist_empty_names": playlist_name_empty,
        "playlist_track_counts": playlist_track_counts,
        "tracks_missing_title": tracks_missing_title,
        "tracks_missing_artist": tracks_missing_artist,
    }


def get_playlist_track_ids(xml_path: str, playlist_name: str) -> List[str]:
    """Return list of track IDs in playlist order for the given playlist.

    playlist_name can be the playlist's full path (e.g. "ROOT/Folder/Playlist Name")
    or, when there are no folders, the playlist name. Path is the unique key from
    parse_playlist_tree.

    Args:
        xml_path: Path to Rekordbox XML export file.
        playlist_name: Playlist name or full path (path when using tree/keyed by path).

    Returns:
        List of track_id strings in the same order as in the playlist.

    Raises:
        FileNotFoundError: If XML file does not exist.
        ValueError: If XML is too large or playlist not found.
        ET.ParseError: If XML parsing fails.
    """
    _, playlists_by_path = parse_playlist_tree(xml_path)
    if playlist_name in playlists_by_path:
        return [
            t.track_id for t in playlists_by_path[playlist_name].tracks if t.track_id
        ]
    # Try path without ROOT prefix (with or without slash; some callers pass "ROOTUntitled" or "ROOT/Untitled")
    path_without_root = playlist_name.strip()
    if path_without_root.upper().startswith("ROOT/"):
        path_without_root = path_without_root[5:].lstrip()
    elif path_without_root.upper().startswith("ROOT"):
        path_without_root = path_without_root[4:].lstrip()
    if path_without_root and path_without_root in playlists_by_path:
        return [
            t.track_id
            for t in playlists_by_path[path_without_root].tracks
            if t.track_id
        ]
    # Try canonical path with slash (ROOT/Name) when input had no slash (e.g. from CSV filename)
    if path_without_root:
        canonical = f"ROOT/{path_without_root}"
        if canonical in playlists_by_path:
            return [
                t.track_id for t in playlists_by_path[canonical].tracks if t.track_id
            ]
    # Fallback: resolve by playlist name (last path segment or exact name)
    name_only = (
        path_without_root
        if path_without_root
        else (
            playlist_name.split("/")[-1].strip()
            if "/" in playlist_name
            else playlist_name
        )
    )
    for path, pl in playlists_by_path.items():
        if pl.name == playlist_name or pl.name == name_only:
            return [t.track_id for t in pl.tracks if t.track_id]
    raise ValueError(f"Playlist not found: {playlist_name!r}")


# Camelot code -> Rekordbox Classic (inverse of _camelot_key in matcher)
_CAMELOT_TO_CLASSIC: Dict[str, str] = {
    "1A": "Abm",
    "1B": "B",
    "2A": "Ebm",
    "2B": "F#",
    "3A": "Bbm",
    "3B": "Db",
    "4A": "Fm",
    "4B": "Ab",
    "5A": "Cm",
    "5B": "Eb",
    "6A": "Gm",
    "6B": "Bb",
    "7A": "Dm",
    "7B": "F",
    "8A": "Am",
    "8B": "C",
    "9A": "Em",
    "9B": "G",
    "10A": "Bm",
    "10B": "D",
    "11A": "F#m",
    "11B": "A",
    "12A": "C#m",
    "12B": "E",
}


def is_readable(path: Path) -> bool:
    """Return True if a file can be read."""
    try:
        with path.open("rb"):
            return True
    except OSError:
        return False


def is_writable(path: Path) -> bool:
    """Return True if a directory can be written to."""
    try:
        test_file = path / ".cuepoint_write_test"
        with test_file.open("w", encoding="utf-8") as handle:
            handle.write("ok")
        test_file.unlink()
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Library import (Phase 3 / LIBRARY-02)
#
# The library mirrors what Rekordbox holds, so it captures every field DEC-034
# chose and keeps rows a matcher would discard. inCrate's five-field
# `parse_collection()` retired with inCrate (DISCOVER-12); this is the one
# COLLECTION parser, and it shares this module's attribute-name variants.
# ---------------------------------------------------------------------------

# Rekordbox writes Location as a file URL whose host part is empty or
# "localhost", e.g. file://localhost/Users/stu/track.mp3.
_FILE_URL_HOST = re.compile(r"^file://(?P<host>[^/]*)", re.IGNORECASE)

# Hosts that mean "this machine". Any other host is a network location and is
# part of the path: ``file://server/share/a.mp3`` is ``//server/share/a.mp3``.
_LOCAL_HOSTS = frozenset({"", "localhost"})

# A drive letter written where the host belongs ("file://D:/Music/a.mp3").
_DRIVE_AS_HOST = re.compile(r"^[A-Za-z]:$")

# "/D:/Music/x.mp3" -> "D:/Music/x.mp3". Matched on the path rather than on
# os.name: the database is a single file a user may copy between machines, so a
# Windows export has to decode the same way when it is read on a Mac.
_LEADING_DRIVE_LETTER = re.compile(r"^/([A-Za-z]:)")

# Rekordbox stores a star rating as stars x 51, so a five-star track is 255.
# Storing the raw value would put a nonsense number in front of the user and
# break every comparison; the conversion happens here, once, at the boundary.
_RATING_STARS = {0: 0, 51: 1, 102: 2, 153: 3, 204: 4, 255: 5}

# The same table read the other way, for the export that has to write one
# (EXPORT-01). Derived rather than typed twice, so the two directions cannot
# disagree — which is the whole reason a round-trip test can be trusted.
_STARS_RATING = {stars: raw for raw, stars in _RATING_STARS.items()}

# Highest BPM accepted, matching LibraryTrack's own validation. A value outside
# it is dropped rather than raised, so one corrupt row cannot fail an import of
# fifty thousand.
_MAX_BPM = 300.0


def location_to_path(location: Optional[str]) -> str:
    """Return the local file path a Rekordbox ``Location`` attribute refers to.

    Deliberately different from :func:`get_track_locations` in three ways, each
    of which matters for a stored library rather than a one-shot lookup:

    - **The filesystem is never consulted.** No ``resolve()``, no existence
      check. DEC-037 leaves missing-file detection to Phase 7, and resolving
      would rewrite paths against whichever machine happened to run the import.
    - **The result does not depend on the host platform.** ``os.sep`` and
      ``os.name`` play no part, so a Windows export decodes identically on a
      Mac — the database is one file a user may copy or restore anywhere.
    - **A network host is kept** (HARDEN-06). ``file://server/share/a.mp3`` is
      ``//server/share/a.mp3``, with forward slashes on every platform as the
      drive-letter form has: Windows opens that spelling, and
      :func:`~cuepoint.models.library_track.normalize_path` folds it with the
      ``\\\\server\\share`` spelling. Rekordbox's own ``file://localhost//server/share``
      already arrives with its slashes and needs nothing more.
    - **Nothing is truncated at ``?`` or ``#``.** Those are ordinary characters
      in a track name ("Is This A Dream?", "C's Movement #1", "f#m"), and a real
      collection has them; cutting there silently loses the extension.

    Percent-decoding happens **exactly once**. Decoding until the string stops
    changing looks tempting and is wrong: a real export contains
    ``...A%25C3%25BCra%252C...``, whose file on disk is genuinely named
    ``A%C3%BCra%2C`` — a downloader wrote encoded text into the filename and
    Rekordbox then encoded the ``%`` signs correctly. Decoding twice yields
    ``Aura,`` and a path that does not exist.

    Returns an empty string when there is no usable location, which
    :func:`~cuepoint.models.library_track.normalize_path` turns into a value
    that matches nothing.
    """
    if not location:
        return ""

    text = str(location).strip()
    if not text:
        return ""

    found = _FILE_URL_HOST.match(text)
    if found is None:
        text = unquote(text)
        return _LEADING_DRIVE_LETTER.sub(r"\1", text, count=1)

    host = unquote(found.group("host"))
    rest = unquote(text[found.end() :])
    if _DRIVE_AS_HOST.match(host):
        text = f"{host}{rest}"
    elif host.lower() in _LOCAL_HOSTS:
        text = rest
    else:
        # A machine name: it leads the path, as a UNC path's does.
        text = f"//{host}{rest}"
    return _LEADING_DRIVE_LETTER.sub(r"\1", text, count=1)


_MAX_SQLITE_INT = 2**63 - 1


def _optional_text(value: Optional[str]) -> Optional[str]:
    """Return trimmed text, or None when the attribute is absent or blank.

    Rekordbox writes every attribute on every track and leaves the unused ones
    empty — in a real export 3,794 of 3,880 tracks carry ``Remixer=""``. Storing
    those as empty strings would make "no remixer" and "a remixer whose name is
    blank" the same value, and push empty strings through every later filter.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_int(value: Optional[str]) -> Optional[int]:
    """Parse an integer attribute, returning None for anything unparseable.

    Tolerant on purpose: an import of a whole collection must not fail because
    one track has ``BitRate=""``. A decimal form ("320.0") is accepted because
    exports have been seen to write one.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        number = int(text)
    except ValueError:
        try:
            number = int(float(text))
        except (ValueError, OverflowError):
            return None
    # SQLite stores an INTEGER in 64 bits; a larger one would fail the import.
    return number if -_MAX_SQLITE_INT <= number <= _MAX_SQLITE_INT else None


def _measured_int(value: Optional[str]) -> Optional[int]:
    """Parse a quantity whose zero means "not known", returning None for it.

    Year, duration and bitrate are quantities a track cannot actually have zero
    of, and Rekordbox writes 0 when it has no value — 136 tracks with
    ``Year="0"`` and 259 with ``BitRate="0"`` in a real 3,880-track export.
    Storing those zeroes would sort unanalyzed tracks as the oldest and the
    worst-quality in Phase 4, which is DEC-034's "a missing rating is not a zero
    rating" applied to the other direction of the same mistake.

    Play count and rating deliberately do **not** use this: zero plays and zero
    stars are real answers.
    """
    parsed = _optional_int(value)
    if parsed is None or parsed <= 0:
        return None
    return parsed


def _optional_bpm(value: Optional[str]) -> Optional[float]:
    """Parse ``AverageBpm``, returning None for "not analyzed" or out of range.

    ``AverageBpm="0.00"`` appears on four tracks of a real export, and
    :class:`~cuepoint.models.library_track.LibraryTrack` rejects a BPM of zero —
    so passing it straight through would abort a whole import over four
    unanalyzed tracks. Out-of-range values are dropped here for the same reason:
    the model's validation stays a backstop against a programming error rather
    than becoming a tripwire on user data.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        bpm = float(dot_decimal(text))
    except ValueError:
        return None
    if not 0 < bpm <= _MAX_BPM:
        return None
    return bpm


def _rating_to_stars(value: Optional[str]) -> Optional[int]:
    """Convert a Rekordbox ``Rating`` attribute to a star count of 0-5.

    Handles both encodings seen in the wild: the multiples of 51 Rekordbox
    itself writes, and a plain star count some tools emit. The two cannot be
    confused — no star count except 0 is a multiple of 51 — so no guess is
    involved. Anything else becomes None with a warning, rather than a rating
    the user never gave.
    """
    raw = _optional_int(value)
    if raw is None:
        return None
    if raw in _RATING_STARS:
        return _RATING_STARS[raw]
    if 0 <= raw <= 5:
        return raw
    _logger.warning(
        "[library] Unrecognized Rekordbox Rating value %r; storing no rating",
        value,
    )
    return None


def _stars_to_rating(stars: Optional[int]) -> Optional[int]:
    """Convert a star count of 0-5 back to the ``Rating`` Rekordbox writes.

    The inverse of :func:`_rating_to_stars`, and the only implementation of that
    direction (EXPORT-01, DEC-079). Reading tolerates both encodings seen in the
    wild — the multiples of 51 Rekordbox itself writes, and the plain star count
    some tools emit — but writing has to choose one, and the one that goes into a
    file a user loads into Rekordbox is Rekordbox's own.

    A count outside 0-5 is not a rating and returns None rather than a clamped
    value, so a programming error upstream surfaces as "nothing was written"
    rather than as a rating the user never gave.
    """
    if stars is None:
        return None
    try:
        count = int(stars)
    except (TypeError, ValueError):
        return None
    if count not in _STARS_RATING:
        _logger.warning("[export] Star count %r is not 0-5; writing no rating", stars)
        return None
    return _STARS_RATING[count]


def _library_track_from_element(elem: ET.Element) -> Optional[LibraryTrack]:
    """Build a :class:`LibraryTrack` from one COLLECTION ``TRACK`` element.

    Returns None only when the track has no Rekordbox TrackID: that is the
    library's primary identity (DEC-002) and its unique key, so a row without
    one cannot be stored at all. Everything else is kept, including a track with
    an empty title — the library mirrors Rekordbox, and silently dropping a
    track the user can see in Rekordbox is worse than showing a blank name.
    """
    get = elem.get
    track_id = (get("TrackID") or get("ID") or get("Key") or "").strip()
    if not track_id:
        _logger.warning("[library] Skipping COLLECTION TRACK with no TrackID")
        return None

    title = (get("Name") or get("Title") or "").strip()
    if not title:
        _logger.debug("[library] Track %s has no title", track_id)

    return LibraryTrack(
        rekordbox_track_id=track_id,
        title=title,
        artist=(get("Artist") or get("Artists") or "").strip(),
        file_path=location_to_path(get("Location")),
        remixer=_optional_text(get("Remixer")),
        album=_optional_text(get("Album")),
        label=_optional_text(get("Label")),
        genre=_optional_text(get("Genre")),
        # "Tonality", never "Key": Rekordbox uses Key as an alternative spelling
        # of TrackID on playlist entries, and reading the musical key from it
        # would put a track id in the key column.
        key=_optional_text(get("Tonality")),
        bpm=_optional_bpm(get("AverageBpm")),
        year=_measured_int(get("Year")),
        rating=_rating_to_stars(get("Rating")),
        play_count=_optional_int(get("PlayCount")),
        colour=_optional_text(get("Colour") or get("Color")),
        date_added=_optional_text(get("DateAdded")),
        comment=_optional_text(get("Comments")),
        # TotalTime lands in duration_seconds, the column tracks has held since
        # migration 0002 for the same quantity (DEC-038).
        duration_seconds=_measured_int(get("TotalTime")),
        bitrate=_measured_int(get("BitRate")),
    )


def iter_collection_tracks(xml_path: str) -> Iterator[LibraryTrack]:
    """Yield every track in the ``COLLECTION`` element, one at a time.

    Streaming rather than :func:`parse_rekordbox`'s DOM parse, because the
    target is a 50,000-track library: building the whole tree would hold tens of
    megabytes of elements for a job that needs one track at a time.

    Cue points and beat grids are not read here. :func:`iter_collection_entries`
    reads each track with its marks, for the import and the refresh; every
    other reader of tracks pays nothing for them.

    Args:
        xml_path: Path to a Rekordbox XML export.

    Yields:
        A :class:`LibraryTrack` per collection entry, in document order.

    Raises:
        FileNotFoundError: If the file does not exist.
        XmlTooLargeError: If the file exceeds :data:`MAX_LIBRARY_XML_BYTES`.
        ET.ParseError: If the XML is malformed.
    """
    yielded = 0
    for elem in _iter_collection_elements(xml_path):
        track = _library_track_from_element(elem)
        if track is not None:
            yielded += 1
            yield track

    _logger.info(
        "[library] Parsed %s tracks from the collection in %s", yielded, xml_path
    )


def iter_collection_entries(
    xml_path: str,
) -> Iterator[Tuple[LibraryTrack, ReadMarks]]:
    """Yield every track in the ``COLLECTION`` with its cue points and grid.

    :func:`iter_collection_tracks` with the track's ``POSITION_MARK`` and
    ``TEMPO`` children read beside it (WAVE-04, DEC-118). The marks come back
    next to the :class:`LibraryTrack`, not inside it, so the model and every
    caller that reads only tracks are unchanged. A track with no marks carries
    the shared :data:`~cuepoint.models.track_marks.NO_MARKS`.

    Raises:
        As :func:`iter_collection_tracks`. A mark CuePoint cannot read is
        skipped and counted in the marks it returns, never raised.
    """
    yielded = 0
    for elem in _iter_collection_elements(xml_path):
        track = _library_track_from_element(elem)
        if track is not None:
            yielded += 1
            yield track, read_track_marks(elem)

    _logger.info(
        "[library] Parsed %s tracks and their marks from the collection in %s",
        yielded,
        xml_path,
    )


def _iter_collection_elements(xml_path: str) -> Iterator[ET.Element]:
    """Yield every ``COLLECTION/TRACK`` element, complete, then free it.

    Each element is yielded at its end event, when its cue points and grid are
    parsed too, and is cleared **and detached from its parent** once the caller
    asks for the next — clearing alone frees a track's attributes and cue
    points but leaves an empty element behind, so the parent's child list still
    grows once per track. Parsing stops at the end of ``COLLECTION`` rather than
    reading on: the playlist tree is a separate concern (LIBRARY-03), and its
    ``<TRACK Key="..."/>`` references are not tracks.

    Raises:
        FileNotFoundError: If the file does not exist.
        XmlTooLargeError: If the file exceeds :data:`MAX_LIBRARY_XML_BYTES`.
        ET.ParseError: If the XML is malformed.
    """
    if not os.path.exists(xml_path):
        raise FileNotFoundError(f"XML file not found: {quoted(xml_path)}")

    _refuse_if_too_large(xml_path, MAX_LIBRARY_XML_BYTES)

    # Opened here rather than left to iterparse so the handle is closed even
    # though this generator stops early, at the end of COLLECTION.
    with open(xml_path, "rb") as handle:
        collection: Optional[ET.Element] = None
        for event, elem in ET.iterparse(handle, events=("start", "end")):
            if event == "start":
                if elem.tag == "COLLECTION":
                    collection = elem
                continue
            if elem.tag == "COLLECTION":
                break
            if elem.tag != "TRACK" or collection is None:
                continue

            yield elem

            elem.clear()
            del collection[:]


def iter_playlist_nodes(xml_path: str) -> Iterator[RekordboxPlaylist]:
    """Yield every node of the ``PLAYLISTS`` tree, parents before their children.

    A second reader beside :func:`parse_playlist_tree`, not a replacement for
    it, for three reasons that matter to a stored library and to none of which
    matter for a single matching run:

    - **It streams.** ``parse_playlist_tree()`` calls ``ET.parse`` and then
      builds an ``RBTrack`` for every track in the collection and a ``Track``
      for every playlist entry. On a 4.5 MB export the document alone is 26 MiB
      of elements; at the 50,000-track target it is an order of magnitude worse,
      for a job that needs one node at a time.
    - **It keeps every track reference.** ``parse_playlist_tree()`` skips
      collection tracks with no title, so a playlist entry pointing at one
      silently disappears from that playlist. LIBRARY-02 deliberately imports
      untitled tracks, and a mirror that drops entries is not a mirror.
    - **It carries tree coordinates.** ``depth`` and ``position`` are what the
      repository needs to rebuild the hierarchy; the existing function returns
      nested dictionaries keyed by a path that a name containing ``/`` makes
      ambiguous.

    Ordering is a contract: a node is always yielded after its parent and after
    its earlier siblings. Folders are emitted when their start tag is seen and
    playlists when their end tag is — a playlist has no descendants, so that
    satisfies both rules and still lets a playlist arrive complete with its
    track references.

    Args:
        xml_path: Path to a Rekordbox XML export.

    Yields:
        A :class:`RekordboxPlaylist` per node, including the ``ROOT`` node
        Rekordbox always writes, at depth 0.

    Raises:
        FileNotFoundError: If the file does not exist.
        XmlTooLargeError: If the file exceeds :data:`MAX_LIBRARY_XML_BYTES`.
        ET.ParseError: If the XML is malformed.
    """
    if not os.path.exists(xml_path):
        raise FileNotFoundError(f"XML file not found: {quoted(xml_path)}")

    _refuse_if_too_large(xml_path, MAX_LIBRARY_XML_BYTES)

    yielded = 0
    with open(xml_path, "rb") as handle:
        collection: Optional[ET.Element] = None
        in_playlists = False
        # One frame per open NODE: the node itself, its element, and how many
        # children it has seen so far, which is the next child's position.
        stack: List[Dict[str, Any]] = []
        # Children of PLAYLISTS itself, so the ROOT node gets a position too.
        top_position = 0

        for event, elem in ET.iterparse(handle, events=("start", "end")):
            if event == "start":
                if elem.tag == "COLLECTION":
                    collection = elem
                elif elem.tag == "PLAYLISTS":
                    in_playlists = True
                elif elem.tag == "NODE" and in_playlists:
                    node = _playlist_node_from_element(elem, stack, top_position)
                    if not stack:
                        top_position += 1
                    stack.append({"node": node, "element": elem, "children": 0})
                    if node.is_folder:
                        # Emitted now, so it precedes everything it contains.
                        yielded += 1
                        yield node
                continue

            # --- end events ---
            if elem.tag == "TRACK" and not in_playlists:
                # A collection track. Nothing here wants it, but leaving it
                # attached would hold the whole COLLECTION in memory.
                elem.clear()
                if collection is not None:
                    del collection[:]
                continue

            if elem.tag == "PLAYLISTS":
                break

            if elem.tag != "NODE" or not in_playlists or not stack:
                continue

            node = stack.pop()["node"]
            if not node.is_folder:
                node.track_refs = _playlist_track_refs(elem)
                node.track_count = len(node.track_refs)
                yielded += 1
                yield node

            elem.clear()
            if stack:
                # Detach the finished child from the folder still being built,
                # so a large folder does not accumulate the empty shells of
                # everything it contained.
                del stack[-1]["element"][:]

    _logger.info("[library] Parsed %s playlist nodes from %s", yielded, xml_path)


def _playlist_node_from_element(
    elem: ET.Element, stack: List[Dict[str, Any]], top_position: int
) -> RekordboxPlaylist:
    """Build a node from a ``NODE`` start tag and its position in the stack."""
    name = (elem.get("Name") or elem.get("name") or "").strip()
    raw_type = (elem.get("Type") or elem.get("type") or "0").strip()
    kind = KIND_PLAYLIST if raw_type == "1" else KIND_FOLDER

    if stack:
        parent = stack[-1]
        parent_path: Optional[str] = parent["node"].rekordbox_path
        position = parent["children"]
        parent["children"] += 1
    else:
        parent_path = None
        position = top_position

    return RekordboxPlaylist(
        name=name,
        kind=kind,
        depth=len(stack),
        position=position,
        rekordbox_path=build_path(parent_path, name),
        parent_path=parent_path,
    )


def _playlist_track_refs(elem: ET.Element) -> List[str]:
    """Return the Rekordbox TrackIDs a playlist NODE references, in order.

    ``Key`` is Rekordbox's own spelling on a playlist entry; the other two are
    the same variants a COLLECTION ``TRACK`` is read with. A reference
    with no id at all is dropped — it names nothing — but one naming a track
    that is not in the collection is kept, because deciding what to do about it
    belongs to the repository, which is the only thing that knows what the
    library actually contains.
    """
    refs = []
    for child in elem.findall("TRACK"):
        ref = (
            child.get("Key") or child.get("TrackID") or child.get("ID") or ""
        ).strip()
        if ref:
            refs.append(ref)
    return refs


def collection_entry_count(xml_path: str) -> Optional[int]:
    """Return the number of tracks a file's ``COLLECTION`` element declares.

    ``None`` means there is no ``COLLECTION`` at all — a malformed export.
    A present element with no usable ``Entries`` attribute answers 0, because
    the element exists and the count is merely unknown.

    Rekordbox writes ``<COLLECTION Entries="3880">``, so an import can show a
    real percentage from its first track instead of counting up towards an
    unknown total. The number is Rekordbox's claim rather than a fact — nothing
    should trust it for more than a progress bar, and the caller clamps it.

    Stops at the element's start tag, so this costs a few kilobytes of parsing.

    Raises:
        FileNotFoundError: If the file does not exist.
        XmlTooLargeError: If the file exceeds :data:`MAX_LIBRARY_XML_BYTES`.
        ET.ParseError: If the XML is malformed.
    """
    if not os.path.exists(xml_path):
        raise FileNotFoundError(f"XML file not found: {quoted(xml_path)}")

    _refuse_if_too_large(xml_path, MAX_LIBRARY_XML_BYTES)

    with open(xml_path, "rb") as handle:
        for _event, elem in ET.iterparse(handle, events=("start",)):
            if elem.tag == "COLLECTION":
                declared = (elem.get("Entries") or "").strip()
                try:
                    return max(0, int(declared))
                except ValueError:
                    return 0
            if elem.tag == "TRACK":
                # Inside PLAYLISTS with no COLLECTION seen: there is none.
                break
    return None


def has_collection_element(xml_path: str) -> bool:
    """Return True if the file contains a ``COLLECTION`` element.

    A Rekordbox export without one is malformed, and importing it would produce
    an empty library that looks like a successful import of nothing — the exact
    failure LIBRARY-04 has to turn into a clear error. An empty ``COLLECTION``
    is a different thing and answers True: a new Rekordbox install legitimately
    has no tracks yet.

    Stops at the element's start tag, so this costs a few kilobytes of parsing
    rather than a second pass over the file. Deliberately not
    ``validate_xml_file()``, which builds the whole document and then counts
    every element in it.

    Raises:
        FileNotFoundError: If the file does not exist.
        XmlTooLargeError: If the file exceeds :data:`MAX_LIBRARY_XML_BYTES`.
        ET.ParseError: If the XML is malformed.
    """
    return collection_entry_count(xml_path) is not None
