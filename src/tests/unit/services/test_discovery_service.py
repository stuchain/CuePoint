#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Discovery over the library, kept as runs (DISCOVER-05).

Every test runs the real service over a real library database — tracks written
through ``TrackRepository``, so the credit index and label keys are the ones an
import writes — and DISCOVER-01's real ``BeatportApi`` over
:class:`~tests.fixtures.beatport_world.BeatportWorld`, an in-memory Beatport
that counts every request. inCrate's own ``run_discovery`` retired in
DISCOVER-12; :class:`TestWhatParityWithInCrateEstablished` keeps what the
parity test against it had shown, as values.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pytest

from cuepoint.models.discovery_run import (
    OWNED_ALL,
    OWNED_ONLY,
    RUN_CANCELLED,
    RUN_FAILED,
    RUN_SUCCEEDED,
    SORT_ARTIST,
    SORT_RELEASE_DATE,
    SORT_TITLE,
    DiscoveryRun,
)
from cuepoint.models.library_track import LibraryTrack
from cuepoint.persistence.activity_repository import ActivityRepository
from cuepoint.persistence.beatport_catalog_repository import BeatportCatalogRepository
from cuepoint.persistence.discovery_repository import DiscoveryRepository
from cuepoint.persistence.track_credit_repository import TrackCreditRepository
from cuepoint.persistence.track_metadata_repository import TrackMetadataRepository
from cuepoint.persistence.track_repository import TrackRepository
from cuepoint.services.activity_service import ActivityService
from cuepoint.services.beatport_api import BeatportApi
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.discovery_service import (
    DEFAULT_CHART_DAYS,
    DEFAULT_NEW_RELEASES_DAYS,
    EVENT_DISCOVERY_RAN,
    INTERRUPTED_ERROR,
    MAX_WINDOW_DAYS,
    NOT_FOUND_LOOKUP_MAX_AGE,
    STAGE_CHARTS,
    STAGE_LABELS,
    STAGE_RELEASES,
    DiscoveryRequest,
    DiscoveryService,
)
from cuepoint.services.migration_runner import MigrationRunner
from tests.fixtures.beatport_library import accept, catalog_track
from tests.fixtures.beatport_world import BeatportWorld, Chart

TODAY = date(2026, 9, 23)
NOW = datetime.combine(TODAY, time(12), tzinfo=timezone.utc)

NIGHTFALL = (40211, "Nightfall Audio")
MARA = (301001, "Mara Veil")
DJEFF = (132419, "DJEFF")

#: The library: three artists, two labels. "Cold Room" is not on Beatport.
LIBRARY = [
    ("One", "Mara Veil", "Nightfall Audio"),
    ("Two", "DJEFF", "Cold Room"),
    ("Three", "Kiko", "NIGHTFALL-AUDIO"),
]


class Clock:
    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class Config:
    def __init__(self, values: Dict[str, Any]) -> None:
        self.values = values

    def get(self, key: str, default: Any = None) -> Any:
        return self.values.get(key, default)


def standard_world(today: date = TODAY) -> BeatportWorld:
    """Charts in two chosen genres and one not, and one label's releases.

    - C1 (genre 5, 3 days ago) by Mara Veil: tracks 1, 2, 3.
    - C2 (genre 5, 5 days ago) by DJEFF, whose account is named otherwise:
      tracks 3 and 4 — track 3's second reason.
    - C3 (genre 6) by no artist, published by the account "Kiko": track 5.
    - C4 (genre 6) by an artist not in the library: track 6.
    - C5 (genre 5) by Mara Veil but 60 days old; C6 by Mara Veil in genre 7.
    - Nightfall Audio: release 700 (2 days ago) with tracks 7 and 8, release
      701 (4 days ago) with track 2 — track 2's second reason — and release
      702 (90 days ago) with track 9.
    """
    world = BeatportWorld()
    day = lambda n: today - timedelta(days=n)  # noqa: E731
    for track_id in range(1, 7):
        world.add_track(track_id, day(20), (1, "Elsewhere"), (600 + track_id, "R"))
    world.add_track(7, day(2), NIGHTFALL, (700, "Lantern EP"), [MARA])
    world.add_track(8, day(2), NIGHTFALL, (700, "Lantern EP"))
    world.add_track(2, day(4), NIGHTFALL, (701, "Signal EP"))
    world.add_track(9, day(90), NIGHTFALL, (702, "Old EP"))
    world.add_track(10, day(20), (1, "Elsewhere"), (610, "R"))
    world.add_chart(
        Chart(1, "Mara's September", (5,), day(3), (1, 2, 3), MARA, "Mara Veil")
    )
    world.add_chart(
        Chart(2, "DJEFF picks", (5, 6), day(5), (3, 4), DJEFF, "OFFICIALDJEFFMUSIC")
    )
    world.add_chart(Chart(3, "Kiko's crate", (6,), day(10), (5,), None, "Kiko"))
    world.add_chart(Chart(4, "A stranger", (6,), day(1), (6,), (999, "Stranger"), "x"))
    world.add_chart(Chart(5, "Mara's July", (5,), day(60), (10,), MARA, "Mara Veil"))
    world.add_chart(Chart(6, "Mara elsewhere", (7,), day(3), (10,), MARA, "Mara Veil"))
    return world


@pytest.fixture
def db(tmp_path):
    service = DatabaseService(db_path=tmp_path / "cuepoint.db")
    MigrationRunner(service).migrate()
    yield service
    service.close_all()


def add_library(db, rows: Sequence[Tuple[str, str, Optional[str]]]) -> List[int]:
    TrackRepository(db).add_many(
        [
            LibraryTrack(rekordbox_track_id=f"rb{i}", title=t, artist=a, label=lab)
            for i, (t, a, lab) in enumerate(rows, start=1)
        ]
    )
    return [
        int(r["id"]) for r in db.connect().execute("SELECT id FROM tracks ORDER BY id")
    ]


@pytest.fixture
def library(db) -> List[int]:
    return add_library(db, LIBRARY)


@pytest.fixture
def world() -> BeatportWorld:
    return standard_world()


def make(
    db, world, clock=None, config=None, activity=True, **kwargs
) -> DiscoveryService:
    return DiscoveryService(
        DiscoveryRepository(db),
        TrackCreditRepository(db),
        BeatportApi(world),
        ActivityService(ActivityRepository(db), TrackRepository(db))
        if activity
        else None,
        config,
        clock=clock or Clock(),
        catalog=BeatportCatalogRepository(db),
        **kwargs,
    )


def request(service: DiscoveryService, **kwargs: Any) -> DiscoveryRequest:
    kwargs.setdefault("genre_ids", [5, 6])
    return service.request(**kwargs)


def found(db, run_id: int) -> List[int]:
    page = DiscoveryRepository(db).run_tracks(run_id, owned=OWNED_ALL, limit=500)
    return [row.track.beatport_track_id for row in page.rows]


def reasons(db, run_id: int) -> Dict[int, List[Tuple[str, int, str]]]:
    by_track: Dict[int, List[Tuple[str, int, str]]] = {}
    for s in DiscoveryRepository(db).run_sources(run_id):
        by_track.setdefault(s.beatport_track_id, []).append(
            (s.source_type, s.source_id, s.matched_on)
        )
    return by_track


def events(db) -> List[Dict[str, Any]]:
    return [
        {"type": r[0], "summary": r[1], "detail": json.loads(r[2])}
        for r in db.connect().execute(
            "SELECT type, summary, detail_json FROM activity_events ORDER BY id"
        )
    ]


def searches(world: BeatportWorld) -> int:
    return len(world.paths("catalog/search")) + len(
        [p for p in world.paths("catalog/labels") if p == "catalog/labels"]
    )


# ------------------------------------------------------------------ request


class TestTheRequest:
    def test_defaults_come_from_config_and_incrate(self, db):
        config = Config(
            {
                "incrate.discovery_genre_ids": [5, "6", 5, "x", -1],
                "incrate.new_releases_days": 14,
            }
        )
        asked = make(db, BeatportWorld(), config=config).request()
        assert asked == DiscoveryRequest(
            genre_ids=(5, 6),
            charts_from=TODAY - timedelta(days=DEFAULT_CHART_DAYS),
            charts_to=TODAY,
            new_releases_days=14,
        )

    def test_with_no_config_there_are_no_genres_and_thirty_days(self, db):
        asked = make(db, BeatportWorld()).request()
        assert (asked.genre_ids, asked.new_releases_days) == (
            (),
            DEFAULT_NEW_RELEASES_DAYS,
        )

    @pytest.mark.parametrize("days", [0, 367, "30", None, 10.5])
    def test_nonsense_configured_days_fall_back(self, db, days):
        config = Config({"incrate.new_releases_days": days})
        assert (
            make(db, BeatportWorld(), config=config).request().new_releases_days == 30
        )

    def test_a_config_that_raises_falls_back(self, db):
        class Broken:
            def get(self, key, default=None):
                raise RuntimeError("config gone")

        asked = make(db, BeatportWorld(), config=Broken()).request()
        assert (asked.genre_ids, asked.new_releases_days) == ((), 30)

    def test_given_values_win_and_names_are_cleaned(self, db):
        asked = make(db, BeatportWorld()).request(
            genre_ids=[6, 5, 6],
            charts_from=date(2026, 9, 1),
            charts_to=date(2026, 9, 10),
            new_releases_days=7,
            artists=[" Mara Veil ", "", "Mara Veil", "Kiko"],
            labels=[],
        )
        assert asked == DiscoveryRequest(
            (6, 5), date(2026, 9, 1), date(2026, 9, 10), 7, ("Mara Veil", "Kiko"), ()
        )

    def test_only_the_end_of_the_window_given(self, db):
        asked = make(db, BeatportWorld()).request(charts_to=date(2026, 5, 31))
        assert asked.charts_from == date(2026, 5, 1)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"genre_ids": [True]},
            {"genre_ids": [0]},
            {"genre_ids": ["house"]},
            {"genre_ids": list(range(1, 52))},
            {"charts_from": date(2026, 9, 10), "charts_to": date(2026, 9, 1)},
            {"charts_from": TODAY - timedelta(days=MAX_WINDOW_DAYS)},
            {"new_releases_days": 0},
            {"new_releases_days": MAX_WINDOW_DAYS + 1},
            {"new_releases_days": True},
            {"releases_from": date(2026, 9, 1)},
            {"releases_to": date(2026, 9, 1)},
            {"releases_from": date(2026, 9, 10), "releases_to": date(2026, 9, 1)},
            {
                "releases_from": TODAY - timedelta(days=MAX_WINDOW_DAYS),
                "releases_to": TODAY,
            },
            {"artists": "Mara Veil"},
            {"labels": [3]},
        ],
    )
    def test_what_a_run_cannot_use_is_refused(self, db, kwargs):
        with pytest.raises(ValueError):
            make(db, BeatportWorld()).request(**kwargs)


class TestTheReleaseDates:
    def test_given_dates_are_carried_to_the_request(self, db):
        asked = make(db, BeatportWorld()).request(
            releases_from=date(2026, 9, 1), releases_to=date(2026, 9, 30)
        )
        assert (asked.releases_from, asked.releases_to) == (
            date(2026, 9, 1),
            date(2026, 9, 30),
        )

    def test_without_them_the_request_has_none(self, db):
        asked = make(db, BeatportWorld()).request()
        assert (asked.releases_from, asked.releases_to) == (None, None)

    def test_a_past_range_reads_releases_between_the_two_dates_not_up_to_today(
        self, db, library, world
    ):
        service = make(db, world)
        run = service.run(
            request(
                service,
                genre_ids=[],
                labels=["Nightfall Audio"],
                releases_from=TODAY - timedelta(days=100),
                releases_to=TODAY - timedelta(days=80),
            )
        )
        assert run.outcome == RUN_SUCCEEDED
        # Only the 90 days old release is inside the range.
        assert found(db, run.id) == [9]
        assert run.params["releases_from"] == (TODAY - timedelta(days=100)).isoformat()
        assert run.params["releases_to"] == (TODAY - timedelta(days=80)).isoformat()
        # The configured days did not decide this window, so the run does not list them.
        assert run.params["new_releases_days"] is None

    def test_with_dates_the_unused_days_are_not_checked(self, db):
        asked = make(db, BeatportWorld()).request(
            releases_from=date(2026, 9, 1),
            releases_to=date(2026, 9, 30),
            new_releases_days=0,
        )
        assert asked.releases_from == date(2026, 9, 1)

    def test_without_dates_the_window_is_the_last_days_up_to_today(
        self, db, library, world
    ):
        service = make(db, world)
        run = service.run(request(service, genre_ids=[], new_releases_days=30))
        assert run.params["releases_to"] == TODAY.isoformat()
        assert run.params["new_releases_days"] == 30


# ---------------------------------------------------------------------- run


class TestARun:
    def test_it_finds_chart_tracks_then_release_tracks_in_first_seen_order(
        self, db, library, world
    ):
        service = make(db, world)
        run = service.run(request(service))
        assert run.outcome == RUN_SUCCEEDED
        assert found(db, run.id) == [1, 2, 3, 4, 5, 7, 8]

    def test_every_reason_is_kept_not_only_the_first(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service))
        why = reasons(db, run.id)
        assert why[3] == [("chart", 1, "Mara Veil"), ("chart", 2, "DJEFF")]
        assert why[2] == [
            ("chart", 1, "Mara Veil"),
            ("label_release", 701, "NIGHTFALL-AUDIO"),
        ]
        assert why[5] == [("chart", 3, "Kiko")]
        assert why[7] == [("label_release", 700, "NIGHTFALL-AUDIO")]

    def test_a_reason_names_its_source(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service))
        sources = {
            (s.source_type, s.source_id): s
            for s in DiscoveryRepository(db).run_sources(run.id)
        }
        chart = sources[("chart", 2)]
        assert (chart.source_name, chart.source_url) == (
            "DJEFF picks",
            "https://www.beatport.com/chart/chart-2/2",
        )
        release = sources[("label_release", 700)]
        assert (release.source_name, release.source_url) == ("Lantern EP", None)

    def test_its_counts(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service))
        assert (
            run.artists_in_scope,
            run.labels_in_scope,
            run.labels_resolved,
            run.charts_read,
            run.releases_read,
            run.tracks_found,
        ) == (3, 2, 1, 3, 2, 7)

    def test_only_matching_charts_cost_a_second_request(self, db, library, world):
        service = make(db, world)
        service.run(request(service))
        read = sorted(p for p in world.paths("catalog/charts/") if p.endswith("tracks"))
        assert read == [f"catalog/charts/{c}/tracks" for c in (1, 2, 3)]

    def test_every_found_track_is_in_the_catalog_cache(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service))
        cached = BeatportCatalogRepository(db).get_tracks(found(db, run.id))
        assert set(cached) == {1, 2, 3, 4, 5, 7, 8}
        assert cached[7].label_name == "Nightfall Audio"
        assert [c.artist_id for c in BeatportCatalogRepository(db).credits(7)] == [
            MARA[0]
        ]

    def test_the_scope_is_recorded_as_resolved(self, db, library, world):
        service = make(db, world)
        run = service.run(
            request(service, artists=None, labels=["nightfall audio", "Nobody"])
        )
        params = run.params
        assert params["genre_ids"] == [5, 6]
        assert params["charts_to"] == TODAY.isoformat()
        assert params["releases_from"] == (TODAY - timedelta(days=29)).isoformat()
        assert params["artists"] == {
            "picked": None,
            "count": 3,
            "linked_ids": 0,
            "scope": [
                {"key": "djeff", "name": "DJEFF"},
                {"key": "kiko", "name": "Kiko"},
                {"key": "mara veil", "name": "Mara Veil"},
            ],
        }
        assert params["labels"] == {
            "picked": ["nightfall audio", "Nobody"],
            "count": 1,
            "linked_ids": 0,
            "scope": [{"key": "nightfall audio", "name": "NIGHTFALL-AUDIO"}],
        }
        assert (run.labels_in_scope, run.artists_in_scope) == (1, 3)

    def test_one_activity_event_says_what_it_found(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service))
        [event] = events(db)
        assert event["type"] == EVENT_DISCOVERY_RAN
        assert event["summary"] == "Dig found 7 tracks from 3 charts and 2 releases"
        assert event["detail"]["run_id"] == run.id
        assert event["detail"]["outcome"] == "succeeded"

    def test_progress_reports_each_stage(self, db, library, world):
        service = make(db, world)
        seen: List[Tuple[str, int, int]] = []
        service.run(request(service), on_progress=lambda *p: seen.append(p))
        assert seen == [
            (STAGE_CHARTS, 0, 2),
            (STAGE_CHARTS, 1, 2),
            (STAGE_CHARTS, 2, 2),
            (STAGE_LABELS, 0, 2),
            (STAGE_LABELS, 1, 2),
            (STAGE_LABELS, 2, 2),
            (STAGE_RELEASES, 0, 1),
            (STAGE_RELEASES, 1, 1),
        ]

    def test_the_job_id_is_kept(self, db, library, world):
        service = make(db, world)
        assert service.run(request(service), job_id="job-7").job_id == "job-7"

    def test_a_chart_in_two_chosen_genres_is_read_once(self, db, library, world):
        service = make(db, world)
        service.run(request(service))
        assert world.paths("catalog/charts/2/tracks") == ["catalog/charts/2/tracks"]

    def test_nothing_in_the_library_finds_nothing_and_asks_nothing(self, db, world):
        service = make(db, world)
        run = service.run(request(service))
        assert (run.outcome, run.tracks_found, world.requests) == (RUN_SUCCEEDED, 0, [])


#: What inCrate's ``run_discovery`` found in :func:`standard_world`, in its
#: order, and how many requests it made — measured against it while both
#: existed (DISCOVER-05), before it retired in DISCOVER-12.
INCRATE_FOUND = [1, 2, 3, 4, 5, 7, 8]
INCRATE_REQUESTS = 19


class TestWhatParityWithInCrateEstablished:
    """The tracks inCrate found, in its order, plus the second reasons it
    dropped — and fewer requests. The parity test ran both side by side; with
    inCrate gone, its answer is held here so the port cannot drift."""

    def run(self, db, world):
        clock = Clock(NOW)
        service = make(db, world, clock=clock)
        return service.run(
            service.request(
                genre_ids=[5, 6],
                charts_from=TODAY - timedelta(days=30),
                charts_to=TODAY,
                new_releases_days=30,
            )
        )

    def test_the_same_tracks_in_the_same_order(self, db, library, world):
        run = self.run(db, world)
        assert found(db, run.id) == INCRATE_FOUND
        # Tracks 2 and 3 each have the second reason inCrate kept no room for.
        assert (
            len(DiscoveryRepository(db).run_sources(run.id)) == len(INCRATE_FOUND) + 2
        )

    def test_and_with_fewer_requests(self, db, library, world):
        self.run(db, world)
        assert len(world.requests) < INCRATE_REQUESTS


# ------------------------------------------------------------------- labels


class TestLabels:
    def test_a_second_run_makes_no_label_searches(self, db, library, world):
        service = make(db, world)
        service.run(request(service))
        first = searches(world)
        assert first > 0
        world.requests.clear()
        run = service.run(request(service))
        assert searches(world) == 0
        assert run.labels_resolved == 1
        assert found(db, run.id) == [1, 2, 3, 4, 5, 7, 8]

    def test_not_found_is_trusted_for_its_age_then_asked_again(
        self, db, library, world
    ):
        clock = Clock()
        service = make(db, world, clock=clock)
        service.run(request(service))
        clock.now = NOW + NOT_FOUND_LOOKUP_MAX_AGE - timedelta(minutes=1)
        world.requests.clear()
        service.run(request(service))
        assert searches(world) == 0
        clock.now = NOW + NOT_FOUND_LOOKUP_MAX_AGE + timedelta(minutes=1)
        world.requests.clear()
        service.run(request(service))
        # "Cold Room" is asked again; "Nightfall Audio", found, is not.
        asked = [params.get("q") for _, params in world.requests]
        assert "Cold Room" in asked
        assert "Nightfall Audio" not in asked

    def test_a_label_resolution_linked_is_used_without_a_search(self, db, world):
        """A library label spelled unlike Beatport's, linked by a resolved track."""
        ids = add_library(db, [("One", "Somebody", "Nightfall")])
        with db.transaction() as conn:
            accept(conn, ids[0], "8")
        BeatportCatalogRepository(db).upsert_tracks(
            [BeatportApi(world).get_track(8)], NOW.isoformat()
        )
        world.requests.clear()
        service = make(db, world)
        run = service.run(request(service, genre_ids=[]))
        assert searches(world) == 0
        assert (run.labels_resolved, found(db, run.id)) == (1, [7, 8, 2])
        assert run.params["labels"]["linked_ids"] == 1

    def test_a_failed_search_is_not_remembered(self, db, library, world):
        world.failures.append(
            lambda path, params, n: 503 if params.get("q") == "Cold Room" else None
        )
        service = make(db, world)
        run = service.run(request(service))
        assert run.outcome == RUN_SUCCEEDED
        assert DiscoveryRepository(db).lookups("label", ["cold room"]) == {}
        world.failures.clear()
        world.requests.clear()
        service.run(request(service))
        assert "Cold Room" in [p.get("q") for _, p in world.requests]

    def test_an_override_is_the_label_read(self, db, library, world):
        TrackMetadataRepository(db).set_override(library[1], "label", "Nightfall Audio")
        service = make(db, world)
        run = service.run(request(service))
        assert [e["key"] for e in run.params["labels"]["scope"]] == ["nightfall audio"]
        assert world.paths("catalog/search") and "Cold Room" not in [
            p.get("q") for _, p in world.requests
        ]


# ----------------------------------------------------------------- identity


class TestIdentity:
    """DEC-095: a Beatport id is the identity where resolution has one."""

    @pytest.fixture
    def linked(self, db, world):
        """Kiko resolved to Beatport artist 55 through an accepted match."""
        ids = add_library(db, [("One", "Kiko", None), ("Two", "Mara Veil", None)])
        world.add_track(
            20,
            TODAY - timedelta(days=100),
            (1, "Elsewhere"),
            (620, "R"),
            [(55, "Kiko")],
        )
        with db.transaction() as conn:
            accept(conn, ids[0], "20")
        BeatportCatalogRepository(db).upsert_tracks(
            [BeatportApi(world).get_track(20)], NOW.isoformat()
        )
        world.charts.clear()
        day = TODAY - timedelta(days=2)
        world.add_chart(Chart(11, "Renamed", (5,), day, (1,), (55, "KIKO (FR)"), "k"))
        world.add_chart(Chart(12, "Homonym", (5,), day, (2,), (56, "Kiko"), "k2"))
        world.add_chart(Chart(13, "Unlinked", (5,), day, (3,), MARA, "m"))
        world.add_chart(Chart(14, "Account", (5,), day, (4,), None, "Kiko"))
        return ids

    def test_by_id_by_name_and_by_account(self, db, world, linked):
        service = make(db, world)
        run = service.run(request(service, genre_ids=[5]))
        why = reasons(db, run.id)
        assert why[1] == [("chart", 11, "Kiko")]  # by id, whatever it is called
        assert 2 not in why  # another artist called Kiko
        assert why[3] == [("chart", 13, "Mara Veil")]  # by name: no id known
        # An account named like an artist known by id is not matched by name (Z3).
        assert 4 not in why
        assert run.params["artists"]["linked_ids"] == 1


# -------------------------------------------------------------------- scope


class TestScope:
    def test_picked_artists_narrow_the_charts_by_any_spelling(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service, artists=["MARA VEIL"], labels=[]))
        # Her charts' tracks, then her own new release (track 7, on Nightfall).
        assert found(db, run.id) == [1, 2, 3, 7]
        assert (run.artists_in_scope, run.labels_in_scope) == (1, 0)

    def test_an_empty_selection_is_none_not_all(self, db, library, world):
        """No artists chosen reads the genres' artist charts and no library artist's."""
        service = make(db, world)
        run = service.run(request(service, artists=[], labels=[]))
        assert (run.artists_in_scope, run.labels_in_scope) == (0, 0)
        # Every chart with an artist in the two genres: C1, C2, C4, never the old C5,
        # the other genre's C6 or Kiko's account C3; and no label or artist search.
        assert found(db, run.id) == [1, 2, 3, 4, 6]  # C3's track 5 is not read
        assert searches(world) == 0

    def test_no_genres_reads_no_charts(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service, genre_ids=[]))
        assert world.paths("catalog/charts") == []
        assert found(db, run.id) == [7, 8, 2]

    def test_a_picked_name_not_in_the_library_is_not_searched(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service, artists=[], labels=["Anjunabeats"]))
        assert (run.labels_in_scope, searches(world)) == (0, 0)


# ------------------------------------------------------------ cancel, fail


class TestCancel:
    def test_a_cancel_mid_releases_keeps_the_charts_tracks(self, db, library, world):
        service = make(db, world)
        run = service.run(
            request(service),
            should_cancel=lambda: bool(world.paths("catalog/search")),
        )
        assert run.outcome == RUN_CANCELLED
        assert found(db, run.id) == [1, 2, 3, 4, 5]
        assert (run.charts_read, run.tracks_found, run.error) == (3, 5, None)
        assert events(db)[0]["summary"] == (
            "Dig cancelled; found 5 tracks from 3 charts"
        )

    def test_a_cancel_mid_releases_keeps_what_the_labels_before_it_gave(
        self, db, library, world
    ):
        """Cold Room is on Beatport here too, and is read first (by key)."""
        world.add_track(
            30, TODAY - timedelta(days=1), (40300, "Cold Room"), (730, "Cold EP")
        )
        service = make(db, world)
        run = service.run(
            request(service),
            should_cancel=lambda: len(world.paths("catalog/tracks")) >= 1,
        )
        assert run.outcome == RUN_CANCELLED
        assert found(db, run.id) == [1, 2, 3, 4, 5, 30]
        assert (run.labels_resolved, run.releases_read, run.charts_read) == (2, 1, 3)
        assert world.paths("catalog/tracks") == ["catalog/tracks"]

    def test_a_cancel_before_anything_asks_nothing(self, db, library, world):
        service = make(db, world)
        run = service.run(request(service), should_cancel=lambda: True)
        assert (run.outcome, world.requests) == (RUN_CANCELLED, [])


class TestFailures:
    def test_a_rejected_token_mid_run_fails_it_and_keeps_the_rows(
        self, db, library, world
    ):
        world.failures.append(
            lambda path, params, n: 401 if "label_id" in params else None
        )
        service = make(db, world)
        run = service.run(request(service))
        assert (run.outcome, run.error_class) == (RUN_FAILED, "rejected")
        assert found(db, run.id) == [1, 2, 3, 4, 5]
        assert run.labels_resolved == 1
        assert events(db)[0]["summary"] == (
            "Dig stopped because Beatport refused the sign-in;"
            " found 5 tracks from 3 charts"
        )
        assert events(db)[0]["detail"]["error_class"] == "rejected"

    @pytest.mark.parametrize(
        "status, kind", [(403, "forbidden"), (429, "rate_limited")]
    )
    def test_a_refusal_every_request_would_repeat_stops_at_once(
        self, db, library, world, status, kind
    ):
        world.failures.append(lambda path, params, n: status)
        service = make(db, world)
        run = service.run(request(service))
        assert (run.outcome, run.error_class, len(world.requests)) == (
            RUN_FAILED,
            kind,
            1,
        )

    def test_three_failures_in_a_row_fail_it_as_unavailable(self, db, library, world):
        world.failures.append(lambda path, params, n: 503)
        service = make(db, world)
        run = service.run(request(service))
        assert (run.outcome, run.error_class, len(world.requests)) == (
            RUN_FAILED,
            "unavailable",
            3,
        )

    def test_one_failure_skips_what_failed_and_carries_on(self, db, library, world):
        world.failures.append(
            lambda path, params, n: 503 if path == "catalog/charts/2/tracks" else None
        )
        service = make(db, world)
        run = service.run(request(service))
        assert run.outcome == RUN_SUCCEEDED
        assert found(db, run.id) == [1, 2, 3, 5, 7, 8]
        assert run.charts_read == 2

    def test_a_run_with_no_token_fails_as_no_token(self, db, library, world):
        world.access_token = ""
        from cuepoint.services.beatport_api_client import BeatportApiClient

        service = DiscoveryService(
            DiscoveryRepository(db),
            TrackCreditRepository(db),
            BeatportApi(BeatportApiClient("https://api.beatport.com/v4", "")),
            clock=Clock(),
            catalog=BeatportCatalogRepository(db),
        )
        with pytest.raises(Exception):
            service.require_token()
        run = service.run(request(service))
        assert (run.outcome, run.error_class) == (RUN_FAILED, "no_token")

    def test_an_error_that_is_not_beatports_still_ends_the_run(
        self, db, library, world, monkeypatch
    ):
        from cuepoint.services import discovery_service

        def broken(*args, **kwargs):
            raise KeyError("a bug")

        monkeypatch.setattr(discovery_service, "chart_curator", broken)
        service = make(db, world)
        run = service.run(request(service))
        assert (run.outcome, run.error_class, run.error) == (
            RUN_FAILED,
            None,
            "'a bug'",
        )
        assert not DiscoveryRepository(db).get_run(run.id).is_running
        assert events(db)[0]["summary"].startswith("Dig stopped because of an error")


# ---------------------------------------------------------------- ownership


class TestOwnership:
    def test_owned_tracks_are_hidden_and_counted(self, db, library, world):
        with db.transaction() as conn:
            accept(conn, library[0], "3")
        service = make(db, world)
        run = service.run(request(service))
        page = service.run_tracks(run.id)
        assert [r.track.beatport_track_id for r in page.rows] == [1, 2, 4, 5, 7, 8]
        assert (page.total, page.tracks, page.owned, page.hidden) == (6, 7, 1, 1)
        only = service.run_tracks(run.id, owned=OWNED_ONLY)
        assert [(r.track.beatport_track_id, r.owned) for r in only.rows] == [(3, True)]
        assert only.hidden == 0

    def test_a_track_accepted_after_the_run_reads_as_owned_when_reopened(
        self, db, library, world
    ):
        service = make(db, world)
        run = service.run(request(service))
        assert service.run_tracks(run.id).owned == 0
        with db.transaction() as conn:
            accept(conn, library[2], "7", decided_by="user")
        page = service.run_tracks(run.id)
        assert (page.owned, page.hidden) == (1, 1)
        assert 7 not in [r.track.beatport_track_id for r in page.rows]


# ------------------------------------------------------------------ reading


class TestReadingRuns:
    @pytest.fixture
    def ran(self, db, library, world) -> Tuple[DiscoveryService, DiscoveryRun]:
        service = make(db, world)
        return service, service.run(request(service))

    def test_a_window_carries_its_artists_and_reasons(self, ran):
        service, run = ran
        [row] = service.run_tracks(run.id, owned=OWNED_ALL, offset=5, limit=1).rows
        assert (row.position, row.track.beatport_track_id, row.artists) == (
            5,
            7,
            ("Mara Veil",),
        )
        assert [(s.source_type, s.source_id) for s in row.sources] == [
            ("label_release", 700)
        ]

    @pytest.mark.parametrize(
        "sort, descending, expected",
        [
            (SORT_RELEASE_DATE, True, [7, 8, 2, 1, 3, 4, 5]),
            (SORT_TITLE, False, [1, 2, 3, 4, 5, 7, 8]),
            (SORT_ARTIST, False, [7, 1, 2, 3, 4, 5, 8]),
        ],
    )
    def test_its_sorts(self, ran, sort, descending, expected):
        service, run = ran
        page = service.run_tracks(
            run.id, owned=OWNED_ALL, sort=sort, descending=descending
        )
        assert [r.track.beatport_track_id for r in page.rows] == expected

    def test_a_missing_run(self, ran):
        service, _ = ran
        with pytest.raises(LookupError):
            service.run_tracks(999)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"owned": "some"},
            {"sort": "bpm"},
            {"limit": 0},
            {"limit": 501},
            {"offset": -1},
        ],
    )
    def test_a_window_it_does_not_answer(self, ran, kwargs):
        service, run = ran
        with pytest.raises(ValueError):
            service.run_tracks(run.id, **kwargs)

    def test_runs_newest_first_and_deleted(self, db, ran, world):
        service, first = ran
        second = service.run(request(service))
        assert [r.id for r in service.list_runs()] == [second.id, first.id]
        assert service.get_run(first.id) == first
        assert service.delete_run(first.id) is True
        assert service.delete_run(first.id) is False
        assert [r.id for r in service.list_runs()] == [second.id]
        # The catalog rows stay: the other run holds them, and the cache is shared.
        assert len(BeatportCatalogRepository(db).get_tracks(range(1, 11))) == 7

    def test_the_runs_are_counted_running_ones_included(self, db, ran):
        service, _ = ran
        assert service.count_runs() == 1
        DiscoveryRepository(db).start_run(
            DiscoveryRun(started_at=NOW.isoformat(), params_json="{}")
        )
        assert service.count_runs() == 2
        assert len(service.list_runs()) == 2


class TestAVisibleList:
    """A run's visible tracks, as a push asks for them (DISCOVER-09): every
    track the run's table shows under a filter and an order, however many."""

    @pytest.fixture
    def ran(self, db, library, world) -> Tuple[DiscoveryService, DiscoveryRun]:
        service = make(db, world)
        return service, service.run(request(service))

    def table(self, service, run_id, **kwargs) -> List[int]:
        page = service.run_tracks(run_id, limit=500, **kwargs)
        return [row.track.beatport_track_id for row in page.rows]

    @pytest.mark.parametrize(
        "kwargs",
        [
            {},
            {"owned": OWNED_ALL},
            {"owned": OWNED_ONLY},
            {"sort": SORT_TITLE, "descending": True},
            {"sort": SORT_RELEASE_DATE},
            {"sort": SORT_ARTIST, "owned": OWNED_ALL},
        ],
    )
    def test_it_is_what_the_table_shows(self, db, ran, library, kwargs):
        service, run = ran
        with db.transaction() as conn:
            accept(conn, library[0], "3")
        assert service.visible_track_ids(run.id, **kwargs) == self.table(
            service, run.id, **kwargs
        )

    def test_owned_hidden_by_default(self, db, ran, library):
        service, run = ran
        with db.transaction() as conn:
            accept(conn, library[0], "3")
        assert service.visible_track_ids(run.id) == [1, 2, 4, 5, 7, 8]

    def test_more_than_one_window(self, db):
        runs = DiscoveryRepository(db)
        run = runs.start_run(DiscoveryRun(started_at=NOW.isoformat(), params_json="{}"))
        count = 2 * 500 + 203
        runs.record_found(
            run.id,
            [catalog_track(n) for n in range(10_001, 10_001 + count)],
            [],
            NOW.isoformat(),
            {},
        )
        service = make(db, BeatportWorld())
        ids = service.visible_track_ids(run.id)
        assert ids == list(range(10_001, 10_001 + count))
        backwards = service.visible_track_ids(run.id, sort=SORT_TITLE, descending=True)
        assert len(backwards) == count and len(set(backwards)) == count
        assert backwards == [
            r.track.beatport_track_id
            for offset in (0, 500, 1000)
            for r in service.run_tracks(
                run.id, sort=SORT_TITLE, descending=True, offset=offset, limit=500
            ).rows
        ]

    def test_an_empty_list(self, db, ran):
        service, run = ran
        assert service.visible_track_ids(run.id, owned=OWNED_ONLY) == []

    def test_a_missing_run_and_a_filter_it_does_not_answer(self, ran):
        service, run = ran
        with pytest.raises(LookupError):
            service.visible_track_ids(999)
        with pytest.raises(ValueError):
            service.visible_track_ids(run.id, owned="some")
        with pytest.raises(ValueError):
            service.visible_track_ids(run.id, sort="bpm")


class TestInterruptedRuns:
    def test_a_run_a_crash_left_open_is_closed_as_failed_keeping_its_tracks(self, db):
        runs = DiscoveryRepository(db)
        run = runs.start_run(DiscoveryRun(started_at=NOW.isoformat(), params_json="{}"))
        from tests.fixtures.beatport_library import catalog_track

        runs.record_found(run.id, [catalog_track(5)], [], NOW.isoformat(), {})
        service = make(db, BeatportWorld())
        assert service.close_interrupted() == [run.id]
        closed = runs.get_run(run.id)
        assert (closed.outcome, closed.error, closed.tracks_found) == (
            RUN_FAILED,
            INTERRUPTED_ERROR,
            1,
        )
        assert closed.finished_at == NOW.isoformat()
        assert service.close_interrupted() == []


# ------------------------------------------------------------------ commits


class Ticker:
    """A monotonic clock that moves on by ``step`` seconds each time it is read."""

    def __init__(self, step: float) -> None:
        self.step = step
        self.now = 0.0

    def __call__(self) -> float:
        self.now += self.step
        return self.now


class TestCommits:
    """A run commits what it finds at most once a second, and always before it
    ends, so a cancel or failure keeps everything and a crash loses at most a
    second's findings."""

    def spy(self, service, monkeypatch) -> List[int]:
        commits: List[int] = []
        real = service._runs.record_found

        def counting(run_id, tracks, sources, fetched_at, counts, *more):
            commits.append(len(tracks))
            return real(run_id, tracks, sources, fetched_at, counts, *more)

        monkeypatch.setattr(service._runs, "record_found", counting)
        return commits

    def test_within_a_second_everything_is_one_commit(
        self, db, library, world, monkeypatch
    ):
        service = make(db, world, monotonic=Ticker(0.0))
        commits = self.spy(service, monkeypatch)
        run = service.run(request(service))
        assert commits == [9]  # 5 chart reads' tracks and 3 release tracks, 1 repeated
        assert run.tracks_found == 7

    def test_once_a_second_has_passed_each_find_is_committed(
        self, db, library, world, monkeypatch
    ):
        service = make(db, world, monotonic=Ticker(2.0))
        commits = self.spy(service, monkeypatch)
        service.run(request(service))
        assert commits == [3, 2, 1, 3]  # C1, C2, C3, then Nightfall's releases

    def test_a_run_holding_many_tracks_commits_them(
        self, db, library, world, monkeypatch
    ):
        from cuepoint.services import discovery_service

        monkeypatch.setattr(discovery_service, "FLUSH_TRACKS", 3)
        service = make(db, world, monotonic=Ticker(0.0))
        commits = self.spy(service, monkeypatch)
        service.run(request(service))
        assert commits == [3, 3, 3]

    def test_a_cancel_commits_what_it_holds_first(
        self, db, library, world, monkeypatch
    ):
        service = make(db, world, monotonic=Ticker(0.0))
        commits = self.spy(service, monkeypatch)
        run = service.run(
            request(service), should_cancel=lambda: bool(world.paths("catalog/search"))
        )
        assert (commits, run.tracks_found) == ([6], 5)

    def test_a_failure_commits_what_it_holds_first(
        self, db, library, world, monkeypatch
    ):
        world.failures.append(
            lambda path, params, n: 401 if "label_id" in params else None
        )
        service = make(db, world, monotonic=Ticker(0.0))
        commits = self.spy(service, monkeypatch)
        run = service.run(request(service))
        assert (commits, run.tracks_found, run.outcome) == ([6], 5, RUN_FAILED)


# ----------------------------------------------------------------- continue


def label_401(world: BeatportWorld) -> Any:
    """Make every label read be refused, as a sign-in Beatport took back."""
    rule = lambda path, params, n: 401 if "label_id" in params else None  # noqa: E731
    world.failures.append(rule)
    return rule


def requested(world: BeatportWorld, prefix: str) -> List[str]:
    return world.paths(prefix)


class TestContinue:
    def test_progress_is_recorded_as_the_run_goes(self, db, library, world):
        label_401(world)
        service = make(db, world)
        run = service.run(request(service))
        progress = run.params["progress"]
        assert progress["genres"] == [5, 6]
        assert sorted(progress["charts"]) == [1, 2, 3]
        assert progress["labels"] == []

    def test_a_stopped_run_continues_in_the_same_run(self, db, library, world):
        rule = label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        assert (stopped.outcome, stopped.error_class) == (RUN_FAILED, "rejected")
        world.failures.remove(rule)
        world.requests.clear()
        ended = service.continue_run(stopped.id)
        assert ended.id == stopped.id
        assert ended.started_at == stopped.started_at
        assert ended.outcome == RUN_SUCCEEDED
        assert (ended.error, ended.error_class) == (None, None)
        assert found(db, ended.id) == [1, 2, 3, 4, 5, 7, 8]
        assert (ended.charts_read, ended.releases_read) == (3, 2)
        assert ended.labels_resolved == 1
        assert len(service.list_runs()) == 1

    def test_what_was_read_is_not_read_again(self, db, library, world):
        rule = label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        world.failures.remove(rule)
        world.requests.clear()
        service.continue_run(stopped.id)
        assert requested(world, "catalog/charts") == []

    def test_a_label_already_read_is_not_read_again(self, db, library, world):
        world.add_track(
            30, TODAY - timedelta(days=1), (40300, "Cold Room"), (730, "Cold EP")
        )
        service = make(db, world)
        stopped = service.run(
            request(service),
            should_cancel=lambda: len(world.paths("catalog/tracks")) >= 1,
        )
        assert stopped.outcome == RUN_CANCELLED
        assert stopped.params["progress"]["labels"] == ["cold room"]
        world.requests.clear()
        ended = service.continue_run(stopped.id)
        assert ended.outcome == RUN_SUCCEEDED
        assert len(world.paths("catalog/tracks")) == 1
        assert found(db, ended.id) == [1, 2, 3, 4, 5, 30, 7, 8]
        assert ended.labels_resolved == 2

    def test_it_ends_with_the_normal_outcomes_again(self, db, library, world):
        label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        again = service.continue_run(stopped.id)
        assert (again.id, again.outcome, again.error_class) == (
            stopped.id,
            RUN_FAILED,
            "rejected",
        )
        assert again.params["continued"] == 1
        cancelled = service.continue_run(again.id, should_cancel=lambda: True)
        assert cancelled.outcome == RUN_CANCELLED
        assert cancelled.params["continued"] == 2

    def test_a_run_of_the_longest_window_can_be_continued(self, db, library, world):
        """366 days is 366 calendar days, a window a continue accepts (Z4)."""
        rule = label_401(world)
        service = make(db, world)
        stopped = service.run(request(service, new_releases_days=MAX_WINDOW_DAYS))
        assert stopped.outcome == RUN_FAILED
        world.failures.remove(rule)
        ended = service.continue_run(stopped.id)
        assert ended.outcome == RUN_SUCCEEDED

    def test_the_run_reads_as_running_while_it_continues(self, db, library, world):
        label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        seen: List[Optional[str]] = []

        def peek(stage: str, done: int, total: int) -> None:
            run = service.get_run(stopped.id)
            seen.append(run.outcome)
            assert run.finished_at is None and run.error is None

        service.continue_run(stopped.id, on_progress=peek)
        assert seen and set(seen) == {None}

    def test_nothing_is_found_twice(self, db, library, world):
        """An old run has no progress: it re-reads, but adds only what is missing."""
        rule = label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        before = reasons(db, stopped.id)
        params = stopped.params
        params.pop("progress")
        db.connect().execute(
            "UPDATE discovery_runs SET params_json = ? WHERE id = ?",
            (json.dumps(params), stopped.id),
        )
        db.connect().commit()
        world.failures.remove(rule)
        ended = service.continue_run(stopped.id)
        assert found(db, ended.id) == [1, 2, 3, 4, 5, 7, 8]
        after = reasons(db, ended.id)
        for track_id, kept in before.items():
            assert all(reason in after[track_id] for reason in kept)
        assert ended.tracks_found == 7
        assert ended.charts_read == 3
        assert (ended.releases_read, ended.labels_resolved) == (2, 1)
        rows = [
            (s.beatport_track_id, s.source_type, s.source_id, s.group_key)
            for s in DiscoveryRepository(db).run_sources(ended.id)
        ]
        assert len(rows) == len(set(rows))

    def test_picked_artists_continue_with_their_releases_only(self, db, library, world):
        rule = lambda path, params, n: 401 if "artist_id" in params else None  # noqa: E731
        world.failures.append(rule)
        service = make(db, world)
        ask = request(service, artists=["Mara Veil"], labels=[])
        stopped = service.run(ask)
        assert (stopped.outcome, stopped.error_class) == (RUN_FAILED, "rejected")
        assert found(db, stopped.id) == [1, 2, 3]
        assert stopped.params["progress"]["artists"] == []
        world.failures.remove(rule)
        world.requests.clear()
        ended = service.continue_run(stopped.id)
        assert found(db, ended.id) == [1, 2, 3, 7]
        assert requested(world, "catalog/charts") == []
        assert len(requested(world, "catalog/tracks")) == 1
        assert ended.params["progress"]["artists"] == ["mara veil"]
        assert ended.charts_read == 1

    def test_a_run_that_is_running_succeeded_or_unknown_is_refused(
        self, db, library, world
    ):
        service = make(db, world)
        done = service.run(request(service))
        assert done.outcome == RUN_SUCCEEDED
        with pytest.raises(ValueError, match="finished"):
            service.continue_run(done.id)
        with pytest.raises(LookupError):
            service.continue_run(9999)
        running = DiscoveryRepository(db).start_run(
            DiscoveryRun(started_at=NOW.isoformat(), params_json="{}")
        )
        with pytest.raises(ValueError, match="running"):
            service.continue_run(running.id)

    def test_a_run_a_restart_interrupted_continues_like_any_stopped_run(
        self, db, library, world
    ):
        rule = label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        world.failures.remove(rule)
        db.connect().execute(
            "UPDATE discovery_runs SET outcome = NULL, finished_at = NULL,"
            " error = NULL, error_class = NULL WHERE id = ?",
            (stopped.id,),
        )
        db.connect().commit()
        assert service.close_interrupted() == [stopped.id]
        closed = service.get_run(stopped.id)
        assert (closed.error, closed.error_class) == (INTERRUPTED_ERROR, None)
        ended = service.continue_run(stopped.id)
        assert (ended.id, ended.outcome) == (stopped.id, RUN_SUCCEEDED)
        assert found(db, ended.id) == [1, 2, 3, 4, 5, 7, 8]

    def test_a_read_that_fails_before_it_starts_leaves_the_run_stopped(
        self, db, library, world, monkeypatch
    ):
        rule = label_401(world)
        service = make(db, world)
        stopped = service.run(request(service))
        world.failures.remove(rule)

        def broken(self, run_id):
            raise RuntimeError("locked")

        monkeypatch.setattr(DiscoveryRepository, "run_groups", broken)
        with pytest.raises(RuntimeError):
            service.continue_run(stopped.id)
        again = service.get_run(stopped.id)
        assert (again.outcome, again.finished_at) == (RUN_FAILED, stopped.finished_at)


class TestTheSummarySentence:
    """M398, M422: a "dig", "from" what it read, and no part that is nothing."""

    @staticmethod
    def run_with(**fields):
        from cuepoint.services.discovery_service import summary_line

        base = dict(
            id=1,
            outcome=RUN_SUCCEEDED,
            tracks_found=3643,
            charts_read=290,
            releases_read=0,
            error_class=None,
        )
        base.update(fields)
        return summary_line(SimpleNamespace(**base))

    def test_says_dig_and_drops_a_part_that_is_nothing(self):
        assert self.run_with() == "Dig found 3,643 tracks from 290 charts"

    def test_names_both_parts_when_both_were_read(self):
        assert (
            self.run_with(tracks_found=1, charts_read=1, releases_read=2)
            == "Dig found 1 track from 1 chart and 2 releases"
        )

    def test_names_only_releases_when_no_chart_was_read(self):
        assert (
            self.run_with(charts_read=0, releases_read=1)
            == "Dig found 3,643 tracks from 1 release"
        )

    def test_says_only_what_it_found_when_it_read_nothing(self):
        assert (
            self.run_with(tracks_found=0, charts_read=0, releases_read=0)
            == "Dig found 0 tracks"
        )

    def test_keeps_the_words_for_a_cancel(self):
        assert (
            self.run_with(outcome=RUN_CANCELLED)
            == "Dig cancelled; found 3,643 tracks from 290 charts"
        )


# ---------------------------------------------------------------- J1 busy library


def test_locked_writes_still_close_the_run(db, library, world, monkeypatch):
    """Rows and progress both refused: the run is still closed (J1)."""
    import sqlite3

    service = make(db, world, busy_patience_seconds=0.05)
    real_save = service._runs.save_progress
    calls = {"n": 0}

    def locked(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    def locked_twice(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise sqlite3.OperationalError("database is locked")
        return real_save(*args, **kwargs)

    monkeypatch.setattr(service._runs, "record_found", locked)
    monkeypatch.setattr(service._runs, "save_progress", locked_twice)
    try:
        service.run(request(service))
    except sqlite3.OperationalError:
        pass
    runs = DiscoveryRepository(db).list_runs()
    assert len(runs) == 1
    assert not runs[0].is_running


def test_a_briefly_locked_flush_loses_no_tracks(db, library, world, monkeypatch):
    """A lock that clears is waited out; the held tracks are written (J1)."""
    import sqlite3

    service = make(db, world, busy_patience_seconds=5)
    real = service._runs.record_found
    calls = {"n": 0}

    def locked_once(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(*args, **kwargs)

    monkeypatch.setattr(service._runs, "record_found", locked_once)
    run = service.run(request(service))
    assert calls["n"] >= 2
    assert not run.is_running
    assert found(db, run.id)


# ----------------------------------------------------------- Z3 chart_curator by account


def _owned_chart(artist, owner):
    from cuepoint.services.beatport_api_models import CatalogChart

    return CatalogChart(
        id=1,
        name="My Faves",
        url="https://www.beatport.com/chart/x/1",
        publish_date="2026-12-10",
        artist=artist,
        owner_name=owner,
        genre_ids=(5,),
        track_count=10,
    )


def test_an_account_with_an_artists_name_does_not_count_for_an_artist_known_by_id():
    from cuepoint.core.entity_names import name_key
    from cuepoint.services.discovery_service import chart_curator

    library = {name_key("Mike"): "Mike"}
    linked = {4242: name_key("Mike")}
    assert chart_curator(_owned_chart(None, "Mike"), library, linked) is None


def test_an_account_with_the_name_of_an_artist_known_by_no_id_still_counts():
    from cuepoint.core.entity_names import name_key
    from cuepoint.services.discovery_service import chart_curator

    library = {name_key("Mike"): "Mike"}
    assert chart_curator(_owned_chart(None, "Mike"), library, {}) == "Mike"
