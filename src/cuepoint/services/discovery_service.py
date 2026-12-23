#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Discovery over the library, as a kept run (DISCOVER-05, DEC-090, DEC-091).

inCrate's algorithm, ported rather than reinvented: **charts** in the chosen
genres and dates made by artists in the library, every track of each, then
**recent releases** from labels in the library, de-duplicated by Beatport
track id in the order found. What changes is what it reads, and what it keeps.

What it reads
-------------
- **The library, once, at start** (DEC-063, DEC-090). Its artists are every
  credited name (DISCOVER-03's credit index, read whole, not a capped facet);
  its labels every effective label, overrides included. A subset the user
  picked narrows them, by DISCOVER-03's ``name_key``. The scope as resolved is
  recorded in the run's ``params_json``, with its counts, so a run always says
  what it looked for.
- **Identity by id where resolution has one** (DEC-095). A chart counts when
  the Beatport artist who made it is one DISCOVER-04 linked to a library
  artist in scope, or, for a library artist resolution has linked to no id,
  when that artist's name has its key; a chart no artist made counts by its
  account's name. DISCOVER-01's recording showed
  why both: DJEFF's account is "OFFICIALDJEFFMUSIC". A label uses the Beatport
  id resolution linked to it; otherwise the name-lookup cache; only a miss
  asks Beatport, and its answer — "not found" included — is kept, so a second
  run makes no label searches. inCrate's hard-coded ``_CANONICAL_LABEL_IDS``
  is not ported (DEC-099).
- **DISCOVER-01's catalog methods**: ``charts``, ``chart_tracks``,
  ``label_tracks``, and ``search_label_by_name``. A chart listing names its
  artist, so only a matching chart costs a second request; inCrate read every
  chart's detail to find out.

What it keeps
-------------
The run is stored before Beatport is asked anything, and what it finds is
committed as it goes, at most once a second (:data:`FLUSH_INTERVAL_SECONDS`),
each commit one transaction: the catalog rows, the tracks the run had not
found yet at the next positions, and **every** reason each was found —
inCrate kept the first. A cancel keeps what was found and records
``cancelled``; a refusal every later request would repeat (a rejected token,
say) fails the run with DISCOVER-01's error class and keeps what was found;
so do :data:`~cuepoint.services.beatport_api_client.MAX_CONSECUTIVE_FAILURES`
failures in a row. One activity event, ``discovery.ran``, says how it ended.

Grouped results
---------------
What a run finds is also kept *grouped by where it came from* (migration 0030),
so the results can be shown as rows of cards. The rule, decided here and not in
the renderer (:func:`charts_mode`): with artists chosen, the charts read are the
ones those artists made, and every chosen artist is a card with their charts and
their new releases in the chosen genres and days; with none chosen, the charts
read are the general charts of the chosen genres; with "every artist in the
library" asked for, the charts any library artist made. Labels are cards of
their new releases in the chosen genres and days, and make no charts. A run
stored before groups has no cards and reads as one list.

Two things of inCrate's are deliberately not ported: the retry of *all*
genres when the chosen ones gave no chart tracks, which returned charts from
genres the user had not chosen; and "an empty list of artists means all" —
here ``None`` is all, and an empty selection is none.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from typing import (
    TypeVar,
    Any,
    Callable,
    Dict,
    Iterable,
    Iterator,
    List,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
)

from cuepoint.core.entity_names import name_key
from cuepoint.services.beatport_api_models import (
    CatalogArtist,
    CatalogChart,
    CatalogLabel,
    CatalogTrack,
)
from cuepoint.models.beatport_cache import (
    ENTITY_ARTIST,
    ENTITY_LABEL,
    BeatportNameLookup,
)
from cuepoint.models.discovery_run import (
    CHARTS_ARTISTS,
    CHARTS_GENRE,
    CHARTS_LIBRARY,
    GROUP_ARTIST,
    GROUP_CHART,
    GROUP_LABEL,
    OWNED_ALL,
    OWNED_HIDE,
    RUN_CANCELLED,
    RUN_FAILED,
    RUN_SUCCEEDED,
    SORT_FOUND,
    SOURCE_ARTIST_RELEASE,
    SOURCE_CHART,
    SOURCE_LABEL_RELEASE,
    DiscoveryRun,
    DiscoveryRunGroup,
    DiscoveryRunSource,
    GroupCard,
    GroupSelection,
    RunTracksPage,
)
from cuepoint.services.beatport_api import MAX_CHART_PAGES, MAX_PER_PAGE
from cuepoint.services.beatport_api_client import (
    ERROR_FORBIDDEN,
    ERROR_NO_TOKEN,
    ERROR_RATE_LIMITED,
    ERROR_REJECTED,
    MAX_CONSECUTIVE_FAILURES,
    REPEATING_ERROR_CLASSES,
    classify_beatport_error,
)
from cuepoint.services.beatport_catalog import entity_image, positive_id
from cuepoint.services.busy_wait import retry_while_busy
from cuepoint.services.interfaces import (
    IActivityService,
    IBeatportCatalogRepository,
    IDiscoveryRepository,
    IDiscoveryService,
    ITrackCreditRepository,
)

_logger = logging.getLogger(__name__)

#: How far back the charts reach when no dates are given: inCrate's default.
DEFAULT_CHART_DAYS = 30

#: How far back the label releases reach when no number is given or
#: configured: inCrate's ``incrate.new_releases_days`` default.
DEFAULT_NEW_RELEASES_DAYS = 30

#: The longest chart window, and the most days of releases, a run accepts. A
#: year of charts in a genre is already thousands of listing entries.
MAX_WINDOW_DAYS = 366

#: The most genres one run reads charts for.
MAX_GENRES = 50

#: How long "Beatport knows no label by this name" is trusted before a run
#: asks again. A label found is kept: Beatport's ids do not change.
NOT_FOUND_LOOKUP_MAX_AGE = timedelta(days=30)

#: How often a run commits what it has found, at most. A commit waits for the
#: disk, and one per chart or label took 4.4 of a mocked 5.7-second run at
#: 50,000 tracks; once a second, a crash loses at most a second's findings, and
#: a cancel or a failure loses none, since both commit before the run ends.
FLUSH_INTERVAL_SECONDS = 1.0

#: How long a run waits for a busy library before a write fails (J1), and the
#: pause between tries; each try already waits SQLite's own busy timeout.
BUSY_PATIENCE_SECONDS = 30.0
BUSY_INTERVAL_SECONDS = 0.25

_T = TypeVar("_T")

#: How many found tracks a run holds before committing them anyway.
FLUSH_TRACKS = 1000

#: The activity event every run records, whatever its outcome.
EVENT_DISCOVERY_RAN = "discovery.ran"

#: The error a run left open by a crash is closed with (DISCOVER-02's fourth
#: binding note).
INTERRUPTED_ERROR = "CuePoint stopped before the run finished"

#: The most explicitly chosen artists one dig looks up: each costs a search at
#: worst and a listing of releases, so a very long list is cut, and the dig says so.
MAX_PICKED_ARTISTS = 200

#: The stages a run reports its progress in.
STAGE_CHARTS = "Reading charts"
STAGE_ARTISTS = "Reading artists' new releases"
STAGE_LABELS = "Resolving labels"
STAGE_RELEASES = "Reading releases"

_STOPPED_BECAUSE = {
    ERROR_NO_TOKEN: "you are not signed in to Beatport",
    ERROR_REJECTED: "Beatport refused the sign-in",
    ERROR_FORBIDDEN: "this sign-in is not allowed to read the catalog",
    ERROR_RATE_LIMITED: "Beatport asked CuePoint to slow down",
}

_FAILED = object()


class DiscoverySource(Protocol):
    """What a run needs from ``BeatportApi`` (DISCOVER-01)."""

    def require_token(self) -> None:
        """Raise a ``no_token`` ``BeatportAPIError`` when there is no token."""
        ...

    def charts(
        self,
        genre_id: Optional[int],
        since: date,
        until: date,
        *,
        on_page: Optional[Callable[[], None]] = None,
        on_cut: Optional[Callable[[], None]] = None,
    ) -> List[CatalogChart]:
        """Charts in a genre published in a window, newest first.

        ``on_page`` runs after each page and may raise to stop; ``on_cut`` runs
        when charts were left unread.
        """
        ...

    def chart_tracks(self, chart_id: int) -> List[CatalogTrack]:
        """Every track of a chart, in chart order."""
        ...

    def search_label_by_name(self, name: str) -> Optional[int]:
        """A label's Beatport id by name, or None."""
        ...

    def label_tracks(
        self, label_id: int, since: date, until: Optional[date] = None
    ) -> List[CatalogTrack]:
        """A label's tracks released in a window, newest first."""
        ...

    def artist_tracks(
        self, artist_id: int, since: date, until: Optional[date] = None
    ) -> List[CatalogTrack]:
        """An artist's tracks released in a window, newest first."""
        ...

    def search_artist_by_name(self, name: str) -> Optional[int]:
        """An artist's Beatport id by exact name, or None."""
        ...

    def get_track(
        self,
        track_id: int,
        timeout: Optional[float] = None,
        retry_on_timeout: bool = True,
        wait_on_rate_limit: bool = True,
    ) -> Optional[CatalogTrack]:
        """One catalog track by id, or None."""
        ...

    def get_artist(
        self,
        artist_id: int,
        timeout: Optional[float] = None,
        retry_on_timeout: bool = True,
        wait_on_rate_limit: bool = True,
    ) -> Optional[CatalogArtist]:
        """An artist by id (with its picture, when Beatport names one)."""
        ...

    def get_label(
        self,
        label_id: int,
        timeout: Optional[float] = None,
        retry_on_timeout: bool = True,
        wait_on_rate_limit: bool = True,
    ) -> Optional[CatalogLabel]:
        """A label by id (with its picture, when Beatport names one)."""
        ...


@dataclass(frozen=True)
class DiscoveryRequest:
    """What one run is asked to do, with every default filled in.

    Attributes:
        genre_ids: The genres to read charts in; none reads no charts.
        charts_from: The first day a chart may be published.
        charts_to: The last.
        new_releases_days: How many days back label releases are read, when
            no release dates are given.
        releases_from: The first day a release may be dated; with
            ``releases_to``, replaces ``new_releases_days``.
        releases_to: The last.
        artists: The library artists to match chart makers against, as the
            user named them; ``None`` for every artist in the library.
        labels: The library labels to read releases from; ``None`` for all.
        include_user_charts: With no artist chosen, also read the charts made by
            ordinary Beatport users (a chart with no linked artist). Beatport's
            own genre charts page lists only charts with an artist, so off, the
            default, reads only those.
    """

    genre_ids: Tuple[int, ...]
    charts_from: date
    charts_to: date
    new_releases_days: int
    artists: Optional[Tuple[str, ...]] = None
    labels: Optional[Tuple[str, ...]] = None
    include_user_charts: bool = False
    releases_from: Optional[date] = None
    releases_to: Optional[date] = None

    def __post_init__(self) -> None:
        """Validate the request."""
        if len(self.genre_ids) > MAX_GENRES:
            raise ValueError(f"A run reads at most {MAX_GENRES} genres")
        if any(positive_id(g) != g for g in self.genre_ids):
            raise ValueError(f"Genre ids are positive whole numbers: {self.genre_ids}")
        if len(set(self.genre_ids)) != len(self.genre_ids):
            raise ValueError("A genre is named once")
        if self.charts_from > self.charts_to:
            raise ValueError("The chart window ends before it starts")
        if (self.charts_to - self.charts_from).days >= MAX_WINDOW_DAYS:
            raise ValueError(f"The chart window is at most {MAX_WINDOW_DAYS} days")
        if (self.releases_from is None) != (self.releases_to is None):
            raise ValueError("Release dates are given as both a start and an end")
        if self.releases_from is not None and self.releases_to is not None:
            if self.releases_from > self.releases_to:
                raise ValueError("The release window ends before it starts")
            if (self.releases_to - self.releases_from).days >= MAX_WINDOW_DAYS:
                raise ValueError(
                    f"The release window is at most {MAX_WINDOW_DAYS} days"
                )
        days = self.new_releases_days
        # With release dates the days are not used, so they are not checked.
        if self.releases_from is None:
            if isinstance(days, bool) or not isinstance(days, int):
                raise ValueError("new_releases_days is a whole number of days")
            if not 1 <= days <= MAX_WINDOW_DAYS:
                raise ValueError(f"new_releases_days is 1 to {MAX_WINDOW_DAYS}")
        if not isinstance(self.include_user_charts, bool):
            raise ValueError("include_user_charts is true or false")
        for names in (self.artists, self.labels):
            if names is not None and any(
                not isinstance(n, str) or not n.strip() for n in names
            ):
                raise ValueError("A picked artist or label is a name")


def charts_mode(request: DiscoveryRequest) -> str:
    """Which charts a request reads: the rule that decides what row one holds.

    - A chosen artist, or several: the charts *they* made (``artists``).
    - Every artist in the library (``artists`` of ``None``): the charts any
      library artist made (``library``), as a run always read them.
    - No artist chosen (an empty selection): the general charts of the chosen
      genres, by anyone (``genre``). With artists chosen there are no general
      genre charts.
    """
    if request.artists is None:
        return CHARTS_LIBRARY
    return CHARTS_ARTISTS if len(request.artists) > 0 else CHARTS_GENRE


@dataclass
class _State:
    """A run's progress, as it goes."""

    run_id: int
    counts: Dict[str, int] = field(default_factory=dict)
    in_a_row: int = 0
    releases: Set[int] = field(default_factory=set)
    pending_tracks: List[CatalogTrack] = field(default_factory=list)
    pending_sources: List[DiscoveryRunSource] = field(default_factory=list)
    pending_groups: List[DiscoveryRunGroup] = field(default_factory=list)
    groups: Dict[Tuple[str, str], DiscoveryRunGroup] = field(default_factory=dict)
    artist_ids: Dict[str, int] = field(default_factory=dict)
    last_flush: float = 0.0
    # What is fully read, for a later continue (saved with the next flush).
    done_genres: Set[int] = field(default_factory=set)
    done_charts: Set[int] = field(default_factory=set)
    done_artists: Set[str] = field(default_factory=set)
    done_labels: Set[str] = field(default_factory=set)
    # Genres whose chart listing was too long to read to its end.
    cut_genres: Set[int] = field(default_factory=set)
    progress_dirty: bool = False

    def progress(self) -> Dict[str, List[Any]]:
        """The units fully read, as ``params_json`` keeps them."""
        return {
            "genres": sorted(self.done_genres),
            "charts": sorted(self.done_charts),
            "artists": sorted(self.done_artists),
            "labels": sorted(self.done_labels),
            "charts_cut": sorted(self.cut_genres),
        }

    def mark(self, done: Set[Any], unit: Any) -> None:
        """Note a unit fully read."""
        if unit not in done:
            done.add(unit)
            self.progress_dirty = True


@dataclass(frozen=True)
class _Scope:
    """What a run looks at, once resolved: the library names and Beatport ids."""

    mode: str
    artists: List[Tuple[str, str]]
    linked_artists: Dict[int, str]
    labels: List[Tuple[str, str]]
    linked_labels: Dict[str, int]
    releases_from: date
    releases_to: date


class RunNotContinuable(ValueError):
    """A run that cannot be continued: ``reason`` is ``running`` or ``finished``."""

    def __init__(self, run_id: int, reason: str) -> None:
        super().__init__(f"Discovery run {run_id} is {reason}")
        self.reason = reason


class _Cancelled(Exception):
    pass


class _Stopped(Exception):
    def __init__(self, error_class: str, message: str) -> None:
        super().__init__(message)
        self.error_class = error_class
        self.message = message


def _names(values: Optional[Iterable[str]]) -> Optional[Tuple[str, ...]]:
    """Picked names as given, trimmed, each once; ``None`` stays "all"."""
    if values is None:
        return None
    if isinstance(values, str):
        raise ValueError("Picked names are a list, not one string")
    cleaned: List[str] = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError(f"A picked name is text, got {value!r}")
        text = value.strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return tuple(cleaned)


def _pick(
    library: Sequence[Tuple[str, str]], picked: Optional[Tuple[str, ...]]
) -> List[Tuple[str, str]]:
    """The library's ``(key, name)`` entries a selection names, in key order."""
    if picked is None:
        return list(library)
    wanted = {name_key(n) for n in picked}
    return [entry for entry in library if entry[0] in wanted]


def local_date(moment: datetime) -> date:
    """The user's date at ``moment``: a window of days is counted in their days,
    as inCrate's ``date.today()`` counted it, while timestamps stay UTC."""
    return moment.astimezone().date() if moment.tzinfo is not None else moment.date()


def lookup_is_current(lookup: Optional[BeatportNameLookup], now: datetime) -> bool:
    """True when a cached name search answers without asking Beatport again.

    A label found is kept for good, since Beatport's ids do not change; "not
    found" is trusted for :data:`NOT_FOUND_LOOKUP_MAX_AGE`. Discovery and the
    Label page (DISCOVER-07) both ask this, so one rule decides when a name is
    searched again.
    """
    if lookup is None:
        return False
    return lookup.found or lookup.looked_up_at >= (
        (now - NOT_FOUND_LOOKUP_MAX_AGE).isoformat()
    )


def _count(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}"


def summary_line(run: DiscoveryRun) -> str:
    """The activity feed's sentence for a run that has ended.

    A run is a "dig" wherever a person reads it (M398, M422): "Dig found 3,643
    tracks from 290 charts". What it read comes after "from", and a part that is
    nothing is left out rather than said as "0 releases"; a dig that read
    neither says only what it found.
    """
    found = f"found {_count(run.tracks_found, 'track', 'tracks')}"
    read = [
        _count(n, one, many)
        for n, one, many in (
            (run.charts_read, "chart", "charts"),
            (run.releases_read, "release", "releases"),
        )
        if n > 0
    ]
    if read:
        found += " from " + " and ".join(read)
    if run.outcome == RUN_SUCCEEDED:
        return f"Dig {found}"
    if run.outcome == RUN_CANCELLED:
        return f"Dig cancelled; {found}"
    reason = (
        _STOPPED_BECAUSE.get(run.error_class, "Beatport could not be reached")
        if run.error_class is not None
        else "of an error"
    )
    return f"Dig stopped because {reason}; {found}"


class DiscoveryService(IDiscoveryService):
    """Runs discovery over the library and reads the runs it kept."""

    def __init__(
        self,
        runs: IDiscoveryRepository,
        credits: ITrackCreditRepository,
        beatport: DiscoverySource,
        activity_service: Optional[IActivityService] = None,
        config_service: Optional[Any] = None,
        *,
        catalog: IBeatportCatalogRepository,
        max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic: Callable[[], float] = time.monotonic,
        busy_patience_seconds: float = BUSY_PATIENCE_SECONDS,
    ) -> None:
        if max_consecutive_failures < 1:
            raise ValueError("max_consecutive_failures must be at least 1")
        self._runs = runs
        self._credits = credits
        self._catalog = catalog
        self._beatport = beatport
        self._activity = activity_service
        self._config = config_service
        self._max_failures = max_consecutive_failures
        self._clock = clock
        self._monotonic = monotonic
        self._busy_patience = busy_patience_seconds

    # --------------------------------------------------------------- asking

    def require_token(self) -> None:
        """Refuse, as ``no_token``, when no Beatport token is configured.

        Raises:
            BeatportAPIError: Classified ``no_token``.
        """
        self._beatport.require_token()

    def request(
        self,
        genre_ids: Optional[Iterable[int]] = None,
        charts_from: Optional[date] = None,
        charts_to: Optional[date] = None,
        new_releases_days: Optional[int] = None,
        artists: Optional[Iterable[str]] = None,
        labels: Optional[Iterable[str]] = None,
        include_user_charts: bool = False,
        releases_from: Optional[date] = None,
        releases_to: Optional[date] = None,
    ) -> DiscoveryRequest:
        """A run's request, with inCrate's defaults for what is not given.

        Genres default to ``incrate.discovery_genre_ids`` and the release days
        to ``incrate.new_releases_days`` (the config keys keep their prefix,
        the phase's cross-cutting fact 7); the charts to the last
        :data:`DEFAULT_CHART_DAYS` days.

        Raises:
            ValueError: If a value is not one a run can use.
        """
        today = local_date(self._clock())
        until = charts_to or today
        since = charts_from or (until - timedelta(days=DEFAULT_CHART_DAYS))
        if genre_ids is None:
            genres = self._configured_genres()
        else:
            genres = []
            for value in genre_ids:
                genre = positive_id(value)
                if genre is None or isinstance(value, bool):
                    raise ValueError(
                        f"A genre id is a positive whole number, got {value!r}"
                    )
                if genre not in genres:
                    genres.append(genre)
        days = (
            self._configured_days() if new_releases_days is None else new_releases_days
        )
        return DiscoveryRequest(
            genre_ids=tuple(genres),
            charts_from=since,
            charts_to=until,
            new_releases_days=days,
            artists=_names(artists),
            labels=_names(labels),
            include_user_charts=include_user_charts,
            releases_from=releases_from,
            releases_to=releases_to,
        )

    def _configured_genres(self) -> List[int]:
        raw = self._config_value("incrate.discovery_genre_ids")
        if not isinstance(raw, (list, tuple)):
            return []
        genres: List[int] = []
        for value in raw:
            genre = positive_id(value)
            if genre is not None and genre not in genres:
                genres.append(genre)
        return genres[:MAX_GENRES]

    def _configured_days(self) -> int:
        raw = self._config_value("incrate.new_releases_days")
        days = positive_id(raw) if raw is not None else None
        if days is None or days > MAX_WINDOW_DAYS:
            return DEFAULT_NEW_RELEASES_DAYS
        return days

    def _config_value(self, key: str) -> Any:
        if self._config is None:
            return None
        try:
            return self._config.get(key)
        except Exception:  # noqa: BLE001 — a broken config falls back to defaults
            return None

    # -------------------------------------------------------------- running

    def run(
        self,
        request: DiscoveryRequest,
        *,
        job_id: Optional[str] = None,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> DiscoveryRun:
        """Run discovery and return the run as it ended.

        ``on_progress`` is told ``(stage, done, total)``; ``should_cancel`` is
        asked before every Beatport request. A run that fails for a reason
        other than Beatport — a bug, a database error while running — is
        still ended as ``failed`` with that reason, so no run is left open.
        """
        now = self._clock()
        today = local_date(now)
        artists = _pick(self._credits.library_artists(), request.artists)
        labels = _pick(self._credits.library_labels(), request.labels)
        artist_names = dict(artists)
        linked_artists = {
            beatport_id: key
            for beatport_id, key in self._credits.artist_ids_by_key().items()
            if key in artist_names
        }
        label_names = dict(labels)
        linked_labels = {
            key: beatport_id
            for key, beatport_id in self._credits.label_ids_by_key().items()
            if key in label_names
        }
        if request.releases_from is not None and request.releases_to is not None:
            releases_from, releases_to = request.releases_from, request.releases_to
        else:
            # N days is N calendar days, today included, so 366 is a window the
            # limit accepts and a continue can rebuild (Z4).
            releases_from = today - timedelta(
                days=max(request.new_releases_days - 1, 0)
            )
            releases_to = today
        mode = charts_mode(request)
        artists_asked = len(artists)
        if mode == CHARTS_ARTISTS and artists_asked > MAX_PICKED_ARTISTS:
            artists = artists[:MAX_PICKED_ARTISTS]
            artist_names = dict(artists)
            linked_artists = {
                i: k for i, k in linked_artists.items() if k in artist_names
            }
        params = {
            "capped": {
                "artists_asked": artists_asked,
                "artists_kept": len(artists),
            },
            "charts_mode": mode,
            "include_user_charts": request.include_user_charts,
            "genre_ids": list(request.genre_ids),
            "charts_from": request.charts_from.isoformat(),
            "charts_to": request.charts_to.isoformat(),
            # Kept only when it decided the window: a run over chosen dates
            # would otherwise list the configured default it never used.
            "new_releases_days": (
                None if request.releases_from is not None else request.new_releases_days
            ),
            "releases_from": releases_from.isoformat(),
            "releases_to": releases_to.isoformat(),
            "artists": {
                "picked": None if request.artists is None else list(request.artists),
                "count": len(artists),
                "linked_ids": len(linked_artists),
                "scope": [{"key": k, "name": n} for k, n in artists],
            },
            "labels": {
                "picked": None if request.labels is None else list(request.labels),
                "count": len(labels),
                "linked_ids": len(linked_labels),
                "scope": [{"key": k, "name": n} for k, n in labels],
            },
        }
        run = self._runs.start_run(
            DiscoveryRun(
                started_at=now.isoformat(),
                params_json=json.dumps(params, ensure_ascii=False),
                job_id=job_id,
                artists_in_scope=len(artists),
                labels_in_scope=len(labels),
            )
        )
        assert run.id is not None
        state = _State(
            run_id=run.id,
            counts={
                "artists_in_scope": len(artists),
                "labels_in_scope": len(labels),
                "labels_resolved": 0,
                "charts_read": 0,
                "releases_read": 0,
            },
        )
        scope = _Scope(
            mode,
            artists,
            linked_artists,
            labels,
            linked_labels,
            releases_from,
            releases_to,
        )
        return self._drive(state, request, scope, on_progress, should_cancel)

    def check_continuable(self, run_id: int) -> DiscoveryRun:
        """The run, when it stopped partway and so can continue.

        Raises:
            LookupError: If there is no such run.
            RunNotContinuable: If it is running, or it finished.
        """
        run = self._runs.get_run(run_id)
        if run is None:
            raise LookupError(f"No discovery run {run_id}")
        if run.is_running:
            raise RunNotContinuable(run_id, "running")
        if run.outcome == RUN_SUCCEEDED:
            raise RunNotContinuable(run_id, "finished")
        return run

    def continue_run(
        self,
        run_id: int,
        *,
        job_id: Optional[str] = None,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> DiscoveryRun:
        """Pick a run that stopped partway up where it stopped.

        The same run: its id, ``started_at`` and tracks stay, it reads as
        running again, and it ends in the usual outcomes. The request is
        rebuilt from the scope the run recorded (not the library as it is now),
        and charts, artists and labels the run recorded as fully read are not
        asked for again. A run stored before progress was recorded has none, so
        it re-reads everything; what it finds is deduplicated by the store
        (tracks and reasons are kept once), so it still adds only what is
        missing, and only costs the requests.

        Raises:
            LookupError: If there is no such run.
            RunNotContinuable: If it is running, or it finished.
        """
        run = self.check_continuable(run_id)
        params = run.params
        scope_artists = params.get("artists") or {}
        scope_labels = params.get("labels") or {}
        picked_artists = scope_artists.get("picked")
        picked_labels = scope_labels.get("picked")
        releases_from = date.fromisoformat(params["releases_from"])
        releases_to = date.fromisoformat(params["releases_to"])
        request = DiscoveryRequest(
            genre_ids=tuple(int(g) for g in params.get("genre_ids") or ()),
            charts_from=date.fromisoformat(params["charts_from"]),
            charts_to=date.fromisoformat(params["charts_to"]),
            new_releases_days=int(
                params.get("new_releases_days") or self._configured_days()
            ),
            artists=None if picked_artists is None else tuple(picked_artists),
            labels=None if picked_labels is None else tuple(picked_labels),
            include_user_charts=bool(params.get("include_user_charts", False)),
            releases_from=releases_from,
            releases_to=releases_to,
        )
        artists = [
            (str(e["key"]), str(e["name"])) for e in scope_artists.get("scope", [])
        ]
        labels = [
            (str(e["key"]), str(e["name"])) for e in scope_labels.get("scope", [])
        ]
        artist_keys = {key for key, _ in artists}
        label_keys = {key for key, _ in labels}
        scope = _Scope(
            params.get("charts_mode") or charts_mode(request),
            artists,
            {
                beatport_id: key
                for beatport_id, key in self._credits.artist_ids_by_key().items()
                if key in artist_keys
            },
            labels,
            {
                key: beatport_id
                for key, beatport_id in self._credits.label_ids_by_key().items()
                if key in label_keys
            },
            releases_from,
            releases_to,
        )
        done = params.get("progress") or {}
        state = _State(
            run_id=run_id,
            counts={
                "artists_in_scope": run.artists_in_scope,
                "labels_in_scope": run.labels_in_scope,
                "labels_resolved": run.labels_resolved,
                "charts_read": run.charts_read,
                "releases_read": run.releases_read,
            },
            done_genres={int(g) for g in done.get("genres", [])},
            done_charts={int(c) for c in done.get("charts", [])},
            done_artists={str(a) for a in done.get("artists", [])},
            done_labels={str(x) for x in done.get("labels", [])},
            cut_genres={int(g) for g in done.get("charts_cut", [])},
        )
        # Every read happens before the run is reopened: a failure here leaves
        # it stopped, not "running" with nothing to end it.
        state.releases.update(
            source.source_id
            for source in self._runs.run_sources(run_id)
            if source.source_type in (SOURCE_LABEL_RELEASE, SOURCE_ARTIST_RELEASE)
        )
        for card in self._runs.run_groups(run_id):
            state.groups[(card.group.kind, card.group.key)] = card.group
            if card.group.kind == GROUP_ARTIST and card.group.beatport_id:
                state.artist_ids.setdefault(card.group.key, card.group.beatport_id)
        self._runs.reopen_run(run_id, job_id)
        return self._drive(state, request, scope, on_progress, should_cancel)

    def _drive(
        self,
        state: _State,
        request: DiscoveryRequest,
        scope: _Scope,
        on_progress: Optional[Callable[[str, int, int], None]],
        should_cancel: Optional[Callable[[], bool]],
    ) -> DiscoveryRun:
        """Read what is not read yet, then end the run in one of its outcomes."""
        state.last_flush = self._monotonic()
        cancel = should_cancel or (lambda: False)
        progress = on_progress or (lambda stage, done, total: None)
        mode, artists, labels = scope.mode, scope.artists, scope.labels
        artist_names = dict(artists)
        outcome, error, error_class = RUN_SUCCEEDED, None, None
        try:
            # An explicit pick is a card each, found or not; "every" is only
            # the ones that found something.
            if request.artists is not None:
                for key, name in artists:
                    self._group(state, GROUP_ARTIST, key, name)
            if request.labels is not None:
                for key, name in labels:
                    self._group(state, GROUP_LABEL, key, name)
            self._read_charts(
                state,
                request,
                mode,
                artist_names,
                scope.linked_artists,
                progress,
                cancel,
            )
            if mode == CHARTS_ARTISTS:
                self._read_artist_releases(
                    state,
                    request,
                    artists,
                    scope.linked_artists,
                    scope.releases_from,
                    scope.releases_to,
                    progress,
                    cancel,
                )
            resolved = self._resolve_labels(
                state, labels, scope.linked_labels, progress, cancel
            )
            self._read_releases(
                state,
                request,
                resolved,
                scope.releases_from,
                scope.releases_to,
                progress,
                cancel,
            )
            self._flush(state)
        except _Cancelled:
            outcome = RUN_CANCELLED
        except _Stopped as stopped:
            outcome, error, error_class = (
                RUN_FAILED,
                stopped.message,
                stopped.error_class,
            )
        except Exception as exc:  # noqa: BLE001 — the run is ended, not left open
            _logger.warning(
                "[discover] run %s failed: %s", state.run_id, exc, exc_info=True
            )
            outcome, error = RUN_FAILED, str(exc) or type(exc).__name__
        if outcome != RUN_SUCCEEDED:
            try:
                self._flush(state)
            except Exception as exc:  # noqa: BLE001 — the run must still be closed
                _logger.warning(
                    "[discover] run %s: could not save what it held: %s",
                    state.run_id,
                    exc,
                )
        try:
            self._waiting(
                lambda: self._runs.update_counts(state.run_id, _stored_counts(state))
            )
        except Exception as exc:  # noqa: BLE001 — closing the run matters more
            _logger.warning(
                "[discover] run %s: could not save its counts: %s", state.run_id, exc
            )
        ended = self._waiting(
            lambda: self._runs.finish_run(
                state.run_id,
                outcome,
                self._clock().isoformat(),
                error=error,
                error_class=error_class,
            )
        )
        self._record(ended)
        return ended

    def _ask(
        self,
        state: _State,
        cancel: Callable[[], bool],
        call: Callable[..., Any],
        *args: Any,
    ) -> Any:
        """One Beatport request, with the run's cancel and failure rules.

        Returns the answer, or :data:`_FAILED` for a failure the run carries on
        past.

        Raises:
            _Cancelled: If the run was asked to stop.
            _Stopped: On a refusal every later request would repeat, or on the
                last of too many failures in a row.
        """
        if cancel():
            raise _Cancelled()
        try:
            answer = call(*args)
        except _Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001 — classified and counted
            kind = classify_beatport_error(exc)
            state.in_a_row += 1
            _logger.warning(
                "[discover] run %s: %s%r failed (%s): %s",
                state.run_id,
                getattr(call, "__name__", "request"),
                args,
                kind,
                exc,
            )
            if kind in REPEATING_ERROR_CLASSES or state.in_a_row >= self._max_failures:
                raise _Stopped(kind, str(exc) or kind) from exc
            return _FAILED
        state.in_a_row = 0
        return answer

    def _record(self, run: DiscoveryRun) -> None:
        if self._activity is None:
            return
        detail = {
            "run_id": run.id,
            "outcome": run.outcome,
            "tracks_found": run.tracks_found,
            "charts_read": run.charts_read,
            "releases_read": run.releases_read,
            "artists_in_scope": run.artists_in_scope,
            "labels_in_scope": run.labels_in_scope,
            "labels_resolved": run.labels_resolved,
            "error_class": run.error_class,
        }
        try:
            self._activity.record_event(EVENT_DISCOVERY_RAN, summary_line(run), detail)
        except Exception as exc:  # noqa: BLE001 — the feed is best-effort
            _logger.debug(
                "[activity] could not record discovery run %s: %s", run.id, exc
            )

    def _store(
        self,
        state: _State,
        tracks: Sequence[CatalogTrack],
        sources: Sequence[DiscoveryRunSource],
    ) -> None:
        """Hold what a chart or label gave, committing at most once a second."""
        state.pending_tracks.extend(tracks)
        state.pending_sources.extend(sources)
        if (
            len(state.pending_tracks) >= FLUSH_TRACKS
            or self._monotonic() - state.last_flush >= FLUSH_INTERVAL_SECONDS
        ):
            self._flush(state)

    def _waiting(self, work: Callable[[], _T]) -> _T:
        """Run one run-store write again while the library is busy (J1)."""
        return retry_while_busy(
            work,
            patience_seconds=self._busy_patience,
            interval_seconds=BUSY_INTERVAL_SECONDS,
        )

    def _flush(self, state: _State) -> None:
        """Commit what the run holds, with its counts, in one transaction.

        A busy library is waited out; if the write still fails, the rows stay
        held for the next flush rather than being lost.
        """
        state.last_flush = self._monotonic()
        tracks, sources = state.pending_tracks, state.pending_sources
        groups = state.pending_groups
        if tracks or sources or groups:
            state.pending_tracks, state.pending_sources = [], []
            state.pending_groups = []
            stamp = self._clock().isoformat()
            counts = _stored_counts(state)
            try:
                self._waiting(
                    lambda: self._runs.record_found(
                        state.run_id, tracks, sources, stamp, counts, groups
                    )
                )
            except Exception:
                state.pending_tracks[:0] = tracks
                state.pending_sources[:0] = sources
                state.pending_groups[:0] = groups
                raise
        if state.progress_dirty:
            # After the rows it describes, so it never runs ahead of them.
            self._waiting(
                lambda: self._runs.save_progress(state.run_id, state.progress())
            )
            state.progress_dirty = False

    def _group(
        self,
        state: _State,
        kind: str,
        key: str,
        name: str,
        *,
        beatport_id: Optional[int] = None,
        owner_key: Optional[str] = None,
        curator: Optional[str] = None,
        art_url: Optional[str] = None,
    ) -> None:
        """Note a card, keeping what is known of it; written with the next flush."""
        known = state.groups.get((kind, key))
        if known is not None:
            if (
                (beatport_id is None or known.beatport_id is not None)
                and (art_url is None or known.art_url is not None)
                and (curator is None or known.curator is not None)
            ):
                return
            group = DiscoveryRunGroup(
                run_id=state.run_id,
                kind=kind,
                key=key,
                name=known.name,
                position=known.position,
                beatport_id=known.beatport_id or beatport_id,
                owner_key=known.owner_key or owner_key,
                curator=known.curator or curator,
                art_url=known.art_url or art_url,
            )
        else:
            group = DiscoveryRunGroup(
                run_id=state.run_id,
                kind=kind,
                key=key,
                name=name,
                position=len(state.groups),
                beatport_id=beatport_id,
                owner_key=owner_key,
                curator=curator,
                art_url=art_url,
            )
        state.groups[(kind, key)] = group
        state.pending_groups.append(group)

    # --- charts

    def _read_charts(
        self,
        state: _State,
        request: DiscoveryRequest,
        mode: str,
        artist_names: Dict[str, str],
        linked: Dict[int, str],
        progress: Callable[[str, int, int], None],
        cancel: Callable[[], bool],
    ) -> None:
        # Charts by library artists need artists to match; general charts do not.
        genres = request.genre_ids if (artist_names or mode == CHARTS_GENRE) else ()
        progress(STAGE_CHARTS, 0, len(genres))
        seen: Set[int] = set(state.done_charts)

        def check_cancel() -> None:
            if cancel():
                raise _Cancelled()

        def charts_of(genre: int, since: date, until: date) -> List[CatalogChart]:
            return self._beatport.charts(
                genre,
                since,
                until,
                on_page=check_cancel,
                on_cut=lambda: state.mark(state.cut_genres, genre),
            )

        for done, genre_id in enumerate(genres):
            if genre_id in state.done_genres:
                progress(STAGE_CHARTS, done + 1, len(genres))
                continue
            complete = True
            charts = self._ask(
                state,
                cancel,
                charts_of,
                genre_id,
                request.charts_from,
                request.charts_to,
            )
            if charts is not _FAILED:
                # With no artist chosen, every artist's chart of the genre in the dates is
                # read (users' charts too, when the run asks).
                for chart in charts:
                    if chart.id in seen:
                        continue
                    if mode == CHARTS_GENRE:
                        # Beatport's genre charts page lists only charts with a
                        # linked artist; users' own charts are read on request.
                        if chart.artist is None and not request.include_user_charts:
                            continue
                        owner_name: Optional[str] = None
                    else:
                        owner_name = chart_curator(chart, artist_names, linked)
                        if owner_name is None:
                            continue
                    seen.add(chart.id)
                    tracks = self._ask(
                        state, cancel, self._beatport.chart_tracks, chart.id
                    )
                    if tracks is _FAILED:
                        complete = False
                        continue
                    curator = (
                        chart.artist.name if chart.artist else chart.owner_name
                    ) or None
                    owner_key = name_key(owner_name) if owner_name else None
                    self._group(
                        state,
                        GROUP_CHART,
                        str(chart.id),
                        chart.name,
                        beatport_id=chart.id,
                        owner_key=owner_key,
                        curator=curator,
                        art_url=chart.image_url,
                    )
                    # A chart read has its card, so a continued run that reads
                    # a chart again (an old run keeps no progress) counts it once.
                    state.counts["charts_read"] = sum(
                        1 for kind, _ in state.groups if kind == GROUP_CHART
                    )
                    if owner_key is not None and owner_name is not None:
                        # "Every artist": a card for each one who made a chart.
                        self._group(
                            state,
                            GROUP_ARTIST,
                            owner_key,
                            owner_name,
                            beatport_id=chart.artist.id if chart.artist else None,
                        )
                        if chart.artist is not None:
                            state.artist_ids.setdefault(owner_key, chart.artist.id)
                    self._store(
                        state,
                        tracks,
                        [
                            DiscoveryRunSource(
                                run_id=state.run_id,
                                beatport_track_id=track.id,
                                source_type=SOURCE_CHART,
                                source_id=chart.id,
                                group_key=str(chart.id),
                                matched_on=owner_name or curator or chart.name,
                                source_name=chart.name,
                                source_url=chart.url,
                            )
                            for track in tracks
                        ],
                    )
                    state.mark(state.done_charts, chart.id)
            else:
                complete = False
            if complete:
                state.mark(state.done_genres, genre_id)
            progress(STAGE_CHARTS, done + 1, len(genres))

    # --- artists

    def _read_artist_releases(
        self,
        state: _State,
        request: DiscoveryRequest,
        artists: Sequence[Tuple[str, str]],
        linked: Dict[int, str],
        since: date,
        until: date,
        progress: Callable[[str, int, int], None],
        cancel: Callable[[], bool],
    ) -> None:
        """Each chosen artist's new releases in the chosen genres and days.

        An artist's Beatport id is, in order: the one resolution linked to
        them, the one a chart of theirs named, the cached name search, and
        only then a search, whose answer (a miss too) is kept as a label's is.
        An artist Beatport does not know keeps its card with nothing under it.
        """
        progress(STAGE_ARTISTS, 0, len(artists))
        ids_by_key = {key: beatport_id for beatport_id, key in linked.items()}
        for key_, found_id in state.artist_ids.items():
            ids_by_key.setdefault(key_, found_id)
        cached = self._runs.lookups(
            ENTITY_ARTIST, [key for key, _ in artists if key not in ids_by_key]
        )
        now = self._clock()
        for done, (key, name) in enumerate(artists):
            if key in state.done_artists:
                progress(STAGE_ARTISTS, done + 1, len(artists))
                continue
            asked_ok = True
            beatport_id: Optional[int] = ids_by_key.get(key)
            lookup = cached.get(key)
            if (
                beatport_id is None
                and lookup is not None
                and lookup_is_current(lookup, now)
            ):
                beatport_id = lookup.beatport_id
            elif beatport_id is None:
                answer = self._ask(
                    state, cancel, self._beatport.search_artist_by_name, name
                )
                asked_ok = answer is not _FAILED
                if answer is not _FAILED:
                    beatport_id = positive_id(answer)
                    self._runs.save_lookup(
                        BeatportNameLookup(
                            kind=ENTITY_ARTIST,
                            name_key=key,
                            looked_up_at=self._clock().isoformat(),
                            beatport_id=beatport_id,
                        )
                    )
            if beatport_id is not None:
                tracks = self._ask(
                    state,
                    cancel,
                    self._beatport.artist_tracks,
                    beatport_id,
                    since,
                    until,
                )
                art = (
                    None
                    if tracks is _FAILED
                    else entity_image(ENTITY_ARTIST, beatport_id, tracks)
                )
                self._keep_entity_art(ENTITY_ARTIST, beatport_id, art)
                self._group(
                    state,
                    GROUP_ARTIST,
                    key,
                    name,
                    beatport_id=beatport_id,
                    art_url=art,
                )
                asked_ok = tracks is not _FAILED
                if tracks is not _FAILED:
                    released = _in_genres(
                        (t for t in tracks if t.release_id is not None),
                        request.genre_ids,
                    )
                    state.releases.update(
                        t.release_id for t in released if t.release_id
                    )
                    state.counts["releases_read"] = len(state.releases)
                    self._store(
                        state,
                        released,
                        [
                            DiscoveryRunSource(
                                run_id=state.run_id,
                                beatport_track_id=track.id,
                                source_type=SOURCE_ARTIST_RELEASE,
                                source_id=int(track.release_id or 0),
                                group_key=key,
                                matched_on=name,
                                source_name=track.release_name or None,
                            )
                            for track in released
                        ],
                    )
            if asked_ok:
                state.mark(state.done_artists, key)
            progress(STAGE_ARTISTS, done + 1, len(artists))

    # --- labels

    def _resolve_labels(
        self,
        state: _State,
        labels: Sequence[Tuple[str, str]],
        linked: Dict[str, int],
        progress: Callable[[str, int, int], None],
        cancel: Callable[[], bool],
    ) -> List[Tuple[str, str, int]]:
        """Each label in scope with a Beatport id, as ``(key, name, id)``, in order."""
        progress(STAGE_LABELS, 0, len(labels))
        cached = self._runs.lookups(
            ENTITY_LABEL, [key for key, _ in labels if key not in linked]
        )
        now = self._clock()
        resolved: List[Tuple[str, str, int]] = []
        already = sum(1 for key, _ in labels if key in state.done_labels)
        for done, (key, name) in enumerate(labels):
            if key in state.done_labels:
                # Read by an earlier pass of this run: not resolved again.
                progress(STAGE_LABELS, done + 1, len(labels))
                continue
            beatport_id: Optional[int] = linked.get(key)
            lookup = cached.get(key)
            if (
                beatport_id is None
                and lookup is not None
                and lookup_is_current(lookup, now)
            ):
                beatport_id = lookup.beatport_id
            elif beatport_id is None:
                answer = self._ask(
                    state, cancel, self._beatport.search_label_by_name, name
                )
                if answer is not _FAILED:
                    beatport_id = positive_id(answer)
                    self._runs.save_lookup(
                        BeatportNameLookup(
                            kind=ENTITY_LABEL,
                            name_key=key,
                            looked_up_at=self._clock().isoformat(),
                            beatport_id=beatport_id,
                        )
                    )
            if beatport_id is not None:
                resolved.append((key, name, beatport_id))
                state.counts["labels_resolved"] = len(resolved) + already
            progress(STAGE_LABELS, done + 1, len(labels))
        self._runs.update_counts(state.run_id, _stored_counts(state))
        return resolved

    # --- releases

    def _read_releases(
        self,
        state: _State,
        request: DiscoveryRequest,
        labels: Sequence[Tuple[str, str, int]],
        since: date,
        until: date,
        progress: Callable[[str, int, int], None],
        cancel: Callable[[], bool],
    ) -> None:
        progress(STAGE_RELEASES, 0, len(labels))
        for done, (key, name, label_id) in enumerate(labels):
            tracks = self._ask(
                state, cancel, self._beatport.label_tracks, label_id, since, until
            )
            if tracks is not _FAILED:
                released = _in_genres(
                    (t for t in tracks if t.release_id is not None), request.genre_ids
                )
                state.releases.update(t.release_id for t in released if t.release_id)
                state.counts["releases_read"] = len(state.releases)
                art = entity_image(ENTITY_LABEL, label_id, tracks)
                self._keep_entity_art(ENTITY_LABEL, label_id, art)
                if released or (GROUP_LABEL, key) in state.groups:
                    self._group(
                        state,
                        GROUP_LABEL,
                        key,
                        name,
                        beatport_id=label_id,
                        art_url=art,
                    )
                self._store(
                    state,
                    released,
                    [
                        DiscoveryRunSource(
                            run_id=state.run_id,
                            beatport_track_id=track.id,
                            source_type=SOURCE_LABEL_RELEASE,
                            source_id=int(track.release_id or 0),
                            group_key=key,
                            matched_on=name,
                            source_name=track.release_name or None,
                        )
                        for track in released
                    ],
                )
                state.mark(state.done_labels, key)
            progress(STAGE_RELEASES, done + 1, len(labels))

    # ------------------------------------------------------------- reading

    def close_interrupted(self) -> List[int]:
        """End every run a crash left open, as failed, keeping what it found."""
        return self._runs.close_interrupted(
            self._clock().isoformat(), INTERRUPTED_ERROR
        )

    def list_runs(self, limit: int = 50, offset: int = 0) -> List[DiscoveryRun]:
        """Runs, newest first."""
        return self._runs.list_runs(limit, offset)

    def count_runs(self) -> int:
        """How many runs are kept, running ones included."""
        return self._runs.count_runs()

    def get_run(self, run_id: int) -> Optional[DiscoveryRun]:
        """One run, or None."""
        return self._runs.get_run(run_id)

    def run_tracks(
        self,
        run_id: int,
        owned: str = OWNED_HIDE,
        sort: str = SORT_FOUND,
        descending: bool = False,
        offset: int = 0,
        limit: int = 100,
    ) -> RunTracksPage:
        """A window of a run's tracks, owned hidden by default (DEC-092).

        Raises:
            LookupError: If there is no such run.
            ValueError: If the filter, sort or window is not one a run answers.
        """
        if self._runs.get_run(run_id) is None:
            raise LookupError(f"No discovery run {run_id}")
        return self._runs.run_tracks(run_id, owned, sort, descending, offset, limit)

    def visible_track_ids(
        self,
        run_id: int,
        owned: str = OWNED_HIDE,
        sort: str = SORT_FOUND,
        descending: bool = False,
    ) -> List[int]:
        """Every Beatport track id a run's list shows, in the list's order.

        What "a run's visible tracks" are when a push is asked for them
        (DISCOVER-06's second binding note): more than any window the renderer
        has loaded. They are read with the list's own filter and order, so a
        push holds exactly the tracks the table would show, ownership as it is
        now included.

        Raises:
            LookupError: If there is no such run.
            ValueError: If the filter or sort is not one a run answers.
        """
        if self._runs.get_run(run_id) is None:
            raise LookupError(f"No discovery run {run_id}")
        return self._runs.run_track_ids(run_id, owned, sort, descending)

    def delete_run(self, run_id: int) -> bool:
        """Delete an ended run; True when it existed.

        Raises:
            ValueError: If it is still running.
        """
        return self._runs.delete_run(run_id)

    # -------------------------------------------------------------- groups

    def run_groups(self, run_id: int) -> List[GroupCard]:
        """The cards a run's results are grouped into, as they stand now.

        Empty for a run stored before groups existed.

        Raises:
            LookupError: If there is no such run.
        """
        self._require_run(run_id)
        asked = self._runs.groups_art_read(run_id)
        return [
            replace(card, art_pending=True)
            if card.group.art_url is None
            and card.group.kind in (GROUP_ARTIST, GROUP_LABEL)
            and card.group.beatport_id is not None
            and (run_id, card.group.kind, card.group.key) not in _ART_MISSES
            and (card.group.kind, card.group.key) not in asked
            else card
            for card in self._runs.run_groups(run_id)
        ]

    def group_tracks(
        self,
        run_id: int,
        groups: Sequence[Tuple[str, str]],
        owned: str = OWNED_HIDE,
        sort: str = SORT_FOUND,
        descending: bool = False,
        offset: int = 0,
        limit: int = 100,
    ) -> RunTracksPage:
        """A window of the tracks of some cards, merged, owned hidden by default.

        Raises:
            LookupError: If there is no such run.
            ValueError: If a card, the filter, the sort or the window is not
                one a run answers.
        """
        self._require_run(run_id)
        return self._runs.run_tracks(
            run_id, owned, sort, descending, offset, limit, groups=groups
        )

    def group_selection(
        self, run_id: int, groups: Sequence[Tuple[str, str]]
    ) -> GroupSelection:
        """How many distinct tracks some ticked cards hold, and how many are owned.

        Raises:
            LookupError: If there is no such run.
            ValueError: If a card is not one a run answers.
        """
        self._require_run(run_id)
        return self._runs.group_selection(run_id, groups)

    def group_track_ids(
        self,
        run_id: int,
        groups: Sequence[Tuple[str, str]],
        owned: str = OWNED_ALL,
    ) -> List[int]:
        """Every distinct Beatport track id of some cards, in first-seen order.

        Raises:
            LookupError: If there is no such run.
            ValueError: If a card is not one a run answers.
        """
        self._require_run(run_id)
        return self._runs.group_track_ids(run_id, groups, owned)

    def group_art_url(self, run_id: int, kind: str, key: str) -> Optional[str]:
        """The picture Beatport named for a card, for the engine's thumbnailer only.

        A run asks Beatport for no picture of its own: a chart's came with its
        listing, an artist's with their tracks' credits, a label's with its
        releases. A card none of those named is asked for here, when somebody
        looks at it, by its Beatport id, with a short timeout, no retry and no
        wait on a rate limit; the answer is kept on the card, a card Beatport
        named no picture for included, so it is not asked again after a restart.
        A failure is not asked again until the engine restarts. A rate limit is
        no answer about the card: every on-view lookup waits out its
        ``Retry-After`` (a minute when it gave none) and the card is asked for
        again after it.
        """
        self._require_run(run_id)
        art = self._runs.group_art(run_id, kind, key)
        if art is not None or kind not in (GROUP_ARTIST, GROUP_LABEL):
            return art
        asked = (run_id, kind, key)
        group = self._runs.group_ref(run_id, kind, key)
        if group is None or group.beatport_id is None or asked in _ART_MISSES:
            return None
        if (kind, key) in self._runs.groups_art_read(run_id):
            return None
        with _one_read_per_entity(kind, group.beatport_id):
            return self._group_art_from_entity(
                run_id, kind, key, group.beatport_id, asked
            )

    def _group_art_from_entity(
        self,
        run_id: int,
        kind: str,
        key: str,
        beatport_id: int,
        asked: Tuple[int, str, str],
    ) -> Optional[str]:
        """A card's picture from the entity's shared row, or asked by id (under its lock)."""
        # The picture of the same artist or label may already be known: a
        # follow, a page or another dig asked for it (DEC-318).
        shared = self._catalog.entity_art([(kind, beatport_id)]).get(
            (kind, beatport_id)
        )
        if shared is not None and shared.image_url is not None:
            self._runs.set_group_art(run_id, kind, key, shared.image_url)
            return shared.image_url
        if shared is not None and not shared.asks(self._clock()):
            self._runs.mark_group_art_read(run_id, kind, key)
            return None
        if self._rate_limited():
            return None
        try:
            found = self._read_entity(kind, beatport_id)
        except Exception as exc:  # noqa: BLE001 — a missing picture is not an error
            _logger.debug("[discover] no picture for %s %s: %s", kind, key, exc)
            # A rate limit says nothing about the card: it is asked again later.
            if not self._note_rate_limit(exc):
                _ART_MISSES.add(asked)
            return None
        art = found.image_url if found is not None else None
        self._catalog.set_entity_art(kind, beatport_id, art, self._clock().isoformat())
        if art is None:
            self._runs.mark_group_art_read(run_id, kind, key)
        else:
            self._runs.set_group_art(run_id, kind, key, art)
        return art

    def entity_art_url(self, kind: str, beatport_id: int) -> Optional[str]:
        """The picture of a Beatport artist or label, for the engine's thumbnailer only.

        Following's lists, the suggestions and the Artist and Label pages show
        it (DEC-318). It was kept when a listing, a dig or an earlier look
        named it. Otherwise it is asked for here, once, when somebody looks, by
        id, with the budget of a card's: a short timeout, no retry, no wait on
        a rate limit. The answer, "none" included, is kept; a "none" is asked
        again after 30 days. Signed out, nothing is asked and nothing is kept. A
        failure is not asked again until the engine restarts. A rate limit is
        no answer: it pauses every on-view picture lookup and is not recorded.

        Raises:
            ValueError: If ``kind`` is not an artist or a label.
        """
        if kind not in (ENTITY_ARTIST, ENTITY_LABEL):
            raise ValueError("kind is artist or label")
        with _one_read_per_entity(kind, beatport_id):
            known = self._catalog.entity_art([(kind, beatport_id)]).get(
                (kind, beatport_id)
            )
            if known is not None and known.image_url is not None:
                return known.image_url
            if known is not None and not known.asks(self._clock()):
                return None
            if (kind, beatport_id) in _ENTITY_ART_MISSES:
                return None
            try:
                self._beatport.require_token()
            except Exception:  # noqa: BLE001 — signed out: no picture, and no memory of it
                return None
            if self._rate_limited():
                return None
            try:
                found = self._read_entity(kind, beatport_id)
            except Exception as exc:  # noqa: BLE001 — a missing picture is not an error
                _logger.debug(
                    "[discover] no picture for %s %s: %s", kind, beatport_id, exc
                )
                if not self._note_rate_limit(exc):
                    _ENTITY_ART_MISSES.add((kind, beatport_id))
                return None
            art = found.image_url if found is not None else None
            self._catalog.set_entity_art(
                kind, beatport_id, art, self._clock().isoformat()
            )
            return art

    def _read_entity(self, kind: str, beatport_id: int) -> Any:
        """One artist or label by id, with the budget of an on-view picture."""
        options: Dict[str, Any] = {
            "timeout": _COVER_TIMEOUT_SECONDS,
            "retry_on_timeout": False,
            "wait_on_rate_limit": False,
        }
        if kind == ENTITY_ARTIST:
            return self._beatport.get_artist(beatport_id, **options)
        return self._beatport.get_label(beatport_id, **options)

    def _keep_entity_art(self, kind: str, beatport_id: int, art: Optional[str]) -> None:
        """Keep a picture a listing carried as the entity's own; no picture is no row."""
        if art is not None:
            self._catalog.set_entity_art(
                kind, beatport_id, art, self._clock().isoformat()
            )

    def _rate_limited(self) -> bool:
        """Whether Beatport said to wait and the time has not yet passed."""
        return self._monotonic() < _RATE_LIMITED_UNTIL[0]

    def _note_rate_limit(self, error: BaseException) -> bool:
        """Record a 429 for every on-view lookup; True when ``error`` was one."""
        if classify_beatport_error(error) != ERROR_RATE_LIMITED:
            return False
        wait = getattr(error, "retry_after", None)
        seconds = (
            float(wait)
            if isinstance(wait, (int, float)) and wait > 0
            else _RATE_LIMIT_PAUSE_SECONDS
        )
        _RATE_LIMITED_UNTIL[0] = max(
            _RATE_LIMITED_UNTIL[0], self._monotonic() + seconds
        )
        return True

    def track_art_url(self, run_id: int, track_id: int) -> Optional[str]:
        """The release cover of a track a run found, or None.

        Only a track this run found is answered; see :meth:`cached_track_art_url`.

        Raises:
            LookupError: If there is no such run.
        """
        self._require_run(run_id)
        if track_id not in self._runs.tracks_in_run(run_id, [track_id]):
            return None
        return self.cached_track_art_url(track_id)

    def cached_track_art_url(self, track_id: int) -> Optional[str]:
        """The release cover of a cached Beatport track, for the thumbnailer only.

        It was kept with the track when a read named it. A track cached before
        covers were kept was never asked for one: it is asked for here, once,
        when somebody looks at it, with a short timeout, no retry and no wait
        on a rate limit; the answer, a miss included, is kept on the track. Signed
        out, nothing is asked and nothing is remembered. A failure is not asked
        again until the engine restarts.
        """
        found = self._catalog.release_cover(track_id)
        if found is None:
            return None
        url, read = found
        if url is not None or read or track_id in _COVER_MISSES:
            return url
        try:
            self._beatport.require_token()
        except Exception:  # noqa: BLE001 — signed out: no picture, and no memory of it
            return None
        if self._rate_limited():
            return None
        try:
            track = self._beatport.get_track(
                track_id,
                timeout=_COVER_TIMEOUT_SECONDS,
                retry_on_timeout=False,
                wait_on_rate_limit=False,
            )
        except Exception as exc:  # noqa: BLE001 — a missing picture is not an error
            _logger.debug("[discover] no cover for track %s: %s", track_id, exc)
            # A rate limit says nothing about the track: it is asked again later.
            if not self._note_rate_limit(exc):
                _COVER_MISSES.add(track_id)
            return None
        url = track.release_image_url if track is not None else None
        self._catalog.set_release_cover(track_id, url)
        return url

    def run_notes(self, run_id: int) -> List[str]:
        """What a run left out on purpose, in words, so the page can say so."""
        run = self._runs.get_run(run_id)
        if run is None:
            raise LookupError(f"No discovery run {run_id}")
        params = run.params
        found = params.get("capped")
        capped: Dict[str, Any] = found if isinstance(found, dict) else {}
        notes: List[str] = []
        asked, kept = capped.get("artists_asked"), capped.get("artists_kept")
        if isinstance(asked, int) and isinstance(kept, int) and kept < asked:
            notes.append(
                f"Only the first {kept:,} of the {asked:,} artists you chose were looked up: "
                f"a dig reads at most {MAX_PICKED_ARTISTS:,}."
            )
        progress = params.get("progress")
        cut = progress.get("charts_cut") if isinstance(progress, dict) else None
        if isinstance(cut, list) and cut:
            notes.append(
                f"Not every chart was read: {_count(len(cut), 'genre has', 'genres have')} "
                f"more than {MAX_CHART_PAGES * MAX_PER_PAGE:,} charts in these dates. "
                "Choose fewer days to read them all."
            )
        return notes

    def _require_run(self, run_id: int) -> None:
        if self._runs.get_run(run_id) is None:
            raise LookupError(f"No discovery run {run_id}")


#: Tracks whose cover Beatport could not be asked for (an error), per process.
_COVER_MISSES: Set[int] = set()

#: How long a cover lookup waits for Beatport: nobody is waiting on it.
_COVER_TIMEOUT_SECONDS = 8.0

#: Cards whose picture Beatport could not give when asked, per process.
_ART_MISSES: Set[Tuple[int, str, str]] = set()

#: Artists and labels (``(kind, id)``) whose picture Beatport could not give when
#: asked by id, per process.
_ENTITY_ART_MISSES: Set[Tuple[str, int]] = set()

#: The artists and labels (``(kind, id)``) a picture is being asked for right now, each with
#: its lock and the threads holding or waiting on it, per process.
_ENTITY_ART_READS: Dict[Tuple[str, int], List[Any]] = {}
_ENTITY_ART_READS_GUARD = threading.Lock()


@contextmanager
def _one_read_per_entity(kind: str, beatport_id: int) -> Iterator[None]:
    """Lets one thread at a time look up and ask for an entity's picture.

    A second thread missing the same artist or label (a card and a follow, or two
    of either) waits, then finds the row the first kept and asks Beatport nothing.
    Other entities are not held up. The lock is dropped from the table when nobody
    holds or waits on it.
    """
    key = (kind, int(beatport_id))
    with _ENTITY_ART_READS_GUARD:
        entry = _ENTITY_ART_READS.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _ENTITY_ART_READS_GUARD:
            entry[1] -= 1
            if entry[1] == 0:
                _ENTITY_ART_READS.pop(key, None)


#: Until when (on the monotonic clock) Beatport asked every on-view picture lookup to wait, per
#: process: a 429 to any of them, a track's cover or a card's picture, pauses them all.
_RATE_LIMITED_UNTIL: List[float] = [0.0]

#: How long a 429 that gave no ``Retry-After`` pauses the lookups.
_RATE_LIMIT_PAUSE_SECONDS = 60.0


def _in_genres(
    tracks: Iterable[CatalogTrack], genre_ids: Sequence[int]
) -> List[CatalogTrack]:
    """The tracks in the chosen genres; every track when no genre was chosen.

    A track Beatport gave no genre is left out when genres were chosen: it
    cannot be shown to be in them.
    """
    if not genre_ids:
        return list(tracks)
    wanted = set(genre_ids)
    return [track for track in tracks if track.genre_id in wanted]


def chart_curator(
    chart: CatalogChart, artist_names: Dict[str, str], linked: Dict[int, str]
) -> Optional[str]:
    """The library artist a chart is in scope for, as the library names it.

    DEC-095: where CuePoint knows a library artist's Beatport id, that id is
    who the artist is. So a chart a Beatport artist made counts for:

    - the library artist resolution linked that artist's id to; or else
    - the library artist whose key its name has — but only one resolution
      linked to no id at all. An artist known by id is not matched by name, so
      a chart by someone else of the same name does not count.

    A chart no artist made counts by the name of the account that published
    it, the only signal it carries, and only for a library artist known by no
    id (the rule above). None when it counts for nobody.
    """
    if chart.artist is not None:
        key = linked.get(chart.artist.id)
        if key is None:
            candidate = name_key(chart.artist.name)
            if candidate in artist_names and candidate not in set(linked.values()):
                key = candidate
        return artist_names[key] if key is not None else None
    if chart.owner_name:
        candidate = name_key(chart.owner_name)
        # The same rule as an artist's chart: an artist known by id is not
        # matched by an account's name (Z3).
        if candidate in set(linked.values()):
            return None
        return artist_names.get(candidate)
    return None


def _stored_counts(state: _State) -> Dict[str, int]:
    return {
        name: state.counts[name]
        for name in ("labels_resolved", "charts_read", "releases_read")
    }
