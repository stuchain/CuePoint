#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Beatport scraping and parsing utilities.

This module provides data access functions for interacting with Beatport:
1. Fetching Beatport track URLs via DuckDuckGo search
2. Parsing Beatport track pages to extract metadata
3. Handling HTTP errors and retries with exponential backoff
4. Extracting structured data (JSON-LD, HTML, Next.js data)

Key Functions:
    track_urls(): Finds Beatport track URLs using multiple search strategies
    parse_track_page(): Parses a single Beatport track page and extracts metadata
    request_html(): Robust HTTP fetching with retry logic and cache detection
    ddg_track_urls(): Enhanced DuckDuckGo search with multiple query strategies

Data Classes:
    BeatportCandidate: Represents a candidate track with all metadata and scoring info

Example:
    >>> from cuepoint.data.beatport import parse_track_page
    >>> url = "https://www.beatport.com/track/title/123456"
    >>> title, artists, key, year, bpm, label, genres, release, date = parse_track_page(url)
    >>> print(f"Found: {title} by {artists}")
"""

import json
import logging
import os
import random
import re
import socket
import ssl
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup
from dateutil import parser as dateparser

# Import DDGS with better error handling for packaged apps
try:
    from ddgs import DDGS
except ImportError as import_err:
    # Log the error for debugging
    import logging

    logger = logging.getLogger(__name__)
    logger.error(
        f"DuckDuckGo search (ddgs) not available: {import_err!r}", exc_info=True
    )
    # Create a stub that will raise on use
    _import_err = import_err

    class DDGS:  # type: ignore
        def __init__(self, *args, **kwargs):
            raise ImportError(
                "DuckDuckGo search (ddgs package) is required but not available. "
                "Please ensure ddgs>=9.0.0 is installed."
            ) from _import_err

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass


import threading  # noqa: E402
from collections import OrderedDict  # noqa: E402
from urllib.parse import urlparse  # noqa: E402

from cuepoint.core.mix_parser import (
    _extract_remixer_names_from_title,
    _merge_name_lists,
    _split_display_names,
)
from cuepoint.data import beatport_fixture, catalog_search, search_health
from cuepoint.models.config import BASE_URL, SESSION, SETTINGS
from cuepoint.utils.http_cache import CacheInvalidation
from cuepoint.utils.utils import retry_with_backoff, vlog

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Artwork (CLEAN-09, DEC-076)
#
# A track page names its release's artwork twice: as `release.image_url` in the
# page's `__NEXT_DATA__`, and in its `og:image` and `twitter:image` tags. Both
# are a URL template whose size is `{w}x{h}`, recorded here as the page gives
# it and sized when an image is fetched (`artwork_url_at_size`).
#
# `parse_track_page` keeps returning the nine values it always has: the matcher,
# the providers and their tests unpack exactly that, and none of them scores
# artwork. So the artwork a page named is remembered here, by track, and the
# matcher puts it on the candidate it builds. Nothing about a score reads it,
# which `tests/unit/data/test_beatport_artwork.py` holds against a baseline of
# every recorded page scored before this existed.
# ---------------------------------------------------------------------------

#: Artwork is only ever fetched from Beatport's own hosts, over HTTPS. A page or
#: a database that named anywhere else is not followed.
_ARTWORK_HOST = "beatport.com"

#: Previews are only ever fetched from the host Beatport serves its samples
#: from (the recorded track page names ``geo-samples.beatport.com``), over HTTPS.
_MEDIA_HOSTS = ("geo-samples.beatport.com",)

_ARTWORK_SIZE_PLACEHOLDER = "{w}x{h}"
_ARTWORK_SIZE_SEGMENT = re.compile(r"/image_size/\d+x\d+/")
_TRACK_ID_IN_URL = re.compile(r"/track/[^/]*/(\d+)")

#: Pages whose artwork is remembered at once. A match run parses a few hundred
#: pages per track at most; this is far more than one run needs and bounded.
_PAGE_ARTWORK_LIMIT = 4096

_page_artwork: "OrderedDict[str, Optional[str]]" = OrderedDict()
_page_artwork_lock = threading.Lock()

#: The sample each parsed page named, remembered as the artwork is and under
#: the same lock and limit.
_page_preview: "OrderedDict[str, Optional[str]]" = OrderedDict()


def _artwork_host_ok(host: str) -> bool:
    return host == _ARTWORK_HOST or host.endswith("." + _ARTWORK_HOST)


def _media_host_ok(host: str) -> bool:
    return host in _MEDIA_HOSTS


def _checked_parts(url: Optional[str], host_ok: Callable[[str], bool]) -> Any:
    """The parts of an unambiguous HTTPS URL on an allowed host, else None.

    Refused outright: a backslash, ``@``, whitespace or a control character
    anywhere (parsers disagree on what these mean, and the host a check reads
    must be the host a request connects to), any userinfo, and a port other than
    443.
    """
    if not isinstance(url, str):
        return None
    text = url.strip()
    if not text or any(
        char in "\\@" or char.isspace() or ord(char) < 0x20 or ord(char) == 0x7F
        for char in text
    ):
        return None
    try:
        parsed = urlparse(text)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or not host_ok(host)
    ):
        return None
    return parsed


def _rebuilt(parsed: Any) -> str:
    host = (parsed.hostname or "").lower()
    query = f"?{parsed.query}" if parsed.query else ""
    return f"https://{host}{parsed.path}{query}"


def is_beatport_artwork_url(url: Optional[str]) -> bool:
    """True for an unambiguous HTTPS URL on Beatport's own hosts."""
    return _checked_parts(url, _artwork_host_ok) is not None


def is_beatport_media_url(url: Optional[str]) -> bool:
    """True for an unambiguous HTTPS URL on a host Beatport serves samples from."""
    return _checked_parts(url, _media_host_ok) is not None


def beatport_request_url(url: Optional[str], *, media: bool = False) -> Optional[str]:
    """The URL to request for a checked one, rebuilt from the parts that were checked.

    None when the URL is not on Beatport's artwork hosts (or, with ``media``, its
    sample host). The host, path and query it names are the ones the check read,
    so what is checked is what is fetched.
    """
    parsed = _checked_parts(url, _media_host_ok if media else _artwork_host_ok)
    return None if parsed is None else _rebuilt(parsed)


def artwork_url_at_size(url: str, size: int) -> str:
    """The artwork URL for a square image of ``size`` pixels.

    Fills a ``{w}x{h}`` template, or replaces the ``/image_size/WxH/`` segment
    of a URL that already names a size.
    """
    if _ARTWORK_SIZE_PLACEHOLDER in url:
        return url.replace(_ARTWORK_SIZE_PLACEHOLDER, f"{size}x{size}")
    return _ARTWORK_SIZE_SEGMENT.sub(f"/image_size/{size}x{size}/", url, count=1)


def artwork_url_from_page(soup: BeautifulSoup) -> Optional[str]:
    """The track's release artwork on a Beatport track page, as the page gives it."""
    found = _release_image_url(soup)
    if found is None:
        for attrs in (
            {"property": "og:image"},
            {"name": "twitter:image"},
            {"property": "twitter:image"},
        ):
            tag = soup.find("meta", attrs=attrs)
            content = tag.get("content") if tag is not None else None
            if isinstance(content, str) and content.strip():
                found = content.strip()
                break
    return found if is_beatport_artwork_url(found) else None


def _track_details(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """The page's own track data, from the ``track-details`` queries of ``__NEXT_DATA__``.

    Only those queries are read: the same data holds the charts and
    recommendations the page shows, each with images and samples of other
    tracks. Every one is returned, in order, so a field one lacks can come from
    the next.
    """
    tag = soup.find("script", id="__NEXT_DATA__")
    if tag is None or not tag.string:
        return []
    try:
        data = json.loads(tag.string)
    except ValueError:
        return []
    state = ((data.get("props") or {}).get("pageProps") or {}).get("dehydratedState")
    found: List[Dict[str, Any]] = []
    for query in (state or {}).get("queries") or []:
        if not isinstance(query, dict):
            continue
        key = query.get("queryKey")
        if not (
            isinstance(key, list) and key and str(key[0]).startswith("track-details")
        ):
            continue
        track = (query.get("state") or {}).get("data")
        if isinstance(track, dict):
            found.append(track)
    return found


def _release_image_url(soup: BeautifulSoup) -> Optional[str]:
    """``release.image_url`` of the page's own track, from ``__NEXT_DATA__``."""
    for track in _track_details(soup):
        release = track.get("release")
        image = release.get("image_url") if isinstance(release, dict) else None
        if isinstance(image, str) and image.strip():
            return image.strip()
    return None


def sample_url_from_page(soup: BeautifulSoup) -> Optional[str]:
    """``sample_url`` of the page's own track: its audio preview, if Beatport hosts it."""
    for track in _track_details(soup):
        sample = track.get("sample_url")
        if isinstance(sample, str) and is_beatport_media_url(sample):
            return sample.strip()
    return None


def _artwork_key(url: str) -> str:
    """Remembered by track id, so two slugs for one track share an answer."""
    found = _TRACK_ID_IN_URL.search(url or "")
    return f"id:{found.group(1)}" if found else f"url:{url}"


def remember_page_artwork(url: str, artwork_url: Optional[str]) -> None:
    """Remember the artwork a parsed page named, dropping the oldest past the limit."""
    key = _artwork_key(url)
    with _page_artwork_lock:
        _page_artwork[key] = artwork_url
        _page_artwork.move_to_end(key)
        while len(_page_artwork) > _PAGE_ARTWORK_LIMIT:
            _page_artwork.popitem(last=False)


def remember_page_preview(url: str, preview_url: Optional[str]) -> None:
    """Remember the sample a parsed page named, dropping the oldest past the limit."""
    key = _artwork_key(url)
    with _page_artwork_lock:
        _page_preview[key] = preview_url
        _page_preview.move_to_end(key)
        while len(_page_preview) > _PAGE_ARTWORK_LIMIT:
            _page_preview.popitem(last=False)


def page_preview_url(url: str) -> Optional[str]:
    """The sample a parsed page for this track named, if one was parsed."""
    with _page_artwork_lock:
        return _page_preview.get(_artwork_key(url))


def page_artwork_url(url: str) -> Optional[str]:
    """The artwork a parsed page for this track named, if one was parsed."""
    with _page_artwork_lock:
        return _page_artwork.get(_artwork_key(url))


def beatport_search_direct(idx: int, query: str, max_results: int) -> List[str]:
    """Proxy to `cuepoint.data.beatport_search.beatport_search_direct`.

    This indirection keeps the symbol patchable in tests while still allowing
    `cuepoint.data.beatport_search.beatport_search_direct` to be patched too.
    """
    from cuepoint.data.beatport_search import beatport_search_direct as _impl

    # This wrapper exists so tests can patch this symbol. Also harden runtime:
    # direct search can fail due to network blocks/captchas/HTML changes; treat that
    # as a soft failure so other strategies (browser/DDG) can proceed.
    try:
        return _impl(idx, query, max_results)
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(
            f"[{idx}] Direct Beatport search failed for query={query!r}: {e!r}",
            exc_info=True,
        )
        vlog(idx, f"[search] direct search exception: {e!r}")
        return []


def beatport_search_browser(idx: int, query: str, max_results: int) -> List[str]:
    """Proxy to `cuepoint.data.beatport_search.beatport_search_browser` (hardened)."""
    try:
        from cuepoint.data.beatport_search import beatport_search_browser as _impl
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.debug(f"[{idx}] Browser automation not available: {e!r}")
        vlog(idx, f"[search] browser automation not available: {e!r}")
        return []

    try:
        return _impl(idx, query, max_results)
    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.warning(
            f"[{idx}] Browser automation failed for query={query!r}: {e!r}",
            exc_info=True,
        )
        vlog(idx, f"[search] browser automation exception: {e!r}")
        return []


# Cache hit tracking for performance metrics
_last_cache_hit = False


@dataclass
class BeatportCandidate:
    """
    Represents a Beatport track candidate with all metadata

    This dataclass stores all information about a candidate track:
    - Basic info: URL, title, artists
    - Musical metadata: Key, year, BPM
    - Release info: Label, genres, release name/date
    - Scoring info: Similarity scores, bonuses, guard status
    - Search info: Which query found it, candidate index
    """

    url: str
    title: str
    artists: str
    key: Optional[str]
    release_year: Optional[int]
    bpm: Optional[str]
    label: Optional[str]
    genres: Optional[str]
    release_name: Optional[str]
    release_date: Optional[str]
    score: float
    title_sim: int
    artist_sim: int
    query_index: int
    query_text: str
    candidate_index: int
    base_score: float
    bonus_year: int
    bonus_key: int
    guard_ok: bool
    reject_reason: str
    elapsed_ms: int
    is_winner: bool


def is_track_url(u: str) -> bool:
    """Check if URL is a Beatport track URL.

    Args:
        u: URL string to check.

    Returns:
        True if URL is an http(s) link on beatport.com (or a subdomain) whose
        path is /track/<name>/<number> (an optional language prefix such as
        /de or /pt-br is allowed), False otherwise.

    Example:
        >>> is_track_url("https://www.beatport.com/track/title/123456")
        True
        >>> is_track_url("https://www.beatport.com/artist/artist-name")
        False
    """
    if not is_beatport_url(u):
        return False
    path = urlparse(u).path
    return bool(re.match(r"^(?:/[a-z]{2}(?:-[A-Za-z]{2})?)?/track/[^/]+/\d+", path))


def is_beatport_url(u: object) -> bool:
    """True for an http(s) link whose host is exactly beatport.com or a subdomain.

    A link that only contains "beatport.com" somewhere (in its path or query, or
    as the end of another host's name) is not Beatport's, and must not be fetched.
    """
    if not isinstance(u, str):
        return False
    try:
        parsed = urlparse(u.strip())
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return host == "beatport.com" or host.endswith(".beatport.com")


def get_last_cache_hit() -> bool:
    """Get the cache hit status from the last request_html() call.

    Returns:
        True if the last HTTP request was served from cache, False otherwise.
        This is useful for performance monitoring and metrics.
    """
    return _last_cache_hit


def note_http_status(status_code: Any) -> None:
    """Record a refused or failed beatport.com answer for the track being matched.

    A 403 or 429 is the site (usually Cloudflare's "Just a moment..." challenge)
    turning us away, and it repeats for every page, so the site is skipped for a
    while. A 5xx is only noted: the next request may well succeed.
    """
    if isinstance(status_code, bool) or not isinstance(status_code, int):
        return
    if status_code in (403, 429):
        search_health.mark_down(
            search_health.BACKEND_BEATPORT_WEB,
            search_health.KIND_BLOCKED,
            f"HTTP {status_code}",
        )
    elif status_code >= 500:
        search_health.note(
            search_health.BACKEND_BEATPORT_WEB,
            search_health.KIND_UNAVAILABLE,
            f"HTTP {status_code}",
        )


def note_request_error(exc: BaseException) -> None:
    """Record a request to beatport.com that never got an answer."""
    if isinstance(exc, (requests.ConnectTimeout, requests.ConnectionError)):
        search_health.mark_down(
            search_health.BACKEND_BEATPORT_WEB,
            search_health.KIND_NETWORK,
            type(exc).__name__,
        )
    elif isinstance(exc, requests.Timeout):
        search_health.note(
            search_health.BACKEND_BEATPORT_WEB,
            search_health.KIND_TIMEOUT,
            type(exc).__name__,
        )
    else:
        search_health.note(
            search_health.BACKEND_BEATPORT_WEB,
            search_health.KIND_UNAVAILABLE,
            type(exc).__name__,
        )


def request_html(url: str) -> Optional[BeautifulSoup]:
    """Fetch a URL robustly, handling empty gzipped/brotli responses.

    This function implements robust HTTP fetching with:
    - Automatic retry with exponential backoff
    - Handling of empty compressed responses
    - Cache detection for performance metrics
    - Multiple fallback strategies for failed requests

    Args:
        url: The URL to fetch.

    Returns:
        BeautifulSoup object if successful, None if the request failed
        after all retries, or the URL (or where it redirects) is not on
        Beatport, in which case nothing off Beatport is asked for or read.

    Note:
        The cache hit status is tracked globally and can be retrieved using
        get_last_cache_hit() after calling this function.
    """
    if not is_beatport_url(url):
        # Never fetch a page that is not on Beatport (K1).
        return None

    fixture = beatport_fixture.active()
    if fixture is not None:
        # End-to-end tests answer from files (CLEAN-14); the page is parsed as
        # a live one would be.
        html = fixture.page(url)
        return None if html is None else BeautifulSoup(html, "lxml")

    # A site that just refused us will refuse the next page too: skip it at once
    # instead of paying two timeouts per page, per track.
    if search_health.is_down(search_health.BACKEND_BEATPORT_WEB):
        return None

    to = (SETTINGS["CONNECT_TIMEOUT"], SETTINGS["READ_TIMEOUT"])

    def _is_empty_body(resp: requests.Response) -> bool:
        if resp is None:
            return True
        if resp.status_code in (204, 304):
            return True
        try:
            clen = resp.headers.get("Content-Length")
        except Exception:
            clen = None
        try:
            enc = (resp.headers.get("Content-Encoding") or "").lower()
        except Exception:
            enc = ""
        if resp.content:
            return len(resp.content) == 0
        if clen and clen.isdigit() and int(clen) == 0:
            return True
        if any(x in enc for x in ("gzip", "br", "deflate")):
            return True
        return False

    left_beatport = False

    def _get(
        u: str, headers: Optional[Dict[str, str]] = None
    ) -> Optional[requests.Response]:
        global _last_cache_hit
        nonlocal left_beatport
        try:
            resp = SESSION.get(u, timeout=to, allow_redirects=True, headers=headers)
            # Track cache hit status for performance metrics
            if resp:
                # Check if response came from cache
                # (requests_cache adds this attribute)
                if hasattr(resp, "from_cache"):
                    _last_cache_hit = resp.from_cache
                elif hasattr(resp, "_from_cache"):
                    _last_cache_hit = resp._from_cache
                else:
                    _last_cache_hit = False
            else:
                _last_cache_hit = False
            if resp is not None:
                final = getattr(resp, "url", None)
                if isinstance(final, str) and final and not is_beatport_url(final):
                    # A redirect that left Beatport: its page is not Beatport's,
                    # and its status says nothing about Beatport (K1).
                    left_beatport = True
                    return None
                note_http_status(getattr(resp, "status_code", None))
            return resp
        except requests.RequestException as exc:
            _last_cache_hit = False
            note_request_error(exc)
            return None

    resp = _get(url)
    if left_beatport:
        return None
    if not resp or resp.status_code != 200:
        if search_health.is_down(search_health.BACKEND_BEATPORT_WEB):
            return None
        time.sleep(0.1)
        resp = _get(url)
        if not resp or resp.status_code != 200:
            return None

    if _is_empty_body(resp):
        enc = resp.headers.get("Content-Encoding", "-")
        cl = resp.headers.get("Content-Length", "-")
        vlog(
            "fetch",
            f"[http] empty body (enc={enc}, cl={cl}); retry identity",
        )
        h2 = dict(SESSION.headers)
        h2["Accept-Encoding"] = "identity"
        h2["Cache-Control"] = "no-cache"
        h2["Pragma"] = "no-cache"
        time.sleep(0.15 + random.random() * 0.2)
        resp = _get(url, headers=h2)

    if resp and _is_empty_body(resp):
        vlog("fetch", "[http] still empty; retry with cache-buster + identity")
        bust = f"_r={int(time.time() * 1000)}"
        sep = "&" if ("?" in url) else "?"
        busted_url = f"{url}{sep}{bust}"
        h3 = dict(SESSION.headers)
        h3["Accept-Encoding"] = "identity"
        h3["Cache-Control"] = "no-cache"
        h3["Pragma"] = "no-cache"
        time.sleep(0.15 + random.random() * 0.2)
        resp = _get(busted_url, headers=h3)

    if not resp or resp.status_code != 200 or _is_empty_body(resp):
        return None

    try:
        return BeautifulSoup(resp.text, "lxml")
    except Exception:
        return None


def _title_with_mix(name: str, mix_name: str) -> str:
    """A track's title as Beatport shows it: "Name (Mix)" (M454).

    The catalog search and Discover already write it this way. A name that
    already ends with its mix in parentheses is returned unchanged.
    """
    name = (name or "").strip()
    mix = (mix_name or "").strip()
    if not mix or not name or name.lower().endswith(f"({mix.lower()})"):
        return name
    return f"{name} ({mix})"


def _heading_title(heading: Any) -> str:
    """The title a track page's heading holds, with its mix in parentheses.

    Beatport writes the mix name in a ``<span>`` inside the heading. Reading the
    heading with ``get_text(" ")`` joined the two with a bare space and lost
    the parentheses ("It's Not Right Original Mix").
    """
    span = heading.find("span")
    mix = span.get_text(" ", strip=True) if span else ""
    if mix:
        own = " ".join(
            str(text).strip()
            for text in heading.find_all(string=True, recursive=False)
            if str(text).strip()
        )
        if own:
            return _title_with_mix(own, mix)
    return heading.get_text(" ", strip=True)


def _parse_structured_json_ld(soup: BeautifulSoup) -> Dict[str, str]:
    """Parse structured JSON-LD data from page.

    Extracts structured metadata from JSON-LD script tags in the HTML.
    Looks for MusicRecording and MusicComposition schema types.

    Args:
        soup: BeautifulSoup object containing the parsed HTML page.

    Returns:
        Dictionary containing extracted metadata fields such as:
        - title: Track title
        - artists: Artist names (comma-separated)
        - remixers: Remixer names (comma-separated)
        - release_name: Release/album name
        - release_date: Release date string
    """
    out: Dict[str, Any] = {}
    for tag in soup.find_all("script", {"type": "application/ld+json"}):
        try:
            data = json.loads(tag.string or "")

            def grab(d):
                if not isinstance(d, dict):
                    return
                if d.get("@type") in ("MusicRecording", "MusicComposition"):
                    out["title"] = d.get("name") or out.get("title")
                    by = d.get("byArtist")
                    if isinstance(by, dict) and by.get("name"):
                        out["artists"] = by["name"]
                    elif isinstance(by, list):
                        out["artists"] = ", ".join(
                            [
                                x.get("name")
                                for x in by
                                if isinstance(x, dict) and x.get("name")
                            ]
                        )
                    for k in ("contributor", "creator"):
                        v = d.get(k)
                        if isinstance(v, list):
                            rem = [
                                x.get("name")
                                for x in v
                                if isinstance(x, dict) and x.get("name")
                            ]
                            if rem:
                                out["remixers"] = ", ".join(rem)
                    if d.get("inAlbum"):
                        alb = d.get("inAlbum")
                        if isinstance(alb, dict):
                            out["release_name"] = alb.get("name") or out.get(
                                "release_name"
                            )
                    if d.get("datePublished"):
                        out["release_date"] = d.get("datePublished")

            if isinstance(data, list):
                for d in data:
                    grab(d)
            elif isinstance(data, dict):
                grab(data)
        except Exception:
            continue
    return out


def _parse_next_data(soup: BeautifulSoup) -> Dict[str, str]:
    """Parse Next.js __NEXT_DATA__ script.

    Extracts track metadata from Next.js application data embedded in the page.
    This is the primary data source for modern Beatport pages which use Next.js.

    Args:
        soup: BeautifulSoup object containing the parsed HTML page.

    Returns:
        Dictionary containing extracted metadata fields such as:
        - title: Track title
        - artists: Artist names (comma-separated)
        - remixers: Remixer names (comma-separated)
        - key: Musical key
        - bpm: Beats per minute
        - label: Record label
        - genres: Genre names (comma-separated)
        - release_name: Release/album name
        - release_date: Release date string
    """
    out: Dict[str, str] = {}
    try:
        tag = soup.find("script", id="__NEXT_DATA__")
        if not tag or not tag.string:
            return out
        data = json.loads(tag.string)

        def dig(node):
            if isinstance(node, dict):
                if "title" in node and ("artists" in node or "performers" in node):
                    t = node.get("title") or node.get("name")
                    mix = node.get("mix_name") or node.get("mixName")
                    if t and isinstance(mix, str):
                        t = _title_with_mix(t, mix)
                    out["title"] = t or out.get("title")
                    arts = node.get("artists") or node.get("performers")
                    if isinstance(arts, list):
                        names = []
                        for a in arts:
                            if isinstance(a, dict):
                                nm = a.get("name") or a.get("title")
                                if nm:
                                    names.append(nm)
                        if names:
                            out["artists"] = ", ".join(dict.fromkeys(names))
                if "remixers" in node and isinstance(node["remixers"], list):
                    rnames = []
                    for r in node["remixers"]:
                        if isinstance(r, dict):
                            nm = r.get("name") or r.get("title")
                            if nm:
                                rnames.append(nm)
                    if rnames:
                        out["remixers"] = ", ".join(dict.fromkeys(rnames))
                if "key" in node and isinstance(node["key"], (str,)):
                    out["key"] = node["key"]
                if "bpm" in node and node["bpm"]:
                    out["bpm"] = str(node["bpm"])
                if (
                    "label" in node
                    and isinstance(node["label"], dict)
                    and node["label"].get("name")
                ):
                    out["label"] = node["label"]["name"]
                if "genres" in node and isinstance(node["genres"], list):
                    out["genres"] = ", ".join(
                        [
                            g.get("name")
                            for g in node["genres"]
                            if isinstance(g, dict) and g.get("name")
                        ]
                    )
                if "releaseDate" in node and node["releaseDate"]:
                    out["release_date"] = node["releaseDate"]
                if (
                    "release" in node
                    and isinstance(node["release"], dict)
                    and node["release"].get("title")
                ):
                    out["release_name"] = node["release"]["title"]
                for k in (
                    "track",
                    "data",
                    "props",
                    "pageProps",
                    "results",
                    "item",
                    "items",
                ):
                    v = node.get(k)
                    if v is not None:
                        dig(v)
            elif isinstance(node, list):
                for x in node:
                    dig(x)

        dig(data)
    except Exception:
        return out
    return out


@retry_with_backoff(max_retries=2, backoff_base=0.5, backoff_max=10.0, jitter=True)
def parse_track_page(
    url: str,
) -> Tuple[
    str,
    str,
    Optional[str],
    Optional[int],
    Optional[str],
    Optional[str],
    Optional[str],
    Optional[str],
    Optional[str],
]:
    """Parse a Beatport track page and extract metadata.

    Fetches and parses a Beatport track page, extracting all available metadata
    using multiple parsing strategies (JSON-LD, Next.js data, HTML scraping).

    Args:
        url: Beatport track URL to parse.

    Returns:
        Tuple containing (in order):
        - title: Track title (empty string if not found)
        - artists: Artist names, comma-separated (empty string if not found)
        - key: Musical key (None if not found)
        - release_year: Release year as integer (None if not found)
        - bpm: Beats per minute as string (None if not found)
        - label: Record label (None if not found)
        - genres: Genre names, comma-separated (None if not found)
        - release_name: Release/album name (None if not found)
        - release_date: Release date in ISO format (YYYY-MM-DD) (None if not found)

    Note:
        This function uses retry logic with exponential backoff. If parsing fails
        after all retries, returns empty/default values rather than raising exceptions.
        Design 5.11: Self-healing for stale cache - if empty result from cache, invalidate and retry once.
    """
    known = catalog_search.prefetched(url)
    if known is not None:
        # Returned by a catalog search with everything a page would give.
        return known

    if not is_beatport_url(url):
        # Never fetch a page that is not on Beatport (K1).
        return "", "", None, None, None, None, None, None, None

    for _stale_retry in range(2):
        soup = request_html(url)
        if soup is None:
            return "", "", None, None, None, None, None, None, None

        info = {}
        try:
            remember_page_artwork(url, artwork_url_from_page(soup))
        except Exception:  # noqa: BLE001 — artwork must never cost a parse
            pass
        try:
            remember_page_preview(url, sample_url_from_page(soup))
        except Exception:  # noqa: BLE001 — a preview must never cost a parse
            pass

        info.update(_parse_structured_json_ld(soup))
        if not info.get("title") or not info.get("artists"):
            info.update(_parse_next_data(soup))

        title = info.get("title") or ""
        if not title:
            title_el = soup.select_one("h1, h2")
            if title_el:
                txt = _heading_title(title_el)
                if txt and len(txt) > 2 and txt.lower() not in {"track", "title"}:
                    title = txt

        artists = info.get("artists") or ""
        if not artists:
            header = soup.select_one("h1, h2")
            header = header.parent if header else None
            for _ in range(3):
                if header and header.find("a", href=re.compile(r"^/artist/")):
                    break
                header = header.parent if header else None
            if header:
                chips = header.select('a[href^="/artist/"]')[:8]
                names = [
                    c.get_text(strip=True) for c in chips if c.get_text(strip=True)
                ]
                if names:
                    artists = ", ".join(dict.fromkeys(names))
            if not artists:
                byline = soup.find(string=re.compile(r"^\s*Artists?\s*:\s*$", re.I))
                if byline and byline.parent:
                    artists = re.sub(
                        r"Artists?:\s*",
                        "",
                        byline.parent.get_text(" ", strip=True),
                        flags=re.I,
                    )

        remixers = info.get("remixers") or ""
        if not remixers:

            def val_after_label(label_regex: str) -> Optional[str]:
                lbls = soup.find_all(string=re.compile(label_regex, re.I))
                for lab in lbls:
                    try:
                        parent = lab.find_parent()
                        val = parent.find_next_sibling() if parent else None
                        if val:
                            text = val.get_text(" ", strip=True)
                            if text:
                                return text
                    except Exception:
                        continue
                return None

            remixers = val_after_label(r"^\s*Remixers?\s*$") or ""

        title_remixers = _extract_remixer_names_from_title(title)
        if title_remixers:
            remixers = ", ".join([remixers, ", ".join(title_remixers)]).strip(", ")

        if remixers:
            a_list = _split_display_names(artists)
            r_list = _split_display_names(remixers)
            artists = (
                _merge_name_lists(a_list, r_list)
                if a_list or r_list
                else (artists or remixers)
            )

        def val_after_label(label_regex: str) -> Optional[str]:
            lbls = soup.find_all(string=re.compile(label_regex, re.I))
            for lab in lbls:
                try:
                    parent = lab.find_parent()
                    val = parent.find_next_sibling() if parent else None
                    if val:
                        text = val.get_text(" ", strip=True)
                        if text:
                            return text
                except Exception:
                    continue
            return None

        key = info.get("key") or val_after_label(r"^\s*Key\s*$")
        bpm = info.get("bpm") or val_after_label(r"^\s*BPM\s*$")
        if bpm:
            bpm = re.sub(r"[^\d.]+", "", bpm) or bpm

        label = info.get("label")
        if label is None:
            for labx in soup.select('a[href^="/label/"]'):
                label = labx.get_text(strip=True)
                if label:
                    break
            if label is None:
                label = val_after_label(r"^\s*Label\s*$")

        genres = info.get("genres")
        if genres is None:
            genre_links = soup.select('a[href^="/genre/"]')
            if genre_links:
                genres = ", ".join(
                    dict.fromkeys(
                        [
                            g.get_text(strip=True)
                            for g in genre_links
                            if g.get_text(strip=True)
                        ]
                    )
                )
            else:
                genres = val_after_label(r"^\s*Genres?\s*$")

        rel_name = info.get("release_name")
        if rel_name is None:
            rel_link = soup.select_one('a[href^="/release/"]')
            if rel_link:
                rel_name = rel_link.get_text(strip=True)
            if not rel_name:
                rel_name = val_after_label(r"^\s*Release\s*$")

        date_str = info.get("release_date") or val_after_label(
            r"(Release Date|Released)"
        )
        rel_date_iso = None
        year = None
        if date_str:
            try:
                dt = dateparser.parse(date_str, fuzzy=True)
                rel_date_iso = dt.date().isoformat() if dt else None
                year = dt.year if dt else None
            except Exception:
                year = None
        if year is None:
            meta = soup.find("meta", {"property": "music:release_date"})
            if meta and meta.get("content"):
                try:
                    ydt = dateparser.parse(meta["content"])
                    year = ydt.year
                    if not rel_date_iso:
                        rel_date_iso = ydt.date().isoformat()
                except Exception:
                    pass

        result = (
            title or "",
            artists or "",
            key,
            year,
            bpm,
            label,
            genres,
            rel_name,
            rel_date_iso,
        )
        # Design 5.11: Self-healing for stale cache - empty result from cache may indicate Beatport HTML change
        if (
            (not result[0] and not result[1])
            and get_last_cache_hit()
            and _stale_retry == 0
        ):
            if CacheInvalidation.invalidate_url(url):
                continue  # Retry fetch (cache miss will return fresh data)
        return result

    return "", "", None, None, None, None, None, None, None


_LOGGED_PROVIDER_ERRORS: set = set()


def _catalog_track_urls(idx: int, query: str, max_results: int) -> Optional[List[str]]:
    """Search the signed-in catalog, or return None when there is no sign-in.

    None sends the caller down the website/DuckDuckGo path. A search that failed
    answers an empty list and records why (``search_health``), so the track is
    reported as a failed search, never as one Beatport has nothing for.
    """
    provider = catalog_search.get_provider()
    if provider is None or not provider.available():
        return None
    backend = search_health.BACKEND_BEATPORT_API
    if search_health.is_down(backend):
        return []
    try:
        hits = provider.search(catalog_search.plain_query(query), max_results)
    except catalog_search.CatalogSearchError as exc:
        if exc.cooldown:
            # A failure that will repeat for every track: stop asking for a while.
            search_health.mark_down(backend, exc.kind, exc.detail, seconds=exc.cooldown)
        else:
            search_health.note(backend, exc.kind, exc.detail)
        vlog(idx, f"[search] catalog search failed: {exc.kind} {exc.detail}")
        return []
    except Exception as exc:  # noqa: BLE001 — a provider bug must not read as "not found"
        name = type(exc).__name__
        if name not in _LOGGED_PROVIDER_ERRORS:
            _LOGGED_PROVIDER_ERRORS.add(name)
            logger.warning(
                "Catalog search failed with %s; reporting a failed search", name
            )
        search_health.note(backend, search_health.KIND_UNAVAILABLE, name)
        return []
    catalog_search.remember(hits)
    for hit in hits:
        # What a page parse would have remembered, so previews and artwork are
        # not scraped for a track the catalog already described.
        if hit.preview_url:
            remember_page_preview(hit.url, hit.preview_url)
        if hit.artwork_url:
            remember_page_artwork(hit.url, hit.artwork_url)
    return [hit.url for hit in hits][:max_results]


def track_urls(
    idx: int,
    query: str,
    max_results: int,
    use_direct_search: Optional[bool] = None,
    fallback_to_browser: bool = False,
) -> List[str]:
    """
    Unified search function that can use direct Beatport search, DuckDuckGo, or both.

    When CUEPOINT_SKIP_BEATPORT=1 (system tests, CI), returns [] immediately to avoid
    network timeouts.

    Args:
        idx: Track index for logging
        query: Search query
        max_results: Maximum results to return
        use_direct_search: If True, use direct Beatport search; if False, use DuckDuckGo;
                          if None, use SETTINGS to decide (hybrid mode for remixes)
        fallback_to_browser: If True and other methods find many results but might miss the track,
                           try browser automation as fallback

    Returns:
        List of Beatport track URLs
    """
    if os.environ.get("CUEPOINT_SKIP_BEATPORT", "").lower() in ("1", "true", "yes"):
        return []
    fixture = beatport_fixture.active()
    if fixture is not None:
        # End-to-end tests answer from files (CLEAN-14).
        return fixture.search(query, max_results)

    # The signed-in catalog first: Beatport's website no longer answers a search.
    catalog_urls = _catalog_track_urls(idx, query, max_results)
    if catalog_urls is not None:
        return catalog_urls

    diag_enabled = bool(SETTINGS.get("TRACE") or SETTINGS.get("VERBOSE"))
    diag_steps: list[str] = []

    def _diag(msg: str) -> None:
        if diag_enabled:
            diag_steps.append(msg)
            vlog(idx, msg)

    # Check if we should use direct search
    if use_direct_search is None:
        # Auto-detect: use direct search for remix queries OR original mix queries (more reliable)
        # FIRST: Extract search terms if query has "site:beatport.com" prefix (DuckDuckGo format)
        search_terms_for_detection = query
        if "site:beatport.com" in query.lower():
            parts = query.split("site:beatport.com", 1)
            if len(parts) > 1:
                search_terms_for_detection = parts[1].strip()
                # Remove "/track" prefix if present
                if search_terms_for_detection.startswith("/track"):
                    search_terms_for_detection = search_terms_for_detection[6:].strip()
                search_terms_for_detection = search_terms_for_detection.strip()

        # Clean query for detection - remove quotes but preserve parentheses
        # (they indicate remix info)
        clean_query_for_detection = (
            search_terms_for_detection.strip('"').strip("'").strip()
        )
        # Remove quote marks but preserve parentheses
        clean_query_for_detection = (
            clean_query_for_detection.replace('"""', "")
            .replace('"', "")
            .replace("'", "")
        )
        ql = (clean_query_for_detection or "").lower()
        has_remix_keywords = (
            (" remix" in ql)
            or ("extended mix" in ql)
            or (ql.count("(") > 0 and ql.count(")") > 0)
        )
        has_original_mix = "original mix" in ql
        use_direct_search = SETTINGS.get("USE_DIRECT_SEARCH_FOR_REMIXES", True) and (
            has_remix_keywords or has_original_mix
        )

    # Global override: prefer direct Beatport search for ALL queries (not just remixes).
    # This is the most reliable mode on networks where DuckDuckGo is blocked/slow.
    if SETTINGS.get("PREFER_DIRECT_SEARCH", False):
        _diag("[search] PREFER_DIRECT_SEARCH=true -> using direct search")
        use_direct_search = True

    # If DuckDuckGo is disabled (manually or automatically), force direct search so we
    # still have a viable URL discovery path.
    if not SETTINGS.get("DDG_ENABLED", True):
        _diag("[search] DDG_ENABLED=false -> forcing direct search")
        use_direct_search = True

    if use_direct_search:
        # Try direct Beatport search with multiple methods
        try:
            # Method 1: Try API/direct HTML scraping
            # Extract just the search terms if query has "site:beatport.com" prefix
            search_query = query
            if "site:beatport.com" in query.lower():
                # Extract the part after "site:beatport.com/track" or just "site:beatport.com"
                parts = query.split("site:beatport.com", 1)
                if len(parts) > 1:
                    search_query = parts[1].strip()
                    # Remove "/track" prefix if present
                    if search_query.startswith("/track"):
                        search_query = search_query[6:].strip()
                    search_query = search_query.strip()
                    # Remove quotes for search (but preserve for browser search)
                    search_query = search_query.strip('"').strip("'").strip()
                    search_query = (
                        search_query.replace('"""', "")
                        .replace('"', "")
                        .replace("'", "")
                    )

            direct_urls = beatport_search_direct(idx, search_query, max_results)
            _diag(
                f"[search] direct search -> {len(direct_urls)} urls (max_results={max_results})"
            )
            # Clean query for remix detection - use search_query (already cleaned)
            # instead of original query
            clean_query_for_check = search_query.strip('"').strip("'").strip()
            clean_query_for_check = (
                clean_query_for_check.replace('"""', "")
                .replace('"', "")
                .replace("'", "")
            )
            ql = (clean_query_for_check or "").lower()
            is_remix_query = (
                (" remix" in ql)
                or ("extended mix" in ql)
                or (ql.count("(") > 0 and ql.count(")") > 0)
            )

            # If direct search found results, check if we need browser automation
            # for remix queries
            if direct_urls and len(direct_urls) > 0:
                # If we found some results but it's a remix query and we found
                # very few, try browser automation
                if (
                    is_remix_query
                    and len(direct_urls) < 5
                    and SETTINGS.get("USE_BROWSER_AUTOMATION", False)
                ):
                    vlog(
                        idx,
                        f"[search] Direct search found {len(direct_urls)} URLs for "
                        f"remix query, trying browser automation",
                    )
                    browser_urls = beatport_search_browser(
                        idx, search_query, max_results
                    )
                    if browser_urls:
                        _diag(
                            f"[search] browser automation -> {len(browser_urls)} urls"
                        )
                        # Merge results (browser automation finds more, prepend its results)
                        seen = set(direct_urls)
                        merged = []
                        # First add browser results (more reliable)
                        for url in browser_urls:
                            if url not in seen:
                                seen.add(url)
                                merged.append(url)
                                if len(merged) >= max_results:
                                    break
                        # Then add direct search results
                        for url in direct_urls:
                            if url not in seen:
                                seen.add(url)
                                merged.append(url)
                                if len(merged) >= max_results:
                                    break
                        vlog(
                            idx,
                            f"[search] Combined {len(merged)} URLs "
                            f"(browser {len(browser_urls)} + direct {len(direct_urls)})",
                        )
                        return merged[:max_results]

                if direct_urls:
                    return direct_urls[:max_results]

            # Method 2: Try browser automation if enabled and direct search found
            # nothing OR very few results
            # For remix queries, browser automation is critical since pages are
            # JS-rendered
            # CRITICAL: If direct search found very few results (<10) for a remix
            # query, try browser automation
            # This fixes cases like "Tighter (CamelPhat Remix) HOSH" where direct
            # search might miss the track
            if SETTINGS.get("USE_BROWSER_AUTOMATION", False):
                # If direct search found nothing, or if it's a remix query and
                # found very few results, try browser
                should_try_browser = False
                if direct_urls is None or len(direct_urls) == 0:
                    should_try_browser = True
                    vlog(
                        idx,
                        "[search] Direct search found 0 URLs, trying browser automation",
                    )
                elif is_remix_query and len(direct_urls) < 10:
                    # For remix queries, if we found <10 results, browser might
                    # find more
                    vlog(
                        idx,
                        f"[search] Direct search found only {len(direct_urls)} URLs "
                        f"for remix query, trying browser automation",
                    )
                    should_try_browser = True

                if should_try_browser:
                    # Use the cleaned search_query (without site: prefix) for
                    # browser automation
                    browser_query = (
                        search_query if "search_query" in locals() else query
                    )
                    browser_urls = beatport_search_browser(
                        idx, browser_query, max_results
                    )
                    if browser_urls:
                        _diag(
                            f"[search] browser automation -> {len(browser_urls)} urls"
                        )
                        vlog(
                            idx,
                            f"[search] Browser automation found {len(browser_urls)} URLs",
                        )
                        # If direct search also found some, merge them
                        # (browser results first, they're more reliable)
                        if direct_urls and len(direct_urls) > 0:
                            seen = set(browser_urls)
                            merged = list(browser_urls)
                            for url in direct_urls:
                                if url not in seen:
                                    seen.add(url)
                                    merged.append(url)
                                    if len(merged) >= max_results:
                                        break
                            vlog(
                                idx,
                                f"[search] Merged {len(merged)} URLs "
                                f"(browser {len(browser_urls)} + direct {len(direct_urls)})",
                            )
                            return merged[:max_results]
                        return browser_urls[:max_results]

            # If both fail, fall through to DuckDuckGo
        except ImportError:
            # beatport_search module not available, fall through to DuckDuckGo
            _diag("[search] direct search ImportError -> falling back to DDG")
            pass
        except Exception as e:
            _diag(f"[search] direct search failed: {e!r} -> falling back to DDG")
            vlog(
                idx, f"[search] direct search failed: {e!r}, falling back to DuckDuckGo"
            )

    # Fall back to DuckDuckGo
    ddg_urls = ddg_track_urls(idx, query, max_results)
    _diag(
        f"[search] ddg_track_urls -> {len(ddg_urls)} urls (max_results={max_results})"
    )

    # If DDG returns nothing for a non-direct-search query, try direct search/browser as a fallback.
    # This preserves DDG usage when it works, but prevents the "0 candidates everywhere" outcome
    # on networks where DuckDuckGo is blocked/slow.
    if not ddg_urls and not use_direct_search:
        try:
            # Reuse the same cleaning as direct search (strip site: prefix and quotes).
            fallback_query = query
            if "site:beatport.com" in query.lower():
                parts = query.split("site:beatport.com", 1)
                if len(parts) > 1:
                    fallback_query = parts[1].strip()
                    if fallback_query.startswith("/track"):
                        fallback_query = fallback_query[6:].strip()
                    fallback_query = fallback_query.strip().strip('"').strip("'")
                    fallback_query = (
                        fallback_query.replace('"""', "")
                        .replace('"', "")
                        .replace("'", "")
                    )
            direct_fallback = beatport_search_direct(idx, fallback_query, max_results)
            _diag(
                f"[search] ddg empty -> direct fallback -> {len(direct_fallback)} urls"
            )
            if direct_fallback:
                return direct_fallback[:max_results]
            if SETTINGS.get("USE_BROWSER_AUTOMATION", False):
                browser_fallback = beatport_search_browser(
                    idx, fallback_query, max_results
                )
                _diag(
                    f"[search] ddg empty -> browser fallback -> {len(browser_fallback)} urls"
                )
                if browser_fallback:
                    return browser_fallback[:max_results]
        except Exception as e:
            _diag(f"[search] ddg empty -> fallback failed: {e!r}")

    # CRITICAL: If DuckDuckGo finds many results (50+) but we're looking for a specific track,
    # try browser automation to find the exact track. This fixes cases like:
    # - "Tim Green The Night is Blue" where DDG returns 100+ results but misses the correct track
    # - Queries with artist names that might be better found via Beatport's own search
    # Only do this if:
    # 1) fallback_to_browser is True (explicit request), OR
    # 2) Query looks like an artist+title search (has space and likely artist name)
    should_try_browser = False
    if fallback_to_browser:
        should_try_browser = True
    elif len(ddg_urls) >= 50 and SETTINGS.get("USE_BROWSER_AUTOMATION", False):
        # Auto-detect artist+title queries: if query has spaces and looks like it might be
        # a specific track search (not just a title), try browser automation
        ql = (query or "").strip()
        words = ql.split()
        # If query has 2+ words and doesn't look like just a quoted title, likely artist+title
        if len(words) >= 2 and not (query.startswith('"') and query.endswith('"')):
            # Check if it's not a remix query (those already use direct search)
            if not ((" remix" in ql.lower()) or ("extended mix" in ql.lower())):
                should_try_browser = True

    if should_try_browser and SETTINGS.get("USE_BROWSER_AUTOMATION", False):
        vlog(
            idx,
            f"[search] DDG found {len(ddg_urls)} results, trying browser automation "
            f"for better accuracy",
        )
        try:
            # IMPORTANT: don't import into the local function scope here (it would shadow
            # the top-level wrapper and can cause UnboundLocalError earlier in this function).
            browser_urls = beatport_search_browser(idx, query, max_results)
            if browser_urls:
                # Merge browser results with DDG results
                # (browser is more reliable, prepend its results)
                seen = set()
                merged = []
                # First add browser results (more reliable)
                for url in browser_urls:
                    if url not in seen:
                        seen.add(url)
                        merged.append(url)
                        if len(merged) >= max_results:
                            break
                # Then add DDG results that aren't already there
                for url in ddg_urls:
                    if url not in seen:
                        seen.add(url)
                        merged.append(url)
                        if len(merged) >= max_results:
                            break
                merged_count = len(merged)
                browser_count = len(browser_urls)
                ddg_count = len(ddg_urls)
                vlog(
                    idx,
                    f"[search] Combined {merged_count} URLs "
                    f"(browser {browser_count} + DDG {ddg_count})",
                )
                return merged[:max_results]
        except ImportError:
            pass
        except Exception as e:
            vlog(idx, f"[search] Browser fallback failed: {e!r}")

    if diag_enabled and not ddg_urls:
        # High-signal summary for the "everything returned 0" case.
        vlog(
            idx,
            "[search] 0 candidates summary: "
            f"use_direct_search={use_direct_search}, "
            f"DDG_ENABLED={SETTINGS.get('DDG_ENABLED', True)}, "
            f"PREFER_DIRECT_SEARCH={SETTINGS.get('PREFER_DIRECT_SEARCH', False)}, "
            f"USE_BROWSER_AUTOMATION={SETTINGS.get('USE_BROWSER_AUTOMATION', False)}",
        )

    return ddg_urls


def _note_ddg_exception(exc: BaseException) -> None:
    """Record a DuckDuckGo error for the track being matched.

    "No results found" is DuckDuckGo's way of saying a query matched nothing, so
    it is not a failure. A rate limit is the service turning us away and repeats,
    so DuckDuckGo is skipped for a while; anything else is only noted.
    """
    text = f"{type(exc).__name__} {exc}".lower()
    if "no results" in text:
        return
    if "ratelimit" in text or "rate limit" in text or "429" in text or "403" in text:
        search_health.mark_down(
            search_health.BACKEND_DUCKDUCKGO,
            search_health.KIND_BLOCKED,
            type(exc).__name__,
        )
    else:
        search_health.note(
            search_health.BACKEND_DUCKDUCKGO,
            search_health.KIND_UNAVAILABLE,
            type(exc).__name__,
        )


def ddg_track_urls(idx: int, query: str, max_results: int) -> List[str]:
    """Enhanced search with multiple query strategies and better fallback.

    Searches for Beatport track URLs using DuckDuckGo with multiple query
    strategies and fallback mechanisms. Optimized for remix queries which
    often require more results to find the correct track.

    Args:
        idx: Track index for logging purposes.
        query: Search query string (may include quotes for exact matches).
        max_results: Maximum number of URLs to return.

    Returns:
        List of unique Beatport track URLs found. May return fewer than
        max_results if not enough matches are found.

    Note:
        - For remix queries, automatically increases max_results to improve
          discovery rate.
        - Uses multiple search strategies (quoted, unquoted, with/without
          site: prefix) to maximize results.
        - Includes fallback mechanisms for cases with few results.
        - Known issue: ddgs package (v9.9.3) may fail with IndexError due to
          DuckDuckGo HTML structure changes. Errors are handled gracefully and
          the app falls back to other search methods (direct Beatport search,
          browser automation).
    """
    # Allow users to disable DDG entirely.
    if not SETTINGS.get("DDG_ENABLED", True):
        vlog(idx, "[search] DuckDuckGo disabled - skipping DDG and using fallbacks")
        return []

    # DuckDuckGo just failed in a way that repeats: do not make every query of
    # every track wait to find that out again.
    if search_health.is_down(search_health.BACKEND_DUCKDUCKGO):
        return []

    ddg_started = time.monotonic()
    try:
        ddg_budget = float(SETTINGS.get("DDG_TOTAL_BUDGET_SEC", 12))
    except (TypeError, ValueError):
        ddg_budget = 12.0

    def _ddg_out_of_time() -> bool:
        return ddg_budget > 0 and (time.monotonic() - ddg_started) >= ddg_budget

    # Fast preflight: if we can't even establish a quick TCP connection to DuckDuckGo,
    # don't wait for ddgs/httpx timeouts. This avoids long stalls on networks where DDG
    # is blocked by VPN/firewall/DNS.
    if SETTINGS.get("DDG_PREFLIGHT_ENABLED", True):
        try:
            preflight_timeout = float(SETTINGS.get("DDG_PREFLIGHT_TIMEOUT_SEC", 1.5))
        except Exception:
            preflight_timeout = 1.5
        try:
            # DNS + TCP + TLS handshake (fast). If any step fails, skip DDG immediately.
            raw_sock = socket.create_connection(
                ("duckduckgo.com", 443), timeout=preflight_timeout
            )
            try:
                ctx = ssl.create_default_context()
                tls_sock = ctx.wrap_socket(raw_sock, server_hostname="duckduckgo.com")
                try:
                    tls_sock.settimeout(preflight_timeout)
                    # Force handshake now (some platforms defer it).
                    tls_sock.do_handshake()
                finally:
                    try:
                        tls_sock.close()
                    except Exception:
                        pass
            finally:
                try:
                    raw_sock.close()
                except Exception:
                    pass
        except Exception as e:
            # Don't auto-disable DDG globally; just skip DDG for this call.
            # This keeps behavior stable across runs and avoids noisy warnings.
            # If user wants to disable DDG entirely, they can set DDG_ENABLED=false.
            if SETTINGS.get("TRACE") or SETTINGS.get("VERBOSE"):
                logger.debug(
                    "DuckDuckGo preflight failed (network/DNS/TCP/TLS). Skipping DDG for this query. "
                    f"Reason: {e!r}"
                )
            search_health.mark_down(
                search_health.BACKEND_DUCKDUCKGO,
                search_health.KIND_NETWORK,
                type(e).__name__,
            )
            return []

    urls: List[str] = []
    mr = max_results if max_results and max_results > 0 else 60
    ql = (query or "").lower()
    # Increase max results for remix/extended queries - they often need
    # more results to find the right track
    # For exact quoted remix queries (like "Never Sleep Again (Keinemusik
    # Remix)"), increase even more
    is_exact_remix_query = (
        query.startswith('"')
        and query.endswith('"')
        and ((" remix" in ql) or ("(" in ql and ")" in ql))
    )
    if (
        (" remix" in ql)
        or ("extended mix" in ql)
        or ("re-fire" in ql)
        or ("refire" in ql)
        or ("rework" in ql)
        or ("re-edit" in ql)
        or ("(" in ql and ")" in ql)
        or re.search(r"\bstyler\b", ql)
    ):
        if is_exact_remix_query:
            mr = max(mr, 200)  # Even higher for exact quoted remix queries
        else:
            mr = max(mr, 150)  # Increased from 120 for better remix discovery

    # Try multiple search strategies - prioritize quoted/exact matches
    # For quoted queries, try quoted first (more specific)
    if query.startswith('"') and query.endswith('"'):
        # Already quoted, use as-is
        search_queries = [
            f"site:beatport.com/track {query}",
            f"site:beatport.com {query}",
        ]
    else:
        # Not quoted - try quoted version first for better precision
        search_queries = [
            f'site:beatport.com/track "{query}"',  # Quoted version first (better precision)
            f"site:beatport.com/track {query}",
            f"site:beatport.com {query}",  # Broader search last
        ]

    ddg_timeout = SETTINGS.get("DDG_TIMEOUT_SEC", 12)
    ddg_region = SETTINGS.get("DDG_REGION", "us-en")
    ddg_proxy = SETTINGS.get("DDG_PROXY", None)
    ddg_verify = SETTINGS.get("DDG_VERIFY_SSL", True)
    timed_out = False

    try:
        # CRITICAL: Wrap DDGS context manager with timeout protection
        # In packaged apps, DuckDuckGo searches can timeout and hang parallel processing
        # We need to ensure this function doesn't block indefinitely
        with DDGS(proxy=ddg_proxy, timeout=ddg_timeout, verify=ddg_verify) as ddgs:
            for search_q in search_queries:
                if _ddg_out_of_time():
                    break
                try:
                    # CRITICAL: If DuckDuckGo times out, this iterator will raise TimeoutException
                    # We catch it below and continue to next query
                    # Don't let a single timeout block all processing
                    #
                    # Note: In packaged apps, ddgs.text() may hang even if it should timeout.
                    # We rely on the exception handling below to catch any timeouts and continue.
                    # If this still hangs, the parallel processing timeout (90s) will catch it.
                    for r in ddgs.text(search_q, region=ddg_region, max_results=mr):
                        href = r.get("href") or r.get("url") or ""
                        if is_track_url(href):
                            urls.append(href)
                    # For remix queries, don't break early - we need to find specific tracks
                    # Only break early for non-remix queries with many results
                    if len(urls) >= 20 and (
                        " remix" not in ql and "extended mix" not in ql
                    ):
                        break
                except Exception as e:
                    # Handle DDGSException specifically (known issue with ddgs package parsing)

                    # Try to import DDGSException and TimeoutException to check type directly
                    try:
                        from ddgs.exceptions import DDGSException, TimeoutException

                        is_ddgs_exception = isinstance(e, DDGSException)
                        is_timeout = isinstance(e, TimeoutException)
                    except ImportError:
                        # Fallback: check by name or error message
                        is_ddgs_exception = (
                            "DDGSException" in str(type(e).__name__)
                            or "IndexError" in str(e)
                            or "list index out of range" in str(e)
                        )
                        is_timeout = (
                            "TimeoutException" in str(type(e).__name__)
                            or "timeout" in str(e).lower()
                            or "timed out" in str(e).lower()
                            or "ConnectTimeout" in str(e)
                        )

                    if is_timeout:
                        # CRITICAL: Timeout errors - these can cause parallel processing to hang
                        # In packaged apps, DuckDuckGo searches often timeout due to network/firewall issues
                        # Log at info level (not warning) since this is expected in some environments
                        # Continue to next query - don't let timeout block processing
                        timed_out = True
                        search_health.mark_down(
                            search_health.BACKEND_DUCKDUCKGO,
                            search_health.KIND_TIMEOUT,
                            type(e).__name__,
                        )
                        logger.info(
                            f"[{idx}] DuckDuckGo search timeout for {search_q!r} (will use fallback methods): {e!r}"
                        )
                        vlog(idx, f"[search] ddgs timeout (will use fallback): {e!r}")
                        # If the timeout looks like a TLS handshake/connect timeout, continuing to
                        # retry DDG is usually wasted time. Break early for this query.
                        emsg = str(e).lower()
                        if (
                            "handshake operation timed out" in emsg
                            or "connecttimeout" in emsg
                        ):
                            break
                    elif is_ddgs_exception:
                        # This is a known issue with ddgs package (v9.9.3) - DuckDuckGo HTML structure changed
                        # The package tries to parse HTML and encounters IndexError when structure differs
                        # Log at debug level to reduce noise, but still track it
                        # The app will fall back to other search methods (direct Beatport search, browser automation)
                        logger.debug(
                            f"[{idx}] DuckDuckGo search parsing error (ddgs package v9.9.3 known issue): {e!r}"
                        )
                        _note_ddg_exception(e)
                        vlog(
                            idx,
                            f"[search] ddgs parsing error (known issue, will use fallback): {e!r}",
                        )
                    else:
                        # Other errors (network, SSL, etc.) - log as warning
                        logger.warning(
                            f"[{idx}] DuckDuckGo search error for {search_q!r}: {e!r}",
                            exc_info=True,
                        )
                        _note_ddg_exception(e)
                        vlog(idx, f"[search] ddgs error for '{search_q}': {e!r}")
                    continue
    except ImportError as e:
        # ddgs package not available - this is critical!
        logger.error(
            f"[{idx}] DuckDuckGo search (ddgs) not available: {e!r}", exc_info=True
        )
        vlog(idx, f"[search] ddgs import error: {e!r}")
        return []
    except Exception as e:
        # Other errors (network, SSL, etc.)
        logger.error(f"[{idx}] DuckDuckGo search failed: {e!r}", exc_info=True)
        vlog(idx, f"[search] ddgs error: {e!r}")
        _note_ddg_exception(e)
        return []

    # Process and deduplicate URLs
    out, seen = [], set()
    for u in urls:
        if is_track_url(u) and u not in seen:
            seen.add(u)
            out.append(u)

    # A search that spent its whole budget and has nothing to show did not
    # "find nothing": it did not get an answer. Say so once, and stop asking
    # for a while, so the next queries do not each wait as long.
    if not out and _ddg_out_of_time():
        search_health.mark_down(
            search_health.BACKEND_DUCKDUCKGO,
            search_health.KIND_TIMEOUT,
            f"no answer in {ddg_budget:.0f}s",
        )

    # Enhanced fallback: when we don't find the expected track, try broader searches.
    # IMPORTANT: If DDG is timing out (especially TLS handshake/connect), don't re-enter DDGS()
    # again here — let other strategies handle it.
    try:
        LOW_TRACK_THRESHOLD = 4
        ql = (query or "").lower().strip()
        primary_tok = ql.split()[0] if ql else ""
        needs_fallback = len(out) < LOW_TRACK_THRESHOLD

        # Check if we found the primary token in any URL
        if primary_tok and len(primary_tok) >= 3:
            found_primary = any((primary_tok in u.lower()) for u in out)
            if not found_primary:
                needs_fallback = True

        # More aggressive fallback for specific cases
        if (
            needs_fallback
            and (" " in ql)
            and (not timed_out)
            and (not _ddg_out_of_time())
            and SETTINGS.get("DDG_ENABLED", True)
        ):
            extra_pages: list[str] = []

            # Try broader searches
            fallback_queries = [
                f"site:beatport.com {query}",
                f'site:beatport.com "{query}"',
                f"beatport.com {query}",
            ]

            try:
                with DDGS(
                    proxy=ddg_proxy, timeout=ddg_timeout, verify=ddg_verify
                ) as ddgs:
                    for fallback_q in fallback_queries:
                        if _ddg_out_of_time():
                            break
                        try:
                            for r in ddgs.text(
                                fallback_q, region=ddg_region, max_results=20
                            ):
                                href = r.get("href") or r.get("url") or ""
                                if is_beatport_url(href):
                                    extra_pages.append(href)
                        except Exception as e:
                            logger.debug(
                                f"[{idx}] Fallback search error for '{fallback_q}': {e!r}"
                            )
                            vlog(
                                idx,
                                f"[fallback-search] error for '{fallback_q}': {e!r}",
                            )
                            continue
            except Exception as e:
                logger.warning(f"[{idx}] Fallback DuckDuckGo search failed: {e!r}")
                vlog(idx, f"[fallback-search] ddgs error: {e!r}")

            # Process extra pages to find track links
            for page_url in extra_pages[:6]:
                if "/track/" in page_url:
                    # If it's already a track URL, add it directly
                    if is_track_url(page_url) and page_url not in seen:
                        seen.add(page_url)
                        out.append(page_url)
                    continue

                soup = request_html(page_url)
                if not soup:
                    continue

                # Look for track links
                for a in soup.select('a[href^="/track/"]'):
                    try:
                        href = a.get("href") or ""
                        if not href:
                            continue
                        full = BASE_URL + href if href.startswith("/track/") else href
                        if is_track_url(full) and full not in seen:
                            seen.add(full)
                            out.append(full)
                    except Exception:
                        continue
    except Exception as _e:
        vlog(idx, f"[fallback-release] skipped: {_e!r}")

    # Special case: if we have very few results and the query looks like a specific track,
    # try to construct potential URLs based on common Beatport patterns
    if len(out) < 3 and ql and " " in ql and not _ddg_out_of_time() and not timed_out:
        try:
            # Extract potential track name and artist from query
            parts = ql.split()
            if len(parts) >= 2:
                # Try common URL patterns
                track_name = "-".join(
                    parts[:-1]
                )  # Everything except last part (artist)
                artist_name = parts[-1]  # Last part (artist)

                # Broader searches
                broader_searches = [
                    f"site:beatport.com {track_name} {artist_name}",
                    f'site:beatport.com "{track_name}" {artist_name}',
                    f"beatport.com {track_name} {artist_name}",
                ]

                with DDGS(
                    proxy=ddg_proxy, timeout=ddg_timeout, verify=ddg_verify
                ) as ddgs:
                    for broad_q in broader_searches:
                        if _ddg_out_of_time():
                            break
                        try:
                            for r in ddgs.text(broad_q, region="us-en", max_results=10):
                                href = r.get("href") or r.get("url") or ""
                                if href and is_track_url(href) and href not in seen:
                                    seen.add(href)
                                    out.append(href)
                        except Exception as e:
                            vlog(idx, f"[broader-search] error for '{broad_q}': {e!r}")
                            continue
        except Exception as e:
            vlog(idx, f"[url-construction] error: {e!r}")

    if SETTINGS["TRACE"]:
        from cuepoint.utils.utils import tlog

        for i, u in enumerate(out, 1):
            tlog(idx, f"[cand {i}] {u}")
    return out
