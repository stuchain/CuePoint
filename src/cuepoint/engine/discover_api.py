#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Discover over the wire (DISCOVER-09).

DISCOVER-04 to DISCOVER-08 built ownership and identity, discovery runs, the
wantlist and the playlist push, Artist and Label pages, and Similar Tracks.
This module is how the renderer reaches all of them. Every route lives under
``/api/v1/discover/``, and nothing here is called ``incrate``: inCrate's routes
stayed beside these until DISCOVER-12 retired them, and now answer 404.

The routes
----------
Reads are GETs, so a table redrawing itself can repeat one safely; everything
that changes something is a POST to an action path, as ``server.py`` speaks.

- ``GET options`` — what a "New run" panel needs: whether a Beatport token is
  configured and whether Beatport took it, the genres, the library's artist
  and label facets with counts, a run's defaults, how many owned tracks a
  resolve would read, and the engine's limits.
- ``GET runs`` (a window of kept runs, newest first, with the total),
  ``GET runs/{id}`` (one run's header and the scope it resolved),
  ``GET runs/{id}/tracks`` (a window of what it found, with the owned filter
  and the hidden count), ``POST runs/start``, ``POST runs/{id}/continue`` (a
  run that stopped partway picks up where it stopped, as the same run) and
  ``POST runs/{id}/delete``.
- ``GET runs/{id}/groups`` — the run's results as rows of cards (charts,
  artists, labels), with counts; ``GET runs/{id}/groups/tracks`` (a window of
  the merged tracks of one or more cards), ``GET runs/{id}/groups/summary``
  (how many tracks some ticked cards hold, and how many are owned) and
  ``GET runs/{id}/art`` (a card's picture as a guarded thumbnail, base64: the
  renderer never receives Beatport's URL, DEC-076). A run stored before cards
  existed answers ``grouped: false`` and reads as one list.
- ``GET playlists`` — the user's own Beatport playlists, to add to one.
- ``GET wantlist`` and ``POST wantlist/add``, ``/remove``, ``/note`` and
  ``/bought``.
- ``POST playlist/start`` — by explicit ids, or by a run and its owned filter,
  in which case the run's visible tracks are gathered here rather than from
  whatever the renderer happened to load (DISCOVER-06's second binding note).
- ``POST resolve/start`` — DISCOVER-04's resolve job, its one caller.
- ``GET entity`` and ``GET entity/beatport`` — an Artist or Label page's
  library half and its Beatport half (DISCOVER-07).
- ``GET entity/art`` — an artist's or label's picture by Beatport id, as a guarded
  thumbnail, base64, or null (DEC-318; the renderer never receives Beatport's URL,
  DEC-076). It may ask Beatport once for a name nothing has named a picture for;
  the lists that carry ``has_art`` never do.
- ``GET follows``, ``GET follows/suggestions`` and ``GET follows/feed`` — the
  followed artists and labels, the library's names worth following, and what
  they released since the user last looked, or in a period (``since`` and
  ``until``, dates); all from the cache. ``GET follows/search`` asks Beatport
  once for artists and labels by name, to follow. ``POST
  follows/add``, ``/remove``, ``/seen`` and ``/check/start`` (a job that reads
  Beatport) change them. ``GET entity`` also says ``followable`` and
  ``followed``.
- ``GET similar`` — a seed's suggestions, within the Library's own scope
  parameters (DISCOVER-08).

The three job starts answer **202** with the job's identity, as every job route
does; progress, cancel and the result are the job routes' (``/api/v1/jobs/*``).

What a request may say
----------------------
A key a route does not take is refused, naming it and what the route does take,
as the Rekordbox export refuses one: a mistyped option silently ignored is a
different request from the one sent. A query parameter given twice is refused
for the same reason. Numbers are whole numbers written plainly; a boolean in a
query string is ``true`` or ``false``.

Refusals, typed
---------------
A refusal a person can act on carries its code, and the Beatport ones their
class, so the renderer can draw the right next step rather than match a
sentence (EXPORT-06's rule, and DEC-098's):

- ``BEATPORT_REFUSED`` with ``reason`` — DISCOVER-01's class: ``no_token``,
  ``rejected`` or ``forbidden`` (409), ``rate_limited`` (429, with
  ``retry_after`` when Beatport said), ``unavailable`` (502).
- ``DISCOVER_BUSY`` (409) — a discovery, push or resolve of the same kind is
  running, with its ``job_id`` and ``job_type`` to follow.
- ``DISCOVERY_RUN_NOT_FOUND`` (404), ``DISCOVERY_RUN_RUNNING`` (409, a run
  cannot be deleted until it ends), ``TRACK_NOT_FOUND`` (404, a seed that is
  not in the library).
- ``INVALID_REQUEST`` (400) — a body, a parameter or a value the services
  refuse, in their words.
- 503 when a service cannot be resolved; 500 for anything unrecognized. Those
  two are not refusals: nothing a person does changes them.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from cuepoint.engine.api_errors import (
    MAX_ID,
    ApiError,
    bad_request,
    error_payload,
    loads_json,
    not_found,
)
from cuepoint.engine.revisions import DISCOVER, LIBRARY, revision_cache
from cuepoint.models.filter_rule import FilterRuleError

_logger = logging.getLogger(__name__)

PREFIX = "/api/v1/discover/"

OPTIONS_PATH = PREFIX + "options"
RUNS_PATH = PREFIX + "runs"
RUN_START_PATH = PREFIX + "runs/start"
WANTLIST_PATH = PREFIX + "wantlist"
WANTLIST_ADD_PATH = PREFIX + "wantlist/add"
WANTLIST_REMOVE_PATH = PREFIX + "wantlist/remove"
WANTLIST_NOTE_PATH = PREFIX + "wantlist/note"
WANTLIST_BOUGHT_PATH = PREFIX + "wantlist/bought"
PLAYLIST_START_PATH = PREFIX + "playlist/start"
RESOLVE_START_PATH = PREFIX + "resolve/start"
ENTITY_PATH = PREFIX + "entity"
ENTITY_BEATPORT_PATH = PREFIX + "entity/beatport"
ENTITY_ART_PATH = PREFIX + "entity/art"
FOLLOWS_PATH = PREFIX + "follows"
FOLLOWS_SUGGESTIONS_PATH = PREFIX + "follows/suggestions"
FOLLOWS_FEED_PATH = PREFIX + "follows/feed"
FOLLOWS_SEARCH_PATH = PREFIX + "follows/search"
FOLLOWS_ADD_PATH = PREFIX + "follows/add"
FOLLOWS_REMOVE_PATH = PREFIX + "follows/remove"
FOLLOWS_SEEN_PATH = PREFIX + "follows/seen"
FOLLOWS_CHECK_START_PATH = PREFIX + "follows/check/start"
SIMILAR_PATH = PREFIX + "similar"
PLAYLISTS_PATH = PREFIX + "playlists"

#: A run's own routes. The id is matched loosely and read strictly, so
#: ``runs/abc`` is refused as a bad id rather than answered as an unknown path.
_RUN_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)$")
_RUN_TRACKS_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/tracks$")
_RUN_DELETE_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/delete$")
_RUN_CONTINUE_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/continue$")
_RUN_GROUPS_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/groups$")
_RUN_GROUP_TRACKS_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/groups/tracks$")
_RUN_GROUP_SUMMARY_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/groups/summary$")
_RUN_ART_ROUTE = re.compile(r"^/api/v1/discover/runs/([^/]+)/art$")
_TRACK_ART_ROUTE = re.compile(r"^/api/v1/discover/tracks/([^/]+)/art$")

#: The refusal codes a caller can branch on. Named here and in the client,
#: and a test compares the two.
BEATPORT_REFUSED = "BEATPORT_REFUSED"
INVALID_REQUEST = "INVALID_REQUEST"
DISCOVER_BUSY = "DISCOVER_BUSY"
RUN_NOT_FOUND = "DISCOVERY_RUN_NOT_FOUND"
RUN_RUNNING = "DISCOVERY_RUN_RUNNING"
TRACK_NOT_FOUND = "TRACK_NOT_FOUND"
LIST_NOT_FOUND = "DISCOVER_LIST_NOT_FOUND"
LIST_NAME_TAKEN = "DISCOVER_LIST_NAME_TAKEN"

REFUSAL_CODES: Tuple[str, ...] = (
    BEATPORT_REFUSED,
    INVALID_REQUEST,
    DISCOVER_BUSY,
    RUN_NOT_FOUND,
    RUN_RUNNING,
    TRACK_NOT_FOUND,
    LIST_NOT_FOUND,
    LIST_NAME_TAKEN,
)

#: What each Beatport class arrives as. The request was fine in every case;
#: the account, the rate limit or Beatport itself was not.
_BEATPORT_STATUS = {
    "no_token": 409,
    "rejected": 409,
    "forbidden": 409,
    "rate_limited": 429,
    "unavailable": 502,
}

#: How many runs the list answers with when not asked, and at most.
RUN_LIST_DEFAULT = 50
MAX_RUN_LIST = 200

#: A window of tracks when not asked for a size: the Library table's own.
WINDOW_DEFAULT = 100

#: What each route takes: the query parameters of a read, the fields of an
#: action's body. Named here so the client's copies can be held to them.
RUNS_PARAMS: Tuple[str, ...] = ("limit", "offset")
RUN_TRACKS_PARAMS: Tuple[str, ...] = ("owned", "sort", "dir", "offset", "limit")
RUN_GROUPS_PARAMS: Tuple[str, ...] = ()
RUN_GROUP_TRACKS_PARAMS: Tuple[str, ...] = (
    "groups",
    "owned",
    "sort",
    "dir",
    "offset",
    "limit",
)
RUN_GROUP_SUMMARY_PARAMS: Tuple[str, ...] = ("groups",)
RUN_ART_PARAMS: Tuple[str, ...] = ("kind", "key", "size")
TRACK_ART_PARAMS: Tuple[str, ...] = ("size",)
#: ``kind`` of an art request for a run's track (key: its Beatport track id): its
#: release cover, where a card's kind asks for a card's picture.
TRACK_ART_KIND = "track"
WANTLIST_PARAMS: Tuple[str, ...] = (
    "owned",
    "bought",
    "sort",
    "dir",
    "offset",
    "limit",
)
ENTITY_PARAMS: Tuple[str, ...] = ("kind", "ref")
ENTITY_ART_PARAMS: Tuple[str, ...] = ("kind", "beatport_id", "size")
ENTITY_BEATPORT_PARAMS: Tuple[str, ...] = (
    "kind",
    "ref",
    "refresh",
    "owned",
    "offset",
    "limit",
)
FOLLOWS_PARAMS: Tuple[str, ...] = ("since", "until")
FOLLOWS_SUGGESTIONS_PARAMS: Tuple[str, ...] = ("limit",)
FOLLOWS_SEARCH_PARAMS: Tuple[str, ...] = ("q", "limit")
FOLLOWS_FEED_PARAMS: Tuple[str, ...] = (
    "kind",
    "beatport_id",
    "owned",
    "offset",
    "limit",
    "since",
    "until",
)
FOLLOWS_ADD_FIELDS: Tuple[str, ...] = ("kind", "beatport_id", "name")
FOLLOWS_REMOVE_FIELDS: Tuple[str, ...] = ("kind", "beatport_id")
FOLLOWS_SEEN_FIELDS: Tuple[str, ...] = ("kind", "beatport_id")
FOLLOWS_CHECK_START_FIELDS: Tuple[str, ...] = ("refresh",)
SIMILAR_PARAMS: Tuple[str, ...] = (
    "track_id",
    "limit",
    "q",
    "playlist_id",
    "filters",
    "scope",
    "collection_id",
)
RUN_START_FIELDS: Tuple[str, ...] = (
    "genre_ids",
    "charts_from",
    "charts_to",
    "new_releases_days",
    "artists",
    "labels",
    "include_user_charts",
    "releases_from",
    "releases_to",
)
WANTLIST_ADD_FIELDS: Tuple[str, ...] = ("track_ids", "run_id", "groups")
WANTLIST_REMOVE_FIELDS: Tuple[str, ...] = ("track_ids",)
WANTLIST_NOTE_FIELDS: Tuple[str, ...] = ("track_id", "note")
WANTLIST_BOUGHT_FIELDS: Tuple[str, ...] = ("track_ids", "bought")
PLAYLIST_START_FIELDS: Tuple[str, ...] = (
    "track_ids",
    "run_id",
    "owned",
    "sort",
    "dir",
    "name",
    "include_owned",
    "groups",
    "playlist_id",
)

#: The cards a request may name at once; the repository's own bound.
MAX_GROUPS = 500

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_WHOLE = re.compile(r"^\d+$")


class DiscoverUnavailableError(RuntimeError):
    """A service could not be resolved: the database is unreachable."""


def _resolve(interface_name: str) -> Any:
    """Resolve one interface by name, per call: built with the token set now."""
    try:
        from cuepoint.services import interfaces
        from cuepoint.utils.di_container import get_container

        return get_container().resolve(getattr(interfaces, interface_name))
    except Exception as exc:  # noqa: BLE001 — surfaced as a 503 to the caller
        raise DiscoverUnavailableError(str(exc)) from exc


def _beatport_api() -> Any:
    try:
        from cuepoint.services.beatport_api import BeatportApi
        from cuepoint.utils.di_container import get_container

        return get_container().resolve(BeatportApi)
    except Exception as exc:  # noqa: BLE001 — surfaced as a 503 to the caller
        raise DiscoverUnavailableError(str(exc)) from exc


# ---------------------------------------------------------------------------
# Query strings
# ---------------------------------------------------------------------------


def _params(params: Dict[str, List[str]], allowed: Sequence[str]) -> Dict[str, str]:
    """The query's parameters, each once, and only ones this route takes."""
    unknown = sorted(key for key in params if key not in allowed)
    if unknown:
        takes = ", ".join(allowed) if allowed else "no parameters"
        raise bad_request(
            f"Unknown parameter {', '.join(unknown)!r}. This request takes: {takes}"
        )
    single: Dict[str, str] = {}
    for key, values in params.items():
        if len(values) != 1:
            raise bad_request(f"{key} may be given once")
        single[key] = values[0].strip()
    return single


def _whole(raw: str, name: str, low: int, high: int) -> int:
    if not _WHOLE.match(raw):
        raise bad_request(f"{name} must be a whole number, not {raw!r}")
    value = int(raw)
    if not low <= value <= high:
        raise bad_request(f"{name} must be from {low:,} to {high:,}, not {value:,}")
    return value


def _query_int(
    query: Dict[str, str], name: str, default: int, low: int, high: int
) -> int:
    raw = query.get(name, "")
    return default if raw == "" else _whole(raw, name, low, high)


def _query_choice(
    query: Dict[str, str], name: str, allowed: Sequence[str], default: str
) -> str:
    raw = query.get(name, "")
    if raw == "":
        return default
    if raw not in allowed:
        raise bad_request(f"{name} must be one of {', '.join(allowed)}, not {raw!r}")
    return raw


def _query_bool(query: Dict[str, str], name: str, default: bool) -> bool:
    raw = query.get(name, "").lower()
    if raw == "":
        return default
    if raw not in ("true", "false"):
        raise bad_request(f"{name} must be true or false, not {query[name]!r}")
    return raw == "true"


def _query_dir(query: Dict[str, str], default: str) -> str:
    return _query_choice(query, "dir", ("asc", "desc"), default)


def _query_required(query: Dict[str, str], name: str) -> str:
    raw = query.get(name, "")
    if raw == "":
        raise bad_request(f"{name} is required")
    return raw


def _id_in_path(raw: str, what: str) -> int:
    from cuepoint.models.beatport_cache import MAX_BEATPORT_ID

    if not _WHOLE.match(raw) or raw.startswith("0") or int(raw) > MAX_BEATPORT_ID:
        raise bad_request(f"A {what} id is a positive whole number, not {raw!r}")
    return int(raw)


# ---------------------------------------------------------------------------
# Bodies
# ---------------------------------------------------------------------------


def _body(raw: bytes) -> Dict[str, Any]:
    """A request body as an object; an empty body is an empty object.

    ``resolve/start`` takes nothing, and a caller sending nothing must not be
    refused for it.
    """
    if not raw or not raw.strip():
        return {}
    try:
        data = loads_json(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise bad_request("Invalid JSON body") from None
    if not isinstance(data, dict):
        raise bad_request("JSON body must be an object")
    return data


def _only(data: Dict[str, Any], allowed: Sequence[str]) -> None:
    """Refuse a key this route does not take, naming it and what it does take."""
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        takes = ", ".join(allowed) if allowed else "nothing"
        raise bad_request(
            f"Unknown field {', '.join(unknown)!r}. This request takes: {takes}"
        )


def _required(data: Dict[str, Any], key: str) -> Any:
    if key not in data:
        raise bad_request(f"{key} is required")
    return data[key]


def _optional_int(data: Dict[str, Any], key: str) -> Optional[int]:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise bad_request(f"{key} must be a whole number, not {value!r}")
    if abs(value) > MAX_ID:
        raise bad_request(f"{key} must be a whole number from 0 to {MAX_ID}")
    return int(value)


def _optional_text(data: Dict[str, Any], key: str) -> Optional[str]:
    value = data.get(key)
    if value is None or isinstance(value, str):
        return value
    raise bad_request(f"{key} must be text, not {value!r}")


def _optional_bool(data: Dict[str, Any], key: str, default: bool) -> bool:
    value = data.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise bad_request(f"{key} must be true or false, not {value!r}")
    return value


def _optional_date(data: Dict[str, Any], key: str) -> Optional[date]:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        raise bad_request(f"{key} must be a date written YYYY-MM-DD, not {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise bad_request(f"{key} is not a date: {value!r}") from None


def _optional_list(data: Dict[str, Any], key: str) -> Optional[List[Any]]:
    """A list as sent, or None; its items are the service's to check."""
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, list):
        raise bad_request(f"{key} must be a list, not {value!r}")
    return value


def _ids(data: Dict[str, Any], key: str) -> List[Any]:
    value = _required(data, key)
    if not isinstance(value, list):
        raise bad_request(f"{key} must be a list of Beatport track ids")
    return value


# ---------------------------------------------------------------------------
# Serializers
# ---------------------------------------------------------------------------


def _scope_summary(value: Any) -> Dict[str, Any]:
    """An artist or label scope as a run recorded it, without its names."""
    scope = value if isinstance(value, dict) else {}
    picked = scope.get("picked")
    return {
        "picked": [str(n) for n in picked] if isinstance(picked, list) else None,
        "count": int(scope.get("count") or 0),
        "linked_ids": int(scope.get("linked_ids") or 0),
    }


def _scope_names(value: Any) -> List[Dict[str, str]]:
    """The names a run's scope resolved to: what the run looked for."""
    scope = value.get("scope") if isinstance(value, dict) else None
    if not isinstance(scope, list):
        return []
    return [
        {"key": str(entry.get("key")), "name": str(entry.get("name"))}
        for entry in scope
        if isinstance(entry, dict)
    ]


def run_to_dict(run: Any) -> Dict[str, Any]:
    """One run as the list and the header show it.

    Its parameters parsed rather than as stored text, and without the names
    its scope resolved to: a run over the whole library holds every artist in
    it, which a list of runs has no use for. The header adds them.
    """
    from cuepoint.models.discovery_run import RUN_COUNTS

    params = run.params
    return {
        "id": run.id,
        "job_id": run.job_id,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "outcome": run.outcome,
        "running": run.is_running,
        "params": {
            "genre_ids": [int(g) for g in params.get("genre_ids") or []],
            "charts_from": params.get("charts_from"),
            "charts_to": params.get("charts_to"),
            "new_releases_days": params.get("new_releases_days"),
            "releases_from": params.get("releases_from"),
            "releases_to": params.get("releases_to"),
            "artists": _scope_summary(params.get("artists")),
            "labels": _scope_summary(params.get("labels")),
            "include_user_charts": bool(params.get("include_user_charts", False)),
        },
        **{name: getattr(run, name) for name in RUN_COUNTS},
        "error": run.error,
        "error_class": run.error_class,
    }


def _job_started(job: Any) -> Tuple[int, Dict[str, Any]]:
    return 202, {"id": job.id, "type": job.type, "state": job.state.value}


# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------


def _beatport_status() -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Whether a token is configured and Beatport took it, and the genres.

    Asking for the genres is how "took it" is known: it is the one request a
    "New run" panel needs anyway, and its answer is cached for a day, so
    opening the panel costs no request most times. The token itself never
    leaves the engine (DEC-098).
    """
    from cuepoint.exceptions.cuepoint_exceptions import BeatportAPIError
    from cuepoint.services.beatport_api_client import classify_beatport_error

    api = _beatport_api()
    try:
        api.require_token()
        genres = api.genres()
    except Exception as exc:  # noqa: BLE001 — every failure is a state here
        kind = classify_beatport_error(exc)
        if kind == "unavailable" and not isinstance(exc, BeatportAPIError):
            _logger.warning("[discover] reading genres failed: %s", exc)
        message = exc.message if isinstance(exc, BeatportAPIError) else str(exc)
        retry = exc.retry_after if isinstance(exc, BeatportAPIError) else None
        return (
            {
                "configured": kind != "no_token",
                "state": kind,
                "message": message,
                "retry_after": retry,
            },
            [],
        )
    listed = sorted(
        ({"id": g.id, "name": g.name, "slug": g.slug} for g in genres),
        key=lambda g: (g["name"].casefold(), g["id"]),
    )
    return (
        {"configured": True, "state": "ok", "message": None, "retry_after": None},
        listed,
    )


def _utc_hour() -> str:
    """The current UTC hour, as the key of an answer that depends on the clock."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H")


def options(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """What a "New run" panel and the Discover page start from."""
    from cuepoint.models.entity_page import MAX_ENTITY_WINDOW
    from cuepoint.models.similar_tracks import MAX_SIMILAR_LIMIT
    from cuepoint.models.wantlist import MAX_NOTE_LENGTH
    from cuepoint.persistence.discovery_repository import MAX_WINDOW
    from cuepoint.services.beatport_playlist_service import (
        MAX_PLAYLIST_NAME_LENGTH,
        MAX_PLAYLIST_TRACKS,
    )
    from cuepoint.services.discovery_service import MAX_GENRES, MAX_WINDOW_DAYS
    from cuepoint.services.wantlist_service import MAX_CHANGE

    _params(params, ())
    beatport, genres = _beatport_status()
    library = _resolve("ILibraryService")
    request = _resolve("IDiscoveryService").request()
    # Both facets are shared with the memo: serialise only, never mutate.
    # C19b: the two library facets and, below, the resolve counts and the index
    # flag are kept (functions of the library database). The Beatport status (its
    # genres have their own day-long cache), the dates in ``defaults`` and the
    # rest are read fresh, so a sign-in change shows at once.
    artists = revision_cache(
        "discover/options/artists",
        "",
        (LIBRARY,),
        lambda: library.facet("artist_name").to_dict(),
    )
    labels = revision_cache(
        "discover/options/labels",
        "",
        (LIBRARY,),
        lambda: library.facet("label_name").to_dict(),
    )
    # Both are functions of the library database, so they are kept until it
    # changes. The resolve counts also depend on the clock (a cached track goes
    # stale 30 days after it was read), so they are keyed by the UTC hour: a
    # count never outlives the hour it was made in. The index flag reads one
    # small table and is kept only for symmetry with the facets. The resolve
    # counts read the Beatport catalog cache too, whose writes count as
    # ``discover`` (a dig or a resolve caching an owned track changes them).
    hour = _utc_hour()
    resolve_plan = revision_cache(
        "discover/options/resolve",
        hour,
        (LIBRARY, DISCOVER),
        lambda: _resolve("IBeatportResolveService").plan().to_dict(),
    )
    index_current = revision_cache(
        "discover/options/index_current",
        "",
        (LIBRARY,),
        lambda: bool(_resolve("ICreditIndexService").is_current()),
    )
    return {
        "beatport": beatport,
        "genres": genres,
        "artists": artists,
        "labels": labels,
        "defaults": {
            "genre_ids": list(request.genre_ids),
            "charts_from": request.charts_from.isoformat(),
            "charts_to": request.charts_to.isoformat(),
            "new_releases_days": request.new_releases_days,
            "playlist_name": _resolve("IBeatportPlaylistService").default_name(),
        },
        "limits": {
            "max_genres": MAX_GENRES,
            "max_window_days": MAX_WINDOW_DAYS,
            "max_runs": MAX_RUN_LIST,
            "max_run_window": MAX_WINDOW,
            "max_entity_window": MAX_ENTITY_WINDOW,
            "max_change": MAX_CHANGE,
            "max_playlist_tracks": MAX_PLAYLIST_TRACKS,
            "max_playlist_name_length": MAX_PLAYLIST_NAME_LENGTH,
            "max_note_length": MAX_NOTE_LENGTH,
            "max_similar": MAX_SIMILAR_LIMIT,
        },
        "resolve": resolve_plan,
        "index_current": index_current,
    }


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def runs(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A window of kept runs, newest first, and how many there are."""
    query = _params(params, RUNS_PARAMS)
    limit = _query_int(query, "limit", RUN_LIST_DEFAULT, 1, MAX_RUN_LIST)
    offset = _query_int(query, "offset", 0, 0, 2**63 - 1)
    service = _resolve("IDiscoveryService")
    return {
        "runs": [run_to_dict(run) for run in service.list_runs(limit, offset)],
        "total": service.count_runs(),
        "limit": limit,
        "offset": offset,
    }


def _existing_run(service: Any, run_id: int) -> Any:
    run = service.get_run(run_id)
    if run is None:
        raise not_found(RUN_NOT_FOUND, f"No discovery run {run_id}")
    return run


def run_header(run_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """One run, with the artists and labels its scope resolved to."""
    _params(params, ())
    run = _existing_run(_resolve("IDiscoveryService"), run_id)
    recorded = run.params
    return {
        "run": run_to_dict(run),
        "artists": _scope_names(recorded.get("artists")),
        "labels": _scope_names(recorded.get("labels")),
    }


def run_tracks(run_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A window of a run's tracks, owned hidden unless asked (DEC-092)."""
    from cuepoint.models.discovery_run import (
        OWNED_FILTERS,
        OWNED_HIDE,
        RUN_TRACK_SORTS,
        SORT_FOUND,
    )
    from cuepoint.persistence.discovery_repository import MAX_WINDOW

    query = _params(params, RUN_TRACKS_PARAMS)
    owned = _query_choice(query, "owned", OWNED_FILTERS, OWNED_HIDE)
    sort = _query_choice(query, "sort", RUN_TRACK_SORTS, SORT_FOUND)
    direction = _query_dir(query, "asc")
    offset = _query_int(query, "offset", 0, 0, 2**63 - 1)
    limit = _query_int(query, "limit", WINDOW_DEFAULT, 1, MAX_WINDOW)
    service = _resolve("IDiscoveryService")
    try:
        page = service.run_tracks(
            run_id, owned, sort, direction == "desc", offset, limit
        )
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    return {
        "run_id": run_id,
        **page.to_dict(),
        "window": {
            "owned": owned,
            "sort": sort,
            "dir": direction,
            "offset": offset,
            "limit": limit,
        },
    }


def run_start(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Start a discovery run over the library (DISCOVER-05)."""
    from cuepoint.engine.discovery_jobs import start_discovery_job

    _only(data, RUN_START_FIELDS)
    job = start_discovery_job(
        job_store,
        genre_ids=_optional_list(data, "genre_ids"),
        charts_from=_optional_date(data, "charts_from"),
        charts_to=_optional_date(data, "charts_to"),
        new_releases_days=_optional_int(data, "new_releases_days"),
        artists=_optional_list(data, "artists"),
        labels=_optional_list(data, "labels"),
        include_user_charts=_optional_bool(data, "include_user_charts", False),
        releases_from=_optional_date(data, "releases_from"),
        releases_to=_optional_date(data, "releases_to"),
    )
    return _job_started(job)


def run_continue(
    run_id: int, data: Dict[str, Any], job_store: Any
) -> Tuple[int, Dict[str, Any]]:
    """Pick a run that stopped partway up where it stopped; the same run.

    Refused when the run is unknown (404), running (409 ``DISCOVERY_RUN_RUNNING``),
    or finished (400), when another discovery runs (``DISCOVER_BUSY``), and
    without a token (``BEATPORT_REFUSED``).
    """
    from cuepoint.engine.discovery_jobs import start_discovery_continue_job
    from cuepoint.services.discovery_service import RunNotContinuable

    _only(data, ())
    try:
        job = start_discovery_continue_job(job_store, run_id)
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    except RunNotContinuable as exc:
        if exc.reason == "running":
            raise ApiError(
                409,
                RUN_RUNNING,
                f"Discovery run {run_id} is still running",
            ) from None
        raise bad_request(
            f"Discovery run {run_id} finished; there is nothing to continue"
        ) from None
    return _job_started(job)


def run_delete(run_id: int, data: Dict[str, Any]) -> Dict[str, Any]:
    """Delete an ended run and its tracks; the catalog rows stay."""
    _only(data, ())
    service = _resolve("IDiscoveryService")
    if _existing_run(service, run_id).is_running:
        raise ApiError(
            409,
            RUN_RUNNING,
            f"Discovery run {run_id} is still running; cancel it first",
        )
    if not service.delete_run(run_id):
        raise not_found(RUN_NOT_FOUND, f"No discovery run {run_id}")
    return {"id": run_id, "deleted": True}


# ---------------------------------------------------------------------------
# A run's results as cards
# ---------------------------------------------------------------------------

#: The rows the cards are shown in, in order, and which kind of card each holds.
ROW_CHARTS = "charts"
ROW_GENRE_CHARTS = "genre_charts"
ROW_ARTISTS = "artists"
ROW_LABELS = "labels"
ROWS: Tuple[str, ...] = (ROW_CHARTS, ROW_GENRE_CHARTS, ROW_ARTISTS, ROW_LABELS)


def _group_specs(raw: Any) -> List[Tuple[str, str]]:
    """The cards a request names, as ``(kind, key)``, each once.

    Sent as a list of ``{"kind", "key"}`` objects (in a query string, as that
    list in JSON): a card's key is a name key, which can hold any character,
    so no separator is safe.
    """
    value = raw
    if isinstance(raw, str):
        try:
            value = loads_json(raw)
        except ValueError:
            raise bad_request("groups must be a list of {kind, key} cards") from None
    if not isinstance(value, list) or not value:
        raise bad_request("groups must be a list of {kind, key} cards, at least one")
    if len(value) > MAX_GROUPS:
        raise bad_request(f"At most {MAX_GROUPS:,} cards at once")
    found: List[Tuple[str, str]] = []
    for item in value:
        if (
            not isinstance(item, dict)
            or set(item) - {"kind", "key"}
            or not isinstance(item.get("kind"), str)
            or not isinstance(item.get("key"), str)
            or not item["key"]
        ):
            raise bad_request("Not a card. A card is {kind, key}")
        spec = (item["kind"], item["key"])
        if spec not in found:
            found.append(spec)
    return found


def _rows(cards: Sequence[Any], mode: Optional[str]) -> List[Dict[str, Any]]:
    """The cards laid out in rows; a row with no card is left out.

    Row one is the charts the chosen artists made, or, when no artist was
    chosen, the general genre charts: the rule is ``charts_mode``'s, recorded
    with the run, and this only reads it.
    """
    from cuepoint.models.discovery_run import (
        CHARTS_GENRE,
        GROUP_ARTIST,
        GROUP_CHART,
        GROUP_LABEL,
    )

    chart_row = ROW_GENRE_CHARTS if mode == CHARTS_GENRE else ROW_CHARTS
    by_row: Dict[str, List[Dict[str, Any]]] = {row: [] for row in ROWS}
    for card in cards:
        kind = card.group.kind
        row = (
            chart_row
            if kind == GROUP_CHART
            else ROW_ARTISTS
            if kind == GROUP_ARTIST
            else ROW_LABELS
            if kind == GROUP_LABEL
            else None
        )
        if row is not None:
            by_row[row].append(card.to_dict())
    return [{"id": row, "cards": by_row[row]} for row in ROWS if by_row[row]]


def run_groups(run_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A run's results as rows of cards, with counts as they are now.

    ``grouped`` is false for a run stored before cards existed: it has one
    list, ``runs/{id}/tracks``. ``tracks`` and ``owned`` are the whole run's,
    the "Everything" button's.
    """
    from cuepoint.models.discovery_run import OWNED_ALL

    _params(params, RUN_GROUPS_PARAMS)
    service = _resolve("IDiscoveryService")
    try:
        cards = service.run_groups(run_id)
        notes = service.run_notes(run_id)
        page = service.run_tracks(run_id, OWNED_ALL, offset=0, limit=1)
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    mode = _existing_run(service, run_id).params.get("charts_mode")
    return {
        "run_id": run_id,
        "grouped": bool(cards),
        "charts_mode": mode if isinstance(mode, str) else None,
        "rows": _rows(cards, mode if isinstance(mode, str) else None),
        "notes": notes,
        "tracks": page.tracks,
        "owned": page.owned,
    }


def run_group_tracks(run_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A window of the merged tracks of one or more cards, owned hidden unless asked."""
    from cuepoint.models.discovery_run import (
        OWNED_FILTERS,
        OWNED_HIDE,
        RUN_TRACK_SORTS,
        SORT_FOUND,
    )
    from cuepoint.persistence.discovery_repository import MAX_WINDOW

    query = _params(params, RUN_GROUP_TRACKS_PARAMS)
    groups = _group_specs(_query_required(query, "groups"))
    owned = _query_choice(query, "owned", OWNED_FILTERS, OWNED_HIDE)
    sort = _query_choice(query, "sort", RUN_TRACK_SORTS, SORT_FOUND)
    direction = _query_dir(query, "asc")
    offset = _query_int(query, "offset", 0, 0, 2**63 - 1)
    limit = _query_int(query, "limit", WINDOW_DEFAULT, 1, MAX_WINDOW)
    try:
        page = _resolve("IDiscoveryService").group_tracks(
            run_id, groups, owned, sort, direction == "desc", offset, limit
        )
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    return {
        "run_id": run_id,
        **page.to_dict(),
        "window": {
            "owned": owned,
            "sort": sort,
            "dir": direction,
            "offset": offset,
            "limit": limit,
        },
    }


def run_group_summary(run_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """What ticking some cards would add: distinct tracks, and how many are owned."""
    query = _params(params, RUN_GROUP_SUMMARY_PARAMS)
    groups = _group_specs(_query_required(query, "groups"))
    try:
        selection = _resolve("IDiscoveryService").group_selection(run_id, groups)
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    return {"run_id": run_id, "cards": len(groups), **selection.to_dict()}


def run_art(run_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A card's or a track's picture as a JPEG thumbnail, base64, or null.

    The image is fetched, checked and re-encoded by the artwork service, the
    one place an image from Beatport is read (DEC-076): the renderer is sent
    bytes, never a URL.
    """
    import base64

    from cuepoint.models.discovery_run import GROUP_KINDS

    query = _params(params, RUN_ART_PARAMS)
    kind = _query_choice(query, "kind", (*GROUP_KINDS, TRACK_ART_KIND), "")
    if kind == "":
        raise bad_request("kind is required")
    key = _query_required(query, "key")
    size = _query_choice(query, "size", ("row", "inspector"), "inspector")
    try:
        if kind == TRACK_ART_KIND:
            url = _resolve("IDiscoveryService").track_art_url(
                run_id, _query_int(query, "key", 0, 1, 2**63 - 1)
            )
        else:
            url = _resolve("IDiscoveryService").group_art_url(run_id, kind, key)
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    body = (
        _resolve("IArtworkService").beatport_image_thumbnail(url, size) if url else None
    )
    return {
        "run_id": run_id,
        "jpeg_base64": base64.b64encode(body).decode("ascii") if body else None,
    }


def track_art(track_id: int, params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A cached Beatport track's release cover, as :func:`run_art` answers a track.

    Not tied to a run, for the wantlist, the Artist and Label pages and the
    Following feed. Only a track the catalog cache holds has one to give.
    """
    import base64

    query = _params(params, TRACK_ART_PARAMS)
    size = _query_choice(query, "size", ("row", "inspector"), "row")
    url = _resolve("IDiscoveryService").cached_track_art_url(track_id)
    body = (
        _resolve("IArtworkService").beatport_image_thumbnail(url, size) if url else None
    )
    return {
        "track_id": track_id,
        "jpeg_base64": base64.b64encode(body).decode("ascii") if body else None,
    }


def entity_art(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """An artist's or label's picture as a JPEG thumbnail, base64, or null (DEC-318).

    As :func:`track_art` answers a track: fetched, checked and re-encoded by the
    artwork service, so the renderer is sent bytes and never a URL. Not tied to
    a run; it is for Following's lists and the Artist and Label pages.
    """
    import base64

    from cuepoint.models.beatport_cache import ENTITY_KINDS

    query = _params(params, ENTITY_ART_PARAMS)
    kind = _query_choice(query, "kind", ENTITY_KINDS, "")
    if kind == "":
        raise bad_request("kind is required")
    beatport_id = _id_in_path(_query_required(query, "beatport_id"), "Beatport")
    size = _query_choice(query, "size", ("row", "inspector"), "row")
    url = _resolve("IDiscoveryService").entity_art_url(kind, beatport_id)
    body = (
        _resolve("IArtworkService").beatport_image_thumbnail(url, size) if url else None
    )
    return {
        "kind": kind,
        "beatport_id": beatport_id,
        "jpeg_base64": base64.b64encode(body).decode("ascii") if body else None,
    }


def playlists(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """The user's own Beatport playlists, so tracks can be added to one."""
    _params(params, ())
    service = _resolve("IBeatportPlaylistService")
    service.require_token()
    return {"playlists": service.my_playlists()}


# ---------------------------------------------------------------------------
# The wantlist
# ---------------------------------------------------------------------------


def wantlist(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A window of the wantlist, newest first, owned computed now (DEC-093)."""
    from cuepoint.models.discovery_run import OWNED_ALL, OWNED_FILTERS
    from cuepoint.models.wantlist import BOUGHT_ALL, BOUGHT_FILTERS, SORT_ADDED
    from cuepoint.models.wantlist import WANTLIST_SORTS
    from cuepoint.persistence.discovery_repository import MAX_WINDOW

    query = _params(params, WANTLIST_PARAMS)
    owned = _query_choice(query, "owned", OWNED_FILTERS, OWNED_ALL)
    bought = _query_choice(query, "bought", BOUGHT_FILTERS, BOUGHT_ALL)
    sort = _query_choice(query, "sort", WANTLIST_SORTS, SORT_ADDED)
    direction = _query_dir(query, "desc")
    offset = _query_int(query, "offset", 0, 0, 2**63 - 1)
    limit = _query_int(query, "limit", WINDOW_DEFAULT, 1, MAX_WINDOW)
    page = _resolve("IWantlistService").page(
        owned=owned,
        bought=bought,
        sort=sort,
        descending=direction == "desc",
        offset=offset,
        limit=limit,
    )
    return {
        **page.to_dict(),
        "window": {
            "owned": owned,
            "bought": bought,
            "sort": sort,
            "dir": direction,
            "offset": offset,
            "limit": limit,
        },
    }


def wantlist_add(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Add Beatport tracks, from a run or a page; reads any not cached."""
    _only(data, WANTLIST_ADD_FIELDS)
    run_id = _optional_int(data, "run_id")
    if data.get("groups") is not None:
        # Ticked cards: the tracks of those cards the library does not own.
        if data.get("track_ids") is not None:
            raise bad_request("Name the tracks by track_ids or by groups, not both")
        ids = _group_track_ids(run_id, data["groups"], owned="hide")
        if not ids:
            raise bad_request("Those cards hold no tracks the library lacks")
    else:
        ids = _ids(data, "track_ids")
    try:
        change = _resolve("IWantlistService").add(ids, run_id=run_id)
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None
    return 200, change.to_dict()


def wantlist_remove(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Remove entries; an id not on the list is reported, not refused."""
    _only(data, WANTLIST_REMOVE_FIELDS)
    return 200, _resolve("IWantlistService").remove(_ids(data, "track_ids")).to_dict()


def wantlist_note(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Set an entry's note; ``null`` or blank text clears it.

    ``note`` is required, even to clear one: a body that forgot it must not
    erase what the user wrote.
    """
    _only(data, WANTLIST_NOTE_FIELDS)
    track_id = _required(data, "track_id")
    note = _required(data, "note")
    if note is not None and not isinstance(note, str):
        raise bad_request(f"note must be text or null, not {note!r}")
    return 200, _resolve("IWantlistService").set_note(track_id, note).to_dict()


def wantlist_bought(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Mark entries bought, or unmark them; owned is never touched."""
    _only(data, WANTLIST_BOUGHT_FIELDS)
    ids = _ids(data, "track_ids")
    bought = _required(data, "bought")
    if not isinstance(bought, bool):
        raise bad_request(f"bought must be true or false, not {bought!r}")
    return 200, _resolve("IWantlistService").set_bought(ids, bought).to_dict()


# ---------------------------------------------------------------------------
# The two Beatport jobs
# ---------------------------------------------------------------------------


def playlist_start(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Push tracks to a new Beatport playlist, as a job (DISCOVER-06, DEC-099).

    The tracks are either ``track_ids``, a selection the renderer holds, or a
    ``run_id`` with the owned filter and order the run's table shows: then
    every track that table would show is gathered here, however many the
    renderer has loaded. Owned tracks are skipped unless ``include_owned``.
    """
    from cuepoint.engine.beatport_playlist_jobs import start_beatport_playlist_job
    from cuepoint.models.discovery_run import (
        OWNED_FILTERS,
        OWNED_HIDE,
        RUN_TRACK_SORTS,
        SORT_FOUND,
    )

    _only(data, PLAYLIST_START_FIELDS)
    name = _optional_text(data, "name")
    include_owned = _optional_bool(data, "include_owned", False)
    has_ids = data.get("track_ids") is not None
    has_run = data.get("run_id") is not None
    has_groups = data.get("groups") is not None
    playlist_id = _optional_text(data, "playlist_id")
    if has_groups:
        # Ticked cards: every track of them, owned ones left to the push's own
        # rule (skipped and counted unless include_owned).
        if has_ids:
            raise bad_request(
                "A push names its tracks by track_ids or groups, not both"
            )
        for key in ("owned", "sort", "dir"):
            if data.get(key) is not None:
                raise bad_request(f"{key} goes with run_id alone, not with groups")
        ids = _group_track_ids(_optional_int(data, "run_id"), data["groups"])
    elif has_ids == has_run:
        raise bad_request("A push names its tracks by track_ids or by run_id, not both")
    elif has_ids:
        for key in ("owned", "sort", "dir"):
            if data.get(key) is not None:
                raise bad_request(f"{key} goes with run_id, not with track_ids")
        ids = _ids(data, "track_ids")
    else:
        run_id = _optional_int(data, "run_id")
        if run_id is None or run_id < 1:
            raise bad_request(f"run_id is a positive whole number, not {run_id!r}")
        owned = _body_choice(data, "owned", OWNED_FILTERS, OWNED_HIDE)
        sort = _body_choice(data, "sort", RUN_TRACK_SORTS, SORT_FOUND)
        direction = _body_choice(data, "dir", ("asc", "desc"), "asc")
        try:
            ids = _resolve("IDiscoveryService").visible_track_ids(
                run_id, owned, sort, direction == "desc"
            )
        except LookupError as exc:
            raise not_found(RUN_NOT_FOUND, str(exc)) from None
        if not ids:
            raise bad_request(f"Discovery run {run_id} shows no tracks to push")
    job = start_beatport_playlist_job(
        job_store,
        track_ids=ids,
        name=name,
        include_owned=include_owned,
        playlist_id=playlist_id,
    )
    return _job_started(job)


def _group_track_ids(run_id: Optional[int], raw: Any, owned: str = "all") -> List[int]:
    """Every distinct track of the cards a body names, in the run's order."""
    if run_id is None or run_id < 1:
        raise bad_request("groups go with run_id, a positive whole number")
    groups = _group_specs(raw)
    try:
        ids: List[int] = _resolve("IDiscoveryService").group_track_ids(
            run_id, groups, owned
        )
        return ids
    except LookupError as exc:
        raise not_found(RUN_NOT_FOUND, str(exc)) from None


def _body_choice(
    data: Dict[str, Any], key: str, allowed: Sequence[str], default: str
) -> str:
    value = data.get(key)
    if value is None:
        return default
    if value not in allowed:
        raise bad_request(f"{key} must be one of {', '.join(allowed)}, not {value!r}")
    return str(value)


def resolve_start(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Resolve the library's accepted matches on Beatport (DISCOVER-04, DEC-095).

    Only ever started by a person asking: this route is its one caller.
    """
    from cuepoint.engine.beatport_resolve_jobs import start_beatport_resolve_job

    _only(data, ())
    return _job_started(start_beatport_resolve_job(job_store))


# ---------------------------------------------------------------------------
# Pages and Similar Tracks
# ---------------------------------------------------------------------------


def entity(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """An Artist or Label page's identity and library half (DISCOVER-07).

    When the answer's ``ref`` differs from the one asked (``redirected_from``),
    a name has since been linked to a Beatport id, and the renderer replaces
    its route with the id's.
    """
    query = _params(params, ENTITY_PARAMS)
    kind = _query_required(query, "kind")
    ref = _query_required(query, "ref")
    page = _resolve("IEntityPageService").page(kind, ref)
    result: Dict[str, Any] = page.to_dict()
    # Only a Beatport id (or a name linked to exactly one) can be followed: a
    # name shared by several Beatport artists or labels offers no Follow.
    beatport_id = page.resolution.ref.beatport_id
    followable = page.resolution.followable
    result["followable"] = followable
    result["followed"] = (
        followable
        and beatport_id is not None
        and bool(
            _resolve("IFollowService").is_followed(
                page.resolution.ref.kind, beatport_id
            )
        )
    )
    return result


def entity_beatport(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A page's recent Beatport tracks, or the state standing in for them.

    A refusal from Beatport is already a state on this answer, never an error
    (DEC-098); only a request the page cannot answer is refused.
    """
    from cuepoint.models.discovery_run import OWNED_ALL, OWNED_FILTERS
    from cuepoint.models.entity_page import MAX_ENTITY_WINDOW

    query = _params(params, ENTITY_BEATPORT_PARAMS)
    kind = _query_required(query, "kind")
    ref = _query_required(query, "ref")
    half = _resolve("IEntityPageService").beatport(
        kind,
        ref,
        refresh=_query_bool(query, "refresh", False),
        owned=_query_choice(query, "owned", OWNED_FILTERS, OWNED_ALL),
        offset=_query_int(query, "offset", 0, 0, 2**63 - 1),
        limit=_query_int(query, "limit", WINDOW_DEFAULT, 1, MAX_ENTITY_WINDOW),
    )
    result: Dict[str, Any] = half.to_dict()
    return result


# ---------------------------------------------------------------------------
# Following
# ---------------------------------------------------------------------------


def follows(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """Every follow with its new-track count (and a period's), from the cache only."""
    query = _params(params, FOLLOWS_PARAMS)
    result: Dict[str, Any] = _resolve("IFollowService").follows(
        since=query.get("since") or None, until=query.get("until") or None
    )
    return result


def follows_search(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """Beatport artists and labels by name, to follow (one Beatport request)."""
    from cuepoint.services.follow_service import MAX_SEARCH_RESULTS

    query = _params(params, FOLLOWS_SEARCH_PARAMS)
    result: Dict[str, Any] = _resolve("IFollowService").search(
        query.get("q", ""), _query_int(query, "limit", 20, 1, MAX_SEARCH_RESULTS)
    )
    return result


def follows_suggestions(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """The artists and labels the library holds most tracks by, to follow."""
    from cuepoint.services.follow_service import MAX_SUGGESTIONS

    query = _params(params, FOLLOWS_SUGGESTIONS_PARAMS)
    result: Dict[str, Any] = _resolve("IFollowService").suggestions(
        _query_int(query, "limit", 20, 1, MAX_SUGGESTIONS)
    )
    return result


def follows_feed(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """Tracks released since each follow was last seen, from the cache only."""
    from cuepoint.models.discovery_run import OWNED_FILTERS, OWNED_HIDE
    from cuepoint.models.entity_page import MAX_ENTITY_WINDOW

    query = _params(params, FOLLOWS_FEED_PARAMS)
    kind = query.get("kind") or None
    raw_id = query.get("beatport_id") or None
    if (kind is None) != (raw_id is None):
        raise bad_request("kind and beatport_id are given together, or neither")
    result: Dict[str, Any] = _resolve("IFollowService").feed(
        kind=kind,
        beatport_id=None if raw_id is None else _id_in_path(raw_id, "Beatport"),
        owned=_query_choice(query, "owned", OWNED_FILTERS, OWNED_HIDE),
        offset=_query_int(query, "offset", 0, 0, 2**63 - 1),
        limit=_query_int(query, "limit", WINDOW_DEFAULT, 1, MAX_ENTITY_WINDOW),
        since=query.get("since") or None,
        until=query.get("until") or None,
    )
    return result


def _follow_ref(data: Dict[str, Any], *, optional: bool) -> Tuple[Any, Any]:
    """``(kind, beatport_id)`` from a body; both or, when optional, neither."""
    if optional and "kind" not in data and "beatport_id" not in data:
        return None, None
    kind = _required(data, "kind")
    beatport_id = _required(data, "beatport_id")
    if not isinstance(kind, str):
        raise bad_request(f"kind must be text, not {kind!r}")
    if isinstance(beatport_id, bool) or not isinstance(beatport_id, int):
        raise bad_request(f"beatport_id must be a whole number, not {beatport_id!r}")
    return kind, beatport_id


def follows_add(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Follow a Beatport artist or label by id."""
    _only(data, FOLLOWS_ADD_FIELDS)
    kind, beatport_id = _follow_ref(data, optional=False)
    name = _required(data, "name")
    if not isinstance(name, str):
        raise bad_request(f"name must be text, not {name!r}")
    return 200, _resolve("IFollowService").add(kind, beatport_id, name)


def follows_remove(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Unfollow; not following is reported, not refused."""
    _only(data, FOLLOWS_REMOVE_FIELDS)
    kind, beatport_id = _follow_ref(data, optional=False)
    return 200, _resolve("IFollowService").remove(kind, beatport_id)


def follows_seen(data: Dict[str, Any], job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Mark one follow's, or every follow's, cached tracks seen as of now (see the follow service)."""
    _only(data, FOLLOWS_SEEN_FIELDS)
    kind, beatport_id = _follow_ref(data, optional=True)
    return 200, _resolve("IFollowService").mark_seen(kind, beatport_id)


def follows_check_start(
    data: Dict[str, Any], job_store: Any
) -> Tuple[int, Dict[str, Any]]:
    """Check each follow's releases on Beatport as a job (``refresh`` rereads all)."""
    from cuepoint.engine.follow_check_jobs import start_follow_check_job

    _only(data, FOLLOWS_CHECK_START_FIELDS)
    refresh = _optional_bool(data, "refresh", False)
    return _job_started(start_follow_check_job(job_store, refresh))


def similar(params: Dict[str, List[str]]) -> Dict[str, Any]:
    """A seed's suggestions, best first, each with its reasons (DEC-096).

    The scope is the Library's own parameters — ``q``, ``playlist_id``,
    ``filters``, ``scope`` and ``collection_id`` — read as the Library's
    search reads them, so a Collection, a playlist, a Smart Collection or a
    rule set narrows the candidates exactly as it narrows the table.
    """
    from cuepoint.engine.library_api import (
        combine_rules,
        parse_collection_id,
        parse_filters_param,
        parse_playlist_id,
        parse_scope,
        resolve_scope,
    )
    from cuepoint.models.similar_tracks import DEFAULT_SIMILAR_LIMIT, MAX_SIMILAR_LIMIT
    from cuepoint.persistence.track_query import BrowseQuery

    query = _params(params, SIMILAR_PARAMS)
    track_id = _whole(_query_required(query, "track_id"), "track_id", 1, 2**63 - 1)
    limit = _query_int(query, "limit", DEFAULT_SIMILAR_LIMIT, 1, MAX_SIMILAR_LIMIT)
    resolved = resolve_scope(
        parse_scope(query.get("scope")),
        parse_collection_id(query.get("collection_id")),
    )
    rules = combine_rules(resolved.rules, parse_filters_param(query.get("filters")))
    scope = BrowseQuery(
        query=query.get("q", ""),
        playlist_id=parse_playlist_id(query.get("playlist_id")),
        rules=rules,
        collection_id=resolved.collection_id,
    )
    try:
        answer = _resolve("ISimilarityService").similar(
            track_id, scope=scope, limit=limit
        )
    except LookupError as exc:
        raise not_found(TRACK_NOT_FOUND, str(exc)) from None
    result: Dict[str, Any] = answer.to_dict()
    return result


# ---------------------------------------------------------------------------
# Dispatch
# ---------------------------------------------------------------------------

_GET_ROUTES: Dict[str, Callable[[Dict[str, List[str]]], Dict[str, Any]]] = {
    OPTIONS_PATH: options,
    RUNS_PATH: runs,
    WANTLIST_PATH: wantlist,
    ENTITY_PATH: entity,
    ENTITY_BEATPORT_PATH: entity_beatport,
    ENTITY_ART_PATH: entity_art,
    FOLLOWS_PATH: follows,
    FOLLOWS_SUGGESTIONS_PATH: follows_suggestions,
    FOLLOWS_FEED_PATH: follows_feed,
    FOLLOWS_SEARCH_PATH: follows_search,
    SIMILAR_PATH: similar,
    PLAYLISTS_PATH: playlists,
}

_POST_ROUTES: Dict[str, Callable[[Dict[str, Any], Any], Tuple[int, Dict[str, Any]]]] = {
    RUN_START_PATH: run_start,
    WANTLIST_ADD_PATH: wantlist_add,
    WANTLIST_REMOVE_PATH: wantlist_remove,
    WANTLIST_NOTE_PATH: wantlist_note,
    WANTLIST_BOUGHT_PATH: wantlist_bought,
    PLAYLIST_START_PATH: playlist_start,
    RESOLVE_START_PATH: resolve_start,
    FOLLOWS_ADD_PATH: follows_add,
    FOLLOWS_REMOVE_PATH: follows_remove,
    FOLLOWS_SEEN_PATH: follows_seen,
    FOLLOWS_CHECK_START_PATH: follows_check_start,
}

#: Every fixed path this module answers, and the templates of a run's own, for
#: tests and the contract.
GET_PATHS: Tuple[str, ...] = (
    *_GET_ROUTES,
    PREFIX + "runs/{id}",
    PREFIX + "runs/{id}/tracks",
    PREFIX + "runs/{id}/groups",
    PREFIX + "runs/{id}/groups/tracks",
    PREFIX + "runs/{id}/groups/summary",
    PREFIX + "runs/{id}/art",
    PREFIX + "tracks/{id}/art",
)

#: The routes of a run's own, by what follows the id, for the dispatch below.
_RUN_GET_ROUTES = (
    (_RUN_TRACKS_ROUTE, run_tracks),
    (_RUN_GROUPS_ROUTE, run_groups),
    (_RUN_GROUP_TRACKS_ROUTE, run_group_tracks),
    (_RUN_GROUP_SUMMARY_ROUTE, run_group_summary),
    (_RUN_ART_ROUTE, run_art),
)
POST_PATHS: Tuple[str, ...] = (
    *_POST_ROUTES,
    PREFIX + "runs/{id}/delete",
    PREFIX + "runs/{id}/continue",
)


def handles_get(path: str) -> bool:
    """True when this module answers a GET for ``path``."""
    return (
        path in _GET_ROUTES
        or bool(_RUN_ROUTE.match(path))
        or any(route.match(path) for route, _ in _RUN_GET_ROUTES)
        or bool(_TRACK_ART_ROUTE.match(path))
    )


def handles_post(path: str) -> bool:
    """True when this module answers a POST for ``path``."""
    return (
        path in _POST_ROUTES
        or bool(_RUN_DELETE_ROUTE.match(path))
        or bool(_RUN_CONTINUE_ROUTE.match(path))
    )


def handle_get(path: str, params: Dict[str, List[str]]) -> Tuple[int, Dict[str, Any]]:
    """Answer a GET, or raise."""
    handler = _GET_ROUTES.get(path)
    if handler is not None:
        return 200, handler(params)
    for route, answer in _RUN_GET_ROUTES:
        matched = route.match(path)
        if matched:
            return 200, answer(_id_in_path(matched.group(1), "run"), params)
    cover = _TRACK_ART_ROUTE.match(path)
    if cover:
        return 200, track_art(_id_in_path(cover.group(1), "track"), params)
    run = _RUN_ROUTE.match(path)
    if run:
        return 200, run_header(_id_in_path(run.group(1), "run"), params)
    raise not_found("NOT_FOUND", "Unknown path")


#: The writes that are one database transaction and nothing before it but reads,
#: so a "library busy" answer wrote nothing and the handler can run again while an
#: import or match holds the lock. Not ``wantlist/add`` (it may read Beatport
#: first) and not the two jobs that start Beatport work.
_WAITING_ROUTES = frozenset(
    {
        WANTLIST_REMOVE_PATH,
        WANTLIST_NOTE_PATH,
        WANTLIST_BOUGHT_PATH,
        FOLLOWS_ADD_PATH,
        FOLLOWS_REMOVE_PATH,
        FOLLOWS_SEEN_PATH,
    }
)


def handle_post(path: str, raw: bytes, *, job_store: Any) -> Tuple[int, Dict[str, Any]]:
    """Answer a POST, or raise."""
    data = _body(raw)
    handler = _POST_ROUTES.get(path)
    if handler is not None:
        if path in _WAITING_ROUTES:
            from cuepoint.services import busy_wait

            return busy_wait.retry_while_busy(
                lambda: handler(data, job_store),
                patience_seconds=busy_wait.REQUEST_PATIENCE_SECONDS,
                interval_seconds=busy_wait.REQUEST_INTERVAL_SECONDS,
            )
        return handler(data, job_store)
    again = _RUN_CONTINUE_ROUTE.match(path)
    if again:
        return run_continue(_id_in_path(again.group(1), "run"), data, job_store)
    delete = _RUN_DELETE_ROUTE.match(path)
    if delete:
        return 200, run_delete(_id_in_path(delete.group(1), "run"), data)
    raise not_found("NOT_FOUND", "Unknown path")


def status_for(exc: BaseException) -> Tuple[int, Dict[str, Any]]:
    """Map an exception from any handler here to a status and an envelope.

    A Beatport refusal always carries ``reason`` and ``retry_after``, so the
    renderer reads one shape whichever class it is.
    """
    from cuepoint.engine.jobs import JobTypeBusyError
    from cuepoint.engine.library_api import LibraryUnavailableError
    from cuepoint.exceptions.cuepoint_exceptions import (
        BeatportAPIError,
        ValidationError,
    )
    from cuepoint.services import busy_wait
    from cuepoint.services.beatport_api_client import classify_beatport_error

    if isinstance(exc, ApiError):
        return exc.status, exc.payload()
    if isinstance(exc, BeatportAPIError):
        kind = classify_beatport_error(exc)
        return _BEATPORT_STATUS[kind], error_payload(
            BEATPORT_REFUSED, exc.message, reason=kind, retry_after=exc.retry_after
        )
    if isinstance(exc, JobTypeBusyError):
        return 409, error_payload(
            DISCOVER_BUSY, str(exc), job_id=exc.job_id, job_type=exc.job_type
        )
    if isinstance(exc, (FilterRuleError, ValueError)):
        return 400, error_payload(INVALID_REQUEST, str(exc))
    if isinstance(exc, ValidationError):
        return 400, error_payload(INVALID_REQUEST, exc.message)
    if isinstance(exc, (DiscoverUnavailableError, LibraryUnavailableError)):
        return 503, error_payload("LIBRARY_UNAVAILABLE", str(exc))
    if busy_wait.database_busy(exc):
        from cuepoint.engine.sets_api import LIBRARY_BUSY, LIBRARY_BUSY_MESSAGE

        # Another writer (an import, a match) held the lock longer than the
        # request waited: a refusal to try again, not a reported bug.
        _logger.warning("[discover] library busy: %s", exc)
        return 503, error_payload(LIBRARY_BUSY, LIBRARY_BUSY_MESSAGE)
    _logger.warning("[discover] request failed: %s", exc, exc_info=exc)
    return 500, error_payload("DISCOVER_FAILED", str(exc))


__all__: Sequence[str] = (
    "BEATPORT_REFUSED",
    "DISCOVER_BUSY",
    "DiscoverUnavailableError",
    "GET_PATHS",
    "INVALID_REQUEST",
    "LIST_NAME_TAKEN",
    "LIST_NOT_FOUND",
    "POST_PATHS",
    "PREFIX",
    "REFUSAL_CODES",
    "RUN_NOT_FOUND",
    "RUN_RUNNING",
    "TRACK_NOT_FOUND",
    "handle_get",
    "handle_post",
    "handles_get",
    "handles_post",
    "run_to_dict",
    "status_for",
)
