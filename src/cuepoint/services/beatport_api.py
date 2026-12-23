"""The Beatport v4 catalog and playlists that Discover reads and writes.

Tracks, artists and labels by id, an artist's or label's recent tracks,
charts and a chart's tracks, genres, a label search, and playlist creation
(DISCOVER-01, DISCOVER-05, DISCOVER-06, DISCOVER-09). Every response is parsed
by ``services/beatport_catalog.py``, one shape each, into the ``Catalog*``
models that keep every id. inCrate's parsers, which guessed between several
nestings and dropped the ids, retired with it in DISCOVER-12.

The route map, established against the live API — its router answers 404 for
a path it lacks and 401 for one it has, before it checks a token:

- ``catalog/tracks/{id}/``, ``catalog/tracks/`` (filters ``artist_id``,
  ``label_id``), ``catalog/artists/{id}/``, ``catalog/labels/{id}/``,
  ``catalog/charts/{id}/tracks/``, ``my/playlists/`` and
  ``my/playlists/{id}/tracks/`` exist.
- ``catalog/artists/{id}/charts/``, ``catalog/labels/{id}/charts/``,
  ``catalog/labels/{id}/tracks/`` and the ``top-10-tracks`` routes do not.
  So there is no listing of charts by artist or by label, and nothing here
  offers one.
- Every path wants its trailing slash; without it Beatport answers 301.
"""

import hashlib
import logging
import re
import threading
import time
from datetime import date
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple

from cuepoint.exceptions.cuepoint_exceptions import BeatportAPIError
from cuepoint.services.beatport_api_models import (
    CatalogArtist,
    CatalogChart,
    CatalogLabel,
    CatalogTrack,
    Genre,
)
from cuepoint.services.beatport_api_client import (
    ERROR_UNAVAILABLE,
    BeatportApiClient,
    classify_beatport_error,
)
from cuepoint.services.beatport_catalog import (
    BEATPORT_WEB_BASE,
    catalog_date,
    catalog_text,
    page_items,
    parse_catalog_artist,
    parse_catalog_chart,
    parse_catalog_genre,
    parse_catalog_label,
    parse_catalog_track,
    positive_id,
)

_logger = logging.getLogger(__name__)

#: Beatport's largest page.
MAX_PER_PAGE = 100
#: Most pages one listing reads, so one call cannot page forever.
MAX_LISTING_PAGES = 10
#: Most pages a chart listing reads for one genre and window. A busy genre has
#: over a thousand charts a month, users' charts included, so this is only a
#: guard against a listing that never ends, not a limit a dig should meet.
MAX_CHART_PAGES = 200
#: Ids asked for in one batched track lookup.
TRACK_BATCH_SIZE = MAX_PER_PAGE

#: Where a playlist of the user's own lives on the website. No API response
#: names it; it is the page the website itself opens for a playlist.
PLAYLIST_WEB_BASE = f"{BEATPORT_WEB_BASE}/library/playlists"
_PLAYLIST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# Cache key prefixes and TTLs. The genre key is DISCOVER-09's whole listing;
# inCrate's first-page key, ``beatport_api:genres``, retired with it.
#: The artist search's unexpected shape is logged once per process.
_ARTIST_SHAPE_LOGGED = False

_CACHE_CATALOG_GENRES = "beatport_api:catalog_genres"
_CACHE_GENRES_TTL = 86400
_CACHE_LABEL_SEARCH = "beatport_api:label_search"
_CACHE_LABEL_SEARCH_TTL = 3600

#: The genres read's own budget: a page visit asks for it every time, so a
#: Beatport that does not answer must not hold the page for the client's
#: 30 s, let alone a retry of it. Every other call keeps the client's own.
GENRES_TIMEOUT_SECONDS = 8
GENRES_RETRY_ON_TIMEOUT = False
#: How long a failed genres read (``unavailable`` only) is answered again at
#: once, without asking Beatport.
GENRES_FAILURE_TTL_SECONDS = 60.0


class GenresFailureCache:
    """The last ``unavailable`` genres failure, kept for a minute.

    Only a failure the person can do nothing about but wait is kept; a
    signed-out read (``no_token``), a rejected token and a rate limit are
    asked again every time. The failure belongs to one token: a different
    token forgets it. Only a digest of the token is held, never the token.
    """

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        ttl: float = GENRES_FAILURE_TTL_SECONDS,
    ):
        self._clock = clock
        self._ttl = ttl
        self._lock = threading.Lock()
        self._failure: Optional[Tuple[float, Exception]] = None
        self._token_digest: Optional[str] = None

    @staticmethod
    def _digest(token: Any) -> str:
        return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()

    def recall(self, token: Any) -> Optional[Exception]:
        """The failure still held for ``token``, or None."""
        digest = self._digest(token)
        with self._lock:
            if digest != self._token_digest:
                self._failure = None
                self._token_digest = digest
            if self._failure is None:
                return None
            at, error = self._failure
            if self._clock() - at >= self._ttl:
                self._failure = None
                return None
            return error

    def remember(self, token: Any, error: Exception) -> None:
        """Keep ``error`` if it is Beatport's own ``unavailable`` one.

        Anything else (a parser bug, a refusal) is asked again next time.
        """
        if (
            not isinstance(error, BeatportAPIError)
            or classify_beatport_error(error) != ERROR_UNAVAILABLE
        ):
            return
        with self._lock:
            self._token_digest = self._digest(token)
            self._failure = (self._clock(), error)

    def clear(self) -> None:
        with self._lock:
            self._failure = None
            self._token_digest = None


_GENRES_FAILURE = GenresFailureCache()


def forget_genres_failure() -> None:
    """Forget a cached genres failure, so the next read asks Beatport again.

    What a new Beatport sign-in calls; a changed token forgets it by itself.
    """
    _GENRES_FAILURE.clear()


class BeatportApi:
    """The Beatport v4 catalog and playlists, over one authenticated client."""

    def __init__(
        self,
        client: BeatportApiClient,
        cache_service: Optional[Any] = None,
        genres_failure: Optional[GenresFailureCache] = None,
    ):
        self._client = client
        self._cache = cache_service
        self._genres_failure = (
            genres_failure if genres_failure is not None else _GENRES_FAILURE
        )
        # Whether ``catalog/tracks/?id=a,b,c`` answers exactly the tracks it
        # was asked for: None until a lookup has shown it, then True or False.
        self._batch_lookup: Optional[bool] = None
        self._playlist_web_urls: Dict[str, str] = {}

    def _search_label_via_catalog_search(self, name: str) -> Optional[int]:
        """Try GET /catalog/search?q=... to find labels; return first matching label id or None."""
        query = (name or "").strip()
        if not query:
            return None
        # Try catalog search endpoint (often returns relevant labels first)
        for param_q in [query, query.lower().replace(" ", "-")]:
            data = self._client.get(
                "/catalog/search", params={"q": param_q}
            ) or self._client.get("/catalog/search", params={"query": param_q})
            if data is None or not isinstance(data, dict):
                continue
            # Response may be { "labels": [...] }, { "labels": { "results": [...] } }, or { "results": [ { "type": "label", ... } ] }
            labels_raw: List[Dict[str, Any]] = []
            if "labels" in data:
                lab = data["labels"]
                if isinstance(lab, list):
                    labels_raw = [
                        r
                        for r in lab
                        if isinstance(r, dict) and r.get("id") is not None
                    ]
                elif isinstance(lab, dict) and "results" in lab:
                    labels_raw = [
                        r
                        for r in lab["results"]
                        if isinstance(r, dict) and r.get("id") is not None
                    ]
            if not labels_raw and "results" in data:
                for r in data["results"]:
                    if (
                        isinstance(r, dict)
                        and (r.get("type") == "label" or "slug" in r)
                        and r.get("id") is not None
                    ):
                        labels_raw.append(r)
            if not labels_raw:
                continue
            want_name = query.lower()
            want_slug = want_name.replace(" ", "-").replace("_", "-")
            for item in labels_raw:
                item_name = (
                    (item.get("name") or item.get("title") or "").strip().lower()
                )
                item_slug = (item.get("slug") or "").strip().lower().replace("_", "-")
                if item_name == want_name or (item_slug and item_slug == want_slug):
                    return int(item["id"])
                if want_name in item_name or item_name in want_name:
                    return int(item["id"])
            # First result if it looks like a name match (substring)
            if labels_raw:
                first_name = (
                    (labels_raw[0].get("name") or labels_raw[0].get("title") or "")
                    .strip()
                    .lower()
                )
                if want_name in first_name or first_name in want_name:
                    return int(labels_raw[0]["id"])
        return None

    def search_label_by_name(self, name: str) -> Optional[int]:
        """Resolve label name to id. Returns first match id or None. Cached 1h."""
        if not (name or "").strip():
            return None
        normalized = (name or "").strip().lower()
        cache_key = f"{_CACHE_LABEL_SEARCH}:{normalized}"
        if self._cache:
            cached = self._cache.get(cache_key)
            if cached is not None:
                _logger.info(
                    "Beatport API: search_label_by_name(%r) — cache hit, id=%s",
                    name[:50],
                    cached,
                )
                return positive_id(cached)
        _logger.info(
            "Beatport API: search_label_by_name(%r) — cache miss, fetching", name[:50]
        )
        # Prefer catalog search endpoint (returns relevant labels for the query)
        search_id = self._search_label_via_catalog_search(name)
        if search_id is not None:
            _logger.info(
                "Beatport API: search_label_by_name(%r) — found via /catalog/search, id=%s",
                name[:50],
                search_id,
            )
            if self._cache:
                self._cache.set(cache_key, search_id, ttl=_CACHE_LABEL_SEARCH_TTL)
            return search_id
        query = name.strip()
        raw_list: List[Dict[str, Any]] = []
        page = 1
        per_page = 50
        total_count: Optional[int] = None
        max_pages = 15  # fetch up to 15 pages (e.g. 750 results) to find a match
        while page <= max_pages:
            data = self._client.get(
                "/catalog/labels",
                params={"q": query, "per_page": per_page, "page": page},
            ) or self._client.get(
                "/labels",
                params={"q": query, "per_page": per_page, "page": page},
            )
            if data is None:
                if page == 1:
                    _logger.info(
                        "Beatport API: search_label_by_name(%r) — API returned no data",
                        name[:50],
                    )
                    if self._cache:
                        self._cache.set(cache_key, None, ttl=_CACHE_LABEL_SEARCH_TTL)
                    return None
                break
            if isinstance(data, dict) and page == 1:
                total_count = data.get("count")
                _logger.info(
                    "Beatport API: search_label_by_name(%r) — response count=%s, page=%s, per_page=%s",
                    name[:50],
                    total_count,
                    data.get("page"),
                    data.get("per_page"),
                )
            results = (
                data
                if isinstance(data, list)
                else (
                    data.get("labels") or data.get("results") or data.get("data") or []
                )
            )
            if isinstance(results, dict):
                results = results.get("labels", results.get("items", []))
            page_items = [
                r
                for r in (results if isinstance(results, list) else [])
                if isinstance(r, dict) and r.get("id") is not None
            ]
            if not page_items:
                break
            raw_list.extend(page_items)
            if page == 1 and raw_list:
                first = raw_list[0]
                _logger.info(
                    "Beatport API: search_label_by_name(%r) — first result name=%r, slug=%r",
                    name[:50],
                    first.get("name"),
                    first.get("slug"),
                )
            # If we have enough to find a match, or no more pages, stop fetching
            if len(page_items) < per_page:
                break
            if total_count is not None and len(raw_list) >= total_count:
                break
            page += 1
            _logger.debug(
                "Beatport API: search_label_by_name(%r) — fetching page %s (%s items so far)",
                name[:50],
                page,
                len(raw_list),
            )
        if not raw_list:
            _logger.info(
                "Beatport API: search_label_by_name(%r) — API returned 0 label items after %s page(s)",
                name[:50],
                page,
            )
            if self._cache:
                self._cache.set(cache_key, None, ttl=_CACHE_LABEL_SEARCH_TTL)
            return None
        want_name = (name or "").strip().lower()
        want_slug = want_name.replace(" ", "-").replace("_", "-")

        # Normalize for flexible match: remove punctuation like ":", collapse spaces
        def _norm(s: str) -> str:
            s = (s or "").strip().lower()
            for c in ".:-_":
                s = s.replace(c, " ")
            return " ".join(s.split())

        want_norm = _norm(want_name)
        for item in raw_list:
            item_name = (item.get("name") or item.get("title") or "").strip().lower()
            label_id = int(item["id"])
            if item_name == want_name:
                if self._cache:
                    self._cache.set(cache_key, label_id, ttl=_CACHE_LABEL_SEARCH_TTL)
                return label_id
        for item in raw_list:
            item_slug = (item.get("slug") or "").strip().lower().replace("_", "-")
            if item_slug and want_slug and item_slug == want_slug:
                label_id = int(item["id"])
                if self._cache:
                    self._cache.set(cache_key, label_id, ttl=_CACHE_LABEL_SEARCH_TTL)
                return label_id
        # Try slug-style query (e.g. "nothing-but") to get canonical label
        if want_slug != want_name:
            data2 = self._client.get(
                "/catalog/labels", params={"q": want_slug}
            ) or self._client.get("/labels", params={"q": want_slug})
            if data2:
                results2 = (
                    data2
                    if isinstance(data2, list)
                    else (
                        data2.get("labels")
                        or data2.get("results")
                        or data2.get("data")
                        or []
                    )
                )
                if isinstance(results2, dict):
                    results2 = results2.get("labels", results2.get("items", []))
                for item in results2 if isinstance(results2, list) else []:
                    if not isinstance(item, dict) or item.get("id") is None:
                        continue
                    item_slug = (
                        (item.get("slug") or "").strip().lower().replace("_", "-")
                    )
                    item_name = (
                        (item.get("name") or item.get("title") or "").strip().lower()
                    )
                    if item_slug == want_slug or item_name == want_name:
                        label_id = int(item["id"])
                        if self._cache:
                            self._cache.set(
                                cache_key, label_id, ttl=_CACHE_LABEL_SEARCH_TTL
                            )
                        return label_id
        # Substring match (either direction)
        for item in raw_list:
            item_name = (item.get("name") or item.get("title") or "").strip().lower()
            label_id = int(item["id"])
            if want_name in item_name or item_name in want_name:
                if self._cache:
                    self._cache.set(cache_key, label_id, ttl=_CACHE_LABEL_SEARCH_TTL)
                return label_id
        # Normalized match (e.g. "d:vision" vs "d vision" or "dvision")
        for item in raw_list:
            item_name = (item.get("name") or item.get("title") or "").strip().lower()
            item_norm = _norm(item_name)
            label_id = int(item["id"])
            if (
                want_norm == item_norm
                or want_norm in item_norm
                or item_norm in want_norm
            ):
                if self._cache:
                    self._cache.set(cache_key, label_id, ttl=_CACHE_LABEL_SEARCH_TTL)
                return label_id
        # Single result fallback: when API returns exactly one label for the query, use it
        if len(raw_list) == 1:
            label_id = int(raw_list[0]["id"])
            item_name = (
                raw_list[0].get("name") or raw_list[0].get("title") or ""
            ).strip()
            _logger.info(
                "Beatport API: search_label_by_name(%r) — no exact match, using single result id=%s name=%r",
                name[:50],
                label_id,
                item_name[:40],
            )
            if self._cache:
                self._cache.set(cache_key, label_id, ttl=_CACHE_LABEL_SEARCH_TTL)
            return label_id
        _logger.info(
            "Beatport API: search_label_by_name(%r) — no match among %s results (sample: %s)",
            name[:50],
            len(raw_list),
            [(r.get("name") or r.get("title") or r.get("id")) for r in raw_list[:5]],
        )
        if self._cache:
            self._cache.set(cache_key, None, ttl=_CACHE_LABEL_SEARCH_TTL)
        return None

    # --- Catalog (DISCOVER-01) -------------------------------------------------

    def require_token(self) -> None:
        """Refuse, as ``no_token``, when no token is configured (DISCOVER-04).

        Raises:
            BeatportAPIError: Classified ``no_token`` by
                ``classify_beatport_error``.
        """
        self._client.require_token()

    def get_track(
        self,
        track_id: int,
        timeout: Optional[float] = None,
        retry_on_timeout: bool = True,
        wait_on_rate_limit: bool = True,
    ) -> Optional[CatalogTrack]:
        """One catalog track by id, or None when Beatport has no such track.

        ``timeout``, ``retry_on_timeout`` and ``wait_on_rate_limit`` are passed
        to the client for this read only; left alone, the read has the client's
        own budget.
        """
        tid = positive_id(track_id)
        if tid is None:
            return None
        return parse_catalog_track(
            self._read(
                f"/catalog/tracks/{tid}/", timeout, retry_on_timeout, wait_on_rate_limit
            )
        )

    def _read(
        self,
        path: str,
        timeout: Optional[float],
        retry_on_timeout: bool,
        wait_on_rate_limit: bool,
    ) -> Any:
        """One GET with this read's own budget; the client's own when none is given."""
        if timeout is None and retry_on_timeout and wait_on_rate_limit:
            return self._client.get(path)
        options: Dict[str, Any] = {
            "timeout": timeout,
            "retry_on_timeout": retry_on_timeout,
        }
        if not wait_on_rate_limit:
            options["wait_on_rate_limit"] = False
        return self._client.get(path, **options)

    def get_tracks(self, track_ids: Iterable[int]) -> List[CatalogTrack]:
        """Catalog tracks by id, in the order asked, leaving out any not found.

        Asks ``catalog/tracks/?id=a,b,c`` for up to :data:`TRACK_BATCH_SIZE` at
        a time, and checks the answer rather than trusting the filter: a batch
        that returns a track it was not asked for, or leaves out one that a
        single lookup finds, means the filter is not what it seems, and every
        lookup from then on is one request per track. Errors are raised, so a
        caller counting failures (DISCOVER-04) sees each one.
        """
        wanted: List[int] = []
        seen: set = set()
        for raw in track_ids:
            tid = positive_id(raw)
            if tid is not None and tid not in seen:
                seen.add(tid)
                wanted.append(tid)
        found: Dict[int, CatalogTrack] = {}
        for start in range(0, len(wanted), TRACK_BATCH_SIZE):
            chunk = wanted[start : start + TRACK_BATCH_SIZE]
            batch = self._get_tracks_batch(chunk) if len(chunk) > 1 else None
            if batch is None:
                batch = {}
                for tid in chunk:
                    track = self.get_track(tid)
                    if track is not None:
                        batch[tid] = track
            found.update(batch)
        return [found[tid] for tid in wanted if tid in found]

    def _get_tracks_batch(self, chunk: List[int]) -> Optional[Dict[int, CatalogTrack]]:
        """One batched lookup, or None when batching cannot be trusted."""
        if self._batch_lookup is False:
            return None
        try:
            data = self._client.get(
                "/catalog/tracks/",
                params={"id": ",".join(str(t) for t in chunk), "per_page": len(chunk)},
            )
        except BeatportAPIError as e:
            if e.status_code == 400:
                self._stop_batching("refused the id filter (400)")
                return None
            raise
        items, _ = page_items(data)
        found: Dict[int, CatalogTrack] = {}
        for item in items:
            track = parse_catalog_track(item)
            if track is not None:
                found[track.id] = track
        asked = set(chunk)
        if any(tid not in asked for tid in found):
            self._stop_batching("answered tracks it was not asked for")
            return None
        if self._batch_lookup is None:
            missing = [tid for tid in chunk if tid not in found]
            if missing and self.get_track(missing[0]) is not None:
                self._stop_batching("left out a track a single lookup finds")
                return None
            if found:
                self._batch_lookup = True
        return found

    def _stop_batching(self, reason: str) -> None:
        _logger.warning(
            "Beatport API: batched track lookup %s; looking tracks up one at a time",
            reason,
        )
        self._batch_lookup = False

    def get_artist(
        self,
        artist_id: int,
        timeout: Optional[float] = None,
        retry_on_timeout: bool = True,
        wait_on_rate_limit: bool = True,
    ) -> Optional[CatalogArtist]:
        """One artist by id, or None when Beatport has no such artist.

        The options are those of :meth:`get_track`.
        """
        aid = positive_id(artist_id)
        if aid is None:
            return None
        return parse_catalog_artist(
            self._read(
                f"/catalog/artists/{aid}/",
                timeout,
                retry_on_timeout,
                wait_on_rate_limit,
            )
        )

    def get_label(
        self,
        label_id: int,
        timeout: Optional[float] = None,
        retry_on_timeout: bool = True,
        wait_on_rate_limit: bool = True,
    ) -> Optional[CatalogLabel]:
        """One label by id, or None when Beatport has no such label.

        The options are those of :meth:`get_track`.
        """
        lid = positive_id(label_id)
        if lid is None:
            return None
        return parse_catalog_label(
            self._read(
                f"/catalog/labels/{lid}/", timeout, retry_on_timeout, wait_on_rate_limit
            )
        )

    def playlist_track_ids(
        self, playlist_id: str, max_pages: int = MAX_LISTING_PAGES
    ) -> Optional[List[int]]:
        """The Beatport track ids already in one of the user's playlists.

        Each item of ``my/playlists/{id}/tracks/`` names its track in a ``track``
        object. A listing whose items do not (the shape is not in DISCOVER-01's
        recording) answers None: the caller then knows it could not tell, and
        does not guess from an item's own id, which is not a track's.

        Raises:
            ValueError: If ``playlist_id`` is not a Beatport playlist id.
        """
        if not _PLAYLIST_ID_RE.match(str(playlist_id)):
            raise ValueError("That is not a Beatport playlist id")
        found: List[int] = []
        for item in self._paginate(
            f"my/playlists/{playlist_id}/tracks/", {"per_page": MAX_PER_PAGE}, max_pages
        ):
            track = item.get("track")
            track_id = positive_id(track.get("id")) if isinstance(track, dict) else None
            if track_id is None:
                _logger.warning(
                    "Beatport API: a playlist's track listing has no track object; "
                    "cannot tell which tracks are in it"
                )
                return None
            found.append(track_id)
        return found

    def search_artist_by_name(self, name: str) -> Optional[int]:
        """An artist's Beatport id by exact name, or None (Discover groups).

        Asks ``catalog/search`` and reads its ``artists`` list; only an artist
        whose name has the same key as the one asked for counts, so a near name
        is never taken for the artist. The shape of the ``artists`` list is not
        in DISCOVER-01's recording, so any other shape answers None rather than
        a guess.
        """
        from cuepoint.core.entity_names import name_key

        query = (name or "").strip()
        if not query:
            return None
        data = self._client.get("/catalog/search", params={"q": query})
        if not isinstance(data, dict):
            return None
        listed = data.get("artists")
        items = listed.get("results") if isinstance(listed, dict) else listed
        if not isinstance(items, list):
            global _ARTIST_SHAPE_LOGGED
            if not _ARTIST_SHAPE_LOGGED:
                _ARTIST_SHAPE_LOGGED = True
                _logger.warning(
                    "Beatport API: catalog/search has no artists list (keys: %s); "
                    "artists are not found by name",
                    sorted(data)[:10],
                )
            return None
        want = name_key(query)
        for item in items:
            artist = parse_catalog_artist(item)
            if artist is not None and name_key(artist.name) == want:
                return artist.id
        return None

    def search_names(
        self, query: str, limit: int = 20
    ) -> Tuple[List[CatalogArtist], List[CatalogLabel]]:
        """Artists and labels whose names match ``query``, in Beatport's order.

        One ``catalog/search`` request. Its answer is read defensively, as
        :meth:`search_artist_by_name` and the label search read it: each of
        ``artists`` and ``labels`` may be a list or ``{"results": [...]}``, or
        both may come as ``{"results": [...]}`` items with a ``type``. An item
        that is not a usable artist or label is left out, so an answer of
        another shape is no names, never a guess. At most ``limit`` of each.
        Raises as the client does (no token, a refusal).
        """
        text = (query or "").strip()
        if not text:
            return [], []
        data = self._client.get("/catalog/search", params={"q": text})
        if not isinstance(data, dict):
            return [], []

        def items(key: str, kind: str) -> List[Any]:
            listed = data.get(key)
            if isinstance(listed, dict):
                listed = listed.get("results")
            if isinstance(listed, list):
                return listed
            mixed = data.get("results")
            if isinstance(mixed, list):
                return [
                    item
                    for item in mixed
                    if isinstance(item, dict) and item.get("type") == kind
                ]
            return []

        artists: List[CatalogArtist] = []
        labels: List[CatalogLabel] = []
        seen_artists: set = set()
        seen_labels: set = set()
        for item in items("artists", "artist"):
            artist = parse_catalog_artist(item)
            if artist is not None and artist.id not in seen_artists:
                seen_artists.add(artist.id)
                artists.append(artist)
        for item in items("labels", "label"):
            label = parse_catalog_label(item)
            if label is not None and label.id not in seen_labels:
                seen_labels.add(label.id)
                labels.append(label)
        return artists[: max(0, int(limit))], labels[: max(0, int(limit))]

    def my_playlists(self, max_pages: int = MAX_LISTING_PAGES) -> List[Tuple[str, str]]:
        """The user's own Beatport playlists, as ``(id, name)``, in Beatport's order.

        ``my/playlists/`` is listed as every v4 listing is; an item with no
        usable id or name is left out. Raises as the client does.
        """
        found: List[Tuple[str, str]] = []
        seen: set = set()
        for item in self._paginate(
            "my/playlists/", {"per_page": MAX_PER_PAGE}, max_pages
        ):
            playlist_id = str(item.get("id") if item.get("id") is not None else "")
            name = catalog_text(item.get("name"))
            if _PLAYLIST_ID_RE.match(playlist_id) and name and playlist_id not in seen:
                seen.add(playlist_id)
                found.append((playlist_id, name))
        return found

    def artist_tracks(
        self,
        artist_id: int,
        since: date,
        until: Optional[date] = None,
        max_pages: int = MAX_LISTING_PAGES,
    ) -> List[CatalogTrack]:
        """An artist's tracks released from ``since`` to ``until``, newest first."""
        return self._recent_tracks("artist_id", artist_id, since, until, max_pages)

    def label_tracks(
        self,
        label_id: int,
        since: date,
        until: Optional[date] = None,
        max_pages: int = MAX_LISTING_PAGES,
    ) -> List[CatalogTrack]:
        """A label's tracks released from ``since`` to ``until``, newest first."""
        return self._recent_tracks("label_id", label_id, since, until, max_pages)

    def charts(
        self,
        genre_id: Optional[int],
        since: date,
        until: date,
        max_pages: int = MAX_CHART_PAGES,
        on_page: Optional[Callable[[], None]] = None,
        on_cut: Optional[Callable[[], None]] = None,
    ) -> List[CatalogChart]:
        """Charts published from ``since`` to ``until``, newest first (DISCOVER-05).

        Asks ``catalog/charts/`` with ``publish_date=since:until`` — a filter
        DISCOVER-01's recording showed Beatport applies — and ``genre_id``,
        which the recording did not test. Both are applied here as well, as
        ``_recent_tracks`` applies its window, so the answer is right whether
        or not Beatport honours them: a chart dated outside the window, or
        naming genres none of which is ``genre_id``, is left out. A chart
        with no date or no genres is kept, as the filtered listing gave it.

        ``on_page`` is called after each page, and may raise to stop reading;
        ``on_cut`` is called when ``max_pages`` left charts unread.
        """
        first, last = since.isoformat(), until.isoformat()
        params: Dict[str, Any] = {
            "publish_date": f"{first}:{last}",
            "per_page": MAX_PER_PAGE,
        }
        wanted_genre = positive_id(genre_id) if genre_id is not None else None
        if wanted_genre is not None:
            params["genre_id"] = wanted_genre
        charts: List[CatalogChart] = []
        seen: set = set()
        for item in self._paginate(
            "/catalog/charts/", params, max_pages, on_page=on_page, on_cut=on_cut
        ):
            chart = parse_catalog_chart(item)
            if chart is None or chart.id in seen:
                continue
            seen.add(chart.id)
            if chart.publish_date is not None and not (
                first <= chart.publish_date <= last
            ):
                continue
            if (
                wanted_genre is not None
                and chart.genre_ids
                and wanted_genre not in chart.genre_ids
            ):
                continue
            charts.append(chart)
        charts.sort(key=lambda c: c.publish_date or "", reverse=True)
        return charts

    def genres(self, max_pages: int = MAX_LISTING_PAGES) -> List[Genre]:
        """Every genre on ``catalog/genres/``, each once, in Beatport's order.

        What a Discover run's genre picker offers (DISCOVER-09): every page,
        through the parser every catalog read uses, kept for a day. Raises as
        the client does, so a caller can say why there are none.

        The read has its own short timeout and is not retried at one, and an
        ``unavailable`` failure is answered again for a minute without asking
        Beatport (a signed-out ``no_token`` never is).
        """
        if self._cache:
            cached = self._cache.get(_CACHE_CATALOG_GENRES)
            if isinstance(cached, list):
                return list(cached)
        token = getattr(self._client, "access_token", "")
        failed = self._genres_failure.recall(token)
        if failed is not None:
            raise failed.with_traceback(None)
        # Stand-ins for the client in tests take no such options.
        options: Optional[Dict[str, Any]] = (
            {
                "timeout": GENRES_TIMEOUT_SECONDS,
                "retry_on_timeout": GENRES_RETRY_ON_TIMEOUT,
            }
            if isinstance(self._client, BeatportApiClient)
            else None
        )
        genres: List[Genre] = []
        seen: set = set()
        try:
            for item in self._paginate(
                "/catalog/genres/", {"per_page": MAX_PER_PAGE}, max_pages, options
            ):
                genre = parse_catalog_genre(item)
                if genre is not None and genre.id not in seen:
                    seen.add(genre.id)
                    genres.append(genre)
        except Exception as exc:  # noqa: BLE001 — remembered, then raised as is
            self._genres_failure.remember(token, exc)
            raise
        if self._cache and genres:
            self._cache.set(_CACHE_CATALOG_GENRES, genres, ttl=_CACHE_GENRES_TTL)
        return genres

    def chart_tracks(
        self, chart_id: int, max_pages: int = MAX_LISTING_PAGES
    ) -> List[CatalogTrack]:
        """Every track of a chart, in chart order, with its ids."""
        cid = positive_id(chart_id)
        if cid is None:
            return []
        tracks: List[CatalogTrack] = []
        seen: set = set()
        for item in self._paginate(
            f"/catalog/charts/{cid}/tracks/", {"per_page": MAX_PER_PAGE}, max_pages
        ):
            track = parse_catalog_track(item)
            if track is not None and track.id not in seen:
                seen.add(track.id)
                tracks.append(track)
        return tracks

    def _recent_tracks(
        self,
        filter_name: str,
        entity_id: int,
        since: date,
        until: Optional[date],
        max_pages: int,
    ) -> List[CatalogTrack]:
        """``catalog/tracks/`` filtered to one artist or label and a date window.

        The window is also applied here, and the listing stops at the first
        page published before it, so the answer is right whether or not
        Beatport applies the date filter itself. Tracks are kept by release
        date; the paging stops by publish date, the date Beatport sorts by.
        """
        eid = positive_id(entity_id)
        if eid is None:
            return []
        end = until or date.today()
        first, last = since.isoformat(), end.isoformat()
        params = {
            filter_name: eid,
            "publish_date": f"{first}:{last}",
            "order_by": "-publish_date",
            "per_page": MAX_PER_PAGE,
        }
        tracks: List[CatalogTrack] = []
        seen: set = set()
        for page in self._paginate_pages("/catalog/tracks/", params, max_pages):
            published = 0
            published_older = 0
            for item in page:
                # Beatport sorts by publish date, so the paging stops by it; the
                # tracks kept are still those released in the window (Z2).
                pub = catalog_date(item.get("publish_date"))
                if pub is not None:
                    published += 1
                    if pub < first:
                        published_older += 1
                track = parse_catalog_track(item)
                if track is None or track.id in seen:
                    continue
                if track.release_date is not None:
                    if track.release_date < first or track.release_date > last:
                        continue
                seen.add(track.id)
                tracks.append(track)
            if published and published_older == published:
                break
        return tracks

    def _paginate(
        self,
        path: str,
        params: Dict[str, Any],
        max_pages: int,
        request_options: Optional[Dict[str, Any]] = None,
        on_page: Optional[Callable[[], None]] = None,
        on_cut: Optional[Callable[[], None]] = None,
    ) -> Iterator[Dict[str, Any]]:
        for page in self._paginate_pages(
            path, params, max_pages, request_options, on_page, on_cut
        ):
            yield from page

    def _paginate_pages(
        self,
        path: str,
        params: Dict[str, Any],
        max_pages: int,
        request_options: Optional[Dict[str, Any]] = None,
        on_page: Optional[Callable[[], None]] = None,
        on_cut: Optional[Callable[[], None]] = None,
    ) -> Iterator[List[Dict[str, Any]]]:
        """Each page of a v4 listing, until ``next`` is null or the cap is hit."""
        for number in range(1, max(0, max_pages) + 1):
            data = self._client.get(
                path, params={**params, "page": number}, **(request_options or {})
            )
            items, has_next = page_items(data)
            if items:
                yield items
            if not items or not has_next:
                return
            if on_page is not None:
                on_page()
        if on_cut is not None:
            on_cut()
        _logger.info(
            "Beatport API: %s stopped at the %s-page cap with more pages left",
            path,
            max_pages,
        )

    # --- Playlists ------------------------------------------------------------

    def create_playlist(self, name: str) -> Optional[str]:
        """Create a playlist for the current user. Returns playlist id or None."""
        if not (name or "").strip():
            return None
        post = getattr(self._client, "post", None)
        if not callable(post):
            return None
        try:
            data = post("my/playlists/", json={"name": (name or "").strip()})
            if data is None or not isinstance(data, dict):
                return None
            pid = data.get("id")
            if pid is None or not _PLAYLIST_ID_RE.match(str(pid)):
                return None
            web_url = catalog_text(data.get("url"))
            if web_url.startswith(f"{BEATPORT_WEB_BASE}/"):
                self._playlist_web_urls[str(pid)] = web_url
            return str(pid)
        except BeatportAPIError:
            raise
        except Exception as e:
            _logger.warning("create_playlist failed: %s", e)
            return None

    def add_track_to_playlist(self, playlist_id: str, track_id: int) -> None:
        """Add a track to a playlist. Raises on failure."""
        post = getattr(self._client, "post", None)
        if not callable(post):
            raise RuntimeError("API client does not support POST")
        if not _PLAYLIST_ID_RE.match(str(playlist_id)):
            raise ValueError(f"Not a Beatport playlist id: {playlist_id!r}")
        post(f"my/playlists/{playlist_id}/tracks/", json={"track_id": int(track_id)})

    def playlist_url(self, playlist_id: str) -> Optional[str]:
        """The www.beatport.com page of one of the user's playlists.

        The create response's own URL when it carried a website one, otherwise
        the page the website itself opens for a playlist.
        """
        pid = str(playlist_id or "")
        if not _PLAYLIST_ID_RE.match(pid):
            return None
        return self._playlist_web_urls.get(pid) or f"{PLAYLIST_WEB_BASE}/{pid}"
