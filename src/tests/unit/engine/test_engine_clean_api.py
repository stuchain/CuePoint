#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Clean over HTTP (CLEAN-11).

CLEAN-02 through CLEAN-10 have their own tests for what each service does. What
only this layer can get wrong, and so what is tested here, through a running
engine against a temporary database and real audio files:

- **Every route answers**: its happy path, a refusal, and a plausible wrong
  shape — and a refusal arrives as a 400, 404 or 409 in the existing envelope
  with the field named, never a 500.
- **Health cannot disagree with the Library.** Each count equals the total the
  Library's own search returns for the rule set the count carries, over a
  library holding every problem Health counts.
- **A row says what its filter finds.** The match state, dispute, file status
  and artwork on a row are the values the filters of those names select.
- **Tag writes**: a preview answered inline and as a job, a write by preview id
  refused the second time, a restore by job and by track, and a write
  interrupted after its record showing unconfirmed rows in the record and in the
  restore's answer.

Beatport is never reached: a match job's runner is replaced before any route
starts one, and no track here has a Beatport image to fetch.
"""

from __future__ import annotations

import csv
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

from cuepoint.engine import batch_jobs, match_jobs, tag_write_jobs
from cuepoint.engine.jobs import Job, JobState, JobStore
from cuepoint.engine.server import EngineConfig, start_engine_thread
from cuepoint.models.beatport_candidate import BeatportCandidate
from cuepoint.models.file_status import (
    FILE_MISSING,
    FILE_PRESENT,
    FILE_UNREADABLE,
    TrackFileStatus,
)
from cuepoint.models.library_track import LibraryTrack
from cuepoint.models.result import TrackResult
from cuepoint.models.track import Track
from cuepoint.persistence.artwork_repository import EmbeddedRecord
from cuepoint.services import database_service as database_service_module
from cuepoint.services.health_service import HEALTH_RULES
from cuepoint.services.review_export_service import REVIEW_COLUMNS
from cuepoint.utils.di_container import get_container, reset_container
from tests.fixtures.audio_files import audio_copy
from tests.unit.key_support import accept_with_key

TOKEN = "clean-api-token"
NOW = "2026-09-15T12:00:00+00:00"
QUESTION = Track(title="A Title", artist="An Artist")
TERMINAL = (JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED)


# ---------------------------------------------------------------- the engine


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def library_db(tmp_path, monkeypatch):
    """A sandboxed library database with services bootstrapped over it."""
    from cuepoint.services.bootstrap import bootstrap_services

    monkeypatch.setattr(
        database_service_module,
        "default_database_path",
        lambda: tmp_path / "cuepoint.db",
    )
    reset_container()
    bootstrap_services()
    tag_write_jobs.get_preview_store().clear()
    yield
    tag_write_jobs.get_preview_store().clear()
    reset_container()


@pytest.fixture
def store() -> JobStore:
    return JobStore()


@pytest.fixture
def engine(library_db, store):
    """A running engine over its own job store; every job ends before teardown."""
    port = _free_port()
    server, thread = start_engine_thread(
        EngineConfig(host="127.0.0.1", port=port, token=TOKEN), store=store
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        wait_until(
            lambda: all(job.state in TERMINAL for job in store.list_all()),
            "every job to finish",
        )
        server.shutdown()
        thread.join(timeout=2)


@pytest.fixture(autouse=True)
def no_beatport(monkeypatch):
    """A match job that finishes without asking Beatport anything."""

    def finish(job: Job, store: JobStore, prepare: Any) -> None:
        store.finish(job, state=JobState.SUCCEEDED, result={"stubbed": True})

    monkeypatch.setattr(match_jobs, "run_match_job", finish)


# ------------------------------------------------------------------ helpers


def wait_until(predicate, message: str, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {message}")


def call(
    base: str,
    method: str,
    path: str,
    body: Any = None,
    params: Optional[Dict[str, Any]] = None,
    token: Optional[str] = TOKEN,
    raw: Optional[bytes] = None,
) -> Tuple[int, Dict[str, Any]]:
    """Make one request and return ``(status, payload)``, error or not."""
    query = urllib.parse.urlencode(
        {k: v for k, v in (params or {}).items() if v is not None}
    )
    url = f"{base}{path}" + (f"?{query}" if query else "")
    data = (
        raw
        if raw is not None
        else (json.dumps(body).encode("utf-8") if method == "POST" else None)
    )
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def get(base: str, path: str, **params: Any) -> Tuple[int, Dict[str, Any]]:
    return call(base, "GET", path, params=params)


def post(base: str, path: str, body: Any) -> Tuple[int, Dict[str, Any]]:
    return call(base, "POST", path, body)


def ok(result: Tuple[int, Dict[str, Any]], status: int = 200) -> Dict[str, Any]:
    assert result[0] == status, result
    return result[1]


def refused(
    result: Tuple[int, Dict[str, Any]], status: int, code: str, *words: str
) -> Dict[str, Any]:
    assert result[0] == status, result
    error = result[1]["error"]
    assert error["code"] == code, error
    for word in words:
        assert word in error["message"], error
    return error


def resolve(name: str) -> Any:
    from cuepoint.services import interfaces

    return get_container().resolve(getattr(interfaces, name))


def finished(store: JobStore, job_id: str) -> Job:
    wait_until(lambda: store.get(job_id).state in TERMINAL, f"job {job_id}")
    return store.get(job_id)


def hold(store: JobStore, job_type: str) -> threading.Event:
    """A running job of ``job_type`` that ends when the event is set."""
    released = threading.Event()

    def runner(job: Job) -> None:
        released.wait(30)
        store.finish(job, state=JobState.SUCCEEDED)

    store.create_job(job_type=job_type, runner=runner, exclusive=True)
    wait_until(
        lambda: any(
            job.type == job_type and job.state == JobState.RUNNING
            for job in store.list_all()
        ),
        f"a held {job_type} job",
    )
    return released


def add_tracks(*tracks: LibraryTrack) -> List[int]:
    repository = resolve("ITrackRepository")
    repository.add_many(tracks)
    return [
        int(repository.find_by_rekordbox_id(track.rekordbox_track_id).id)
        for track in tracks
    ]


def track(name: str, **fields: Any) -> LibraryTrack:
    values: Dict[str, Any] = {
        "rekordbox_track_id": f"{name}-{uuid.uuid4().hex[:6]}",
        "file_path": f"/music/{name}.mp3",
        "title": name,
        "artist": "An Artist",
    }
    values.update(fields)
    return LibraryTrack(**values)


def candidate(number: int, score: float = 80.0, **fields: Any) -> BeatportCandidate:
    values: Dict[str, Any] = dict(
        url=f"https://www.beatport.com/track/a-title/{number}",
        title="A Title",
        artists="An Artist",
        label=None,
        release_date=None,
        bpm=None,
        key=None,
        genre=None,
        score=score,
        title_sim=90,
        artist_sim=90,
        query_index=1,
        query_text="q",
        candidate_index=1,
        base_score=score,
        bonus_year=0,
        bonus_key=0,
        guard_ok=True,
        reject_reason="",
        elapsed_ms=1,
        is_winner=False,
        release_year=None,
        release_name=None,
    )
    values.update(fields)
    return BeatportCandidate(**values)


def attempt(track_id: int, *candidates: BeatportCandidate, winner: Optional[int] = 0):
    """Store an attempt through the real repository and apply the state rule."""
    best = candidates[winner] if winner is not None else None
    result = TrackResult(
        playlist_index=1,
        title="A Title",
        artist="An Artist",
        matched=best is not None,
        best_match=best,
        candidates=list(candidates),
        match_score=best.score if best is not None else None,
    )
    stored = resolve("IMatchRepository").add_attempt(track_id, "job", result, QUESTION)
    resolve("IMatchStateService").apply_attempt(stored)
    return stored


def candidates_of(attempt_id: int) -> List[Any]:
    return resolve("IMatchRepository").candidates_for(attempt_id)


def record_files(*checks: TrackFileStatus) -> None:
    with resolve("IDatabaseService").transaction():
        resolve("IFileStatusRepository").record(list(checks))


def ids_selection(*track_ids: int) -> Dict[str, Any]:
    return {"track_ids": list(track_ids)}


def browse_total(base: str, rules: Dict[str, Any]) -> int:
    payload = ok(
        get(
            base,
            "/api/v1/library/search",
            mode="browse",
            filters=json.dumps(rules),
            limit=1,
        )
    )
    return int(payload["total"])


def browse_ids(base: str, rules: Optional[Dict[str, Any]] = None) -> List[int]:
    params: Dict[str, Any] = {"mode": "browse", "fields": "id", "limit": 50000}
    if rules is not None:
        params["filters"] = json.dumps(rules)
    return list(ok(get(base, "/api/v1/library/search", **params))["track_ids"])


def rule(field: str, operator: str, value: Any = None) -> Dict[str, Any]:
    clause: Dict[str, Any] = {"field": field, "operator": operator}
    if value is not None:
        clause["value"] = value
    return {"match": "all", "rules": [clause]}


# ---------------------------------------------------------------- the wire


@pytest.mark.unit
class TestTheWire:
    def test_a_read_needs_the_token(self, engine):
        refused(
            call(engine, "GET", "/api/v1/clean/health", token=None),
            401,
            "UNAUTHORIZED",
        )

    def test_a_write_needs_the_token(self, engine):
        refused(
            call(engine, "POST", "/api/v1/clean/decide", {}, token="wrong"),
            401,
            "UNAUTHORIZED",
        )

    def test_a_path_under_clean_that_is_not_a_route(self, engine):
        refused(get(engine, "/api/v1/clean/nothing"), 404, "NOT_FOUND")

    def test_a_body_that_is_not_json(self, engine):
        refused(
            call(engine, "POST", "/api/v1/clean/decide", raw=b"{not json"),
            400,
            "INVALID_REQUEST",
            "Invalid JSON",
        )

    def test_a_body_that_is_not_an_object(self, engine):
        refused(
            post(engine, "/api/v1/clean/files/check", [1, 2]),
            400,
            "INVALID_REQUEST",
            "object",
        )

    def test_a_field_no_route_takes_is_named(self, engine):
        refused(
            post(
                engine,
                "/api/v1/clean/files/check",
                {"selection": {"track_ids": [1]}, "selecton": {}},
            ),
            400,
            "INVALID_REQUEST",
            "selecton",
        )

    def test_the_track_routes_that_existed_still_answer(self, engine):
        [track_id] = add_tracks(track("Existing"))
        assert ok(get(engine, f"/api/v1/library/tracks/{track_id}"))["track"]["id"] == (
            track_id
        )
        assert "changes" in ok(
            get(engine, f"/api/v1/library/tracks/{track_id}/history")
        )


# ----------------------------------------------------------------- matching


@pytest.mark.unit
class TestStartingAMatch:
    def test_a_selection_starts_a_job_with_its_counts(self, engine, store):
        ids = add_tracks(track("One"), track("Two"))

        payload = ok(
            post(engine, "/api/v1/clean/match", {"selection": ids_selection(*ids)}),
            202,
        )

        assert payload["planned"] == 2
        assert payload["selected"] == 2
        assert payload["excluded"] == 0
        assert payload["resumed_from"] is None
        assert payload["job_id"] == payload["id"]
        assert store.get(payload["job_id"]).type == "clean_match"
        assert finished(store, payload["job_id"]).state == JobState.SUCCEEDED

    def test_a_query_selection_is_accepted(self, engine, store):
        add_tracks(track("House one", genre="House"), track("Other", genre="Techno"))
        payload = ok(
            post(
                engine,
                "/api/v1/clean/match",
                {"selection": {"query": {"filters": rule("genre", "is", "House")}}},
            ),
            202,
        )
        assert payload["planned"] == 1
        finished(store, payload["job_id"])

    def test_settled_tracks_are_left_out_unless_rematch(self, engine, store):
        [track_id] = add_tracks(track("Decided"))
        stored = attempt(track_id, candidate(1))
        resolve("IMatchStateService").reject(track_id)
        body = {"selection": ids_selection(track_id)}

        refused(post(engine, "/api/v1/clean/match", body), 400, "INVALID_REQUEST")
        payload = ok(
            post(engine, "/api/v1/clean/match", {**body, "rematch": True}), 202
        )
        assert payload["planned"] == 1
        assert stored.id is not None
        finished(store, payload["job_id"])

    def test_rematch_must_be_a_boolean(self, engine):
        [track_id] = add_tracks(track("Flag"))
        refused(
            post(
                engine,
                "/api/v1/clean/match",
                {"selection": ids_selection(track_id), "rematch": "false"},
            ),
            400,
            "INVALID_REQUEST",
            "rematch",
        )

    def test_a_selection_of_nothing(self, engine):
        refused(
            post(engine, "/api/v1/clean/match", {"selection": {"track_ids": []}}),
            400,
            "INVALID_REQUEST",
        )

    def test_no_selection(self, engine):
        refused(
            post(engine, "/api/v1/clean/match", {}),
            400,
            "INVALID_REQUEST",
            "selection",
        )

    def test_a_second_match_queues_behind_the_running_one(self, engine, store):
        """M510: it is accepted, not refused, and says it waits."""
        [track_id] = add_tracks(track("Busy"))
        released = hold(store, "clean_match")
        try:
            started = ok(
                post(
                    engine,
                    "/api/v1/clean/match",
                    {"selection": ids_selection(track_id)},
                ),
                202,
            )
            assert started["queued"] is True
            assert started["job_id"]
        finally:
            released.set()


@pytest.mark.unit
class TestResumingAMatch:
    def plan(self, ids: List[int], job_id: str = "interrupted") -> str:
        resolve("IMatchJobRepository").create(
            job_id, ids, rematch=False, selected=len(ids), created_at=NOW
        )
        return job_id

    def test_an_interrupted_job_is_listed_and_resumed(self, engine, store):
        ids = add_tracks(track("A"), track("B"), track("C"))
        job_id = self.plan(ids)
        resolve("IMatchJobRepository").mark_done(job_id, 0)

        listed = ok(get(engine, "/api/v1/clean/match/resumable"))
        assert listed["total"] == 1
        assert listed["jobs"][0] == {
            "job_id": job_id,
            "remaining": 2,
            "planned": 3,
            "selected": 3,
            "excluded": 0,
            "rematch": False,
            "created_at": NOW,
            "resumed_from": None,
        }

        payload = ok(
            post(engine, "/api/v1/clean/match/resume", {"job_id": job_id}), 202
        )
        assert payload["resumed_from"] == job_id
        assert payload["planned"] == 2
        finished(store, payload["job_id"])

    def test_an_unknown_job(self, engine):
        refused(
            post(engine, "/api/v1/clean/match/resume", {"job_id": "nope"}),
            404,
            "NOT_FOUND",
            "nope",
        )

    def test_a_job_with_nothing_left(self, engine):
        ids = add_tracks(track("Done"))
        job_id = self.plan(ids, "finished-job")
        resolve("IMatchJobRepository").mark_done(job_id, 0)
        refused(
            post(engine, "/api/v1/clean/match/resume", {"job_id": job_id}),
            400,
            "INVALID_REQUEST",
            "nothing left",
        )

    def test_a_job_id_that_is_not_text(self, engine):
        refused(
            post(engine, "/api/v1/clean/match/resume", {"job_id": 7}),
            400,
            "INVALID_REQUEST",
            "job_id",
        )


@pytest.mark.unit
class TestReadingMatches:
    def test_a_track_never_matched(self, engine):
        [track_id] = add_tracks(track("Never"))
        payload = ok(get(engine, f"/api/v1/library/tracks/{track_id}/matches"))
        assert payload == {
            "track_id": track_id,
            "track": {
                "title": "Never",
                "artist": "An Artist",
                "mix": None,
                "remixer": None,
                "album": None,
                "label": None,
                "genre": None,
                "key": None,
                "bpm": None,
                "year": None,
            },
            "state": {
                "track_id": track_id,
                "state": "not_matched",
                "decided_by": None,
                "attempt_id": None,
                "candidate_id": None,
                "newer_attempt_id": None,
                "disputed": False,
                "decided_at": None,
            },
            "candidate": None,
            "attempts": [],
            "total": 0,
        }

    def test_attempts_newest_first_with_the_state_and_its_candidate(self, engine):
        [track_id] = add_tracks(track("Twice"))
        first = attempt(track_id, candidate(1))
        second = attempt(track_id, candidate(2), candidate(3))

        payload = ok(get(engine, f"/api/v1/library/tracks/{track_id}/matches"))

        assert [row["id"] for row in payload["attempts"]] == [second.id, first.id]
        assert payload["total"] == 2
        assert payload["state"]["state"] == "needs_review"
        assert payload["state"]["attempt_id"] == second.id
        assert payload["candidate"]["id"] == payload["state"]["candidate_id"]
        assert payload["candidate"]["is_winner"] is True
        assert set(payload["attempts"][0]) == {
            "id",
            "track_id",
            "job_id",
            "outcome",
            "score",
            "best_candidate_id",
            "error",
            "input",
            "queries",
            "matcher_version",
            "started_at",
            "finished_at",
        }
        assert payload["attempts"][0]["input"]["title"] == "A Title"

    def test_an_unknown_track(self, engine):
        refused(
            get(engine, "/api/v1/library/tracks/99999/matches"), 404, "TRACK_NOT_FOUND"
        )

    def test_a_track_id_that_is_not_a_number(self, engine):
        refused(
            get(engine, "/api/v1/library/tracks/abc/matches"),
            400,
            "INVALID_REQUEST",
            "track id",
        )

    def test_a_user_decision_a_newer_attempt_disagrees_with_is_disputed(self, engine):
        [track_id] = add_tracks(track("Disputed"))
        first = attempt(track_id, candidate(1))
        resolve("IMatchStateService").accept(track_id, candidates_of(first.id)[0].id)
        newer = attempt(track_id, candidate(2))

        state = ok(get(engine, f"/api/v1/library/tracks/{track_id}/matches"))["state"]

        assert state["disputed"] is True
        assert state["newer_attempt_id"] == newer.id
        assert state["attempt_id"] == first.id
        assert (state["state"], state["decided_by"]) == ("accepted", "user")

    def test_candidates_ranked_rejected_ones_kept(self, engine):
        [track_id] = add_tracks(track("Ranked"))
        stored = attempt(
            track_id,
            candidate(1, score=85),
            candidate(2, score=40, guard_ok=False, reject_reason="artist_guard"),
        )

        payload = ok(get(engine, f"/api/v1/clean/attempts/{stored.id}/candidates"))

        assert payload["attempt_id"] == stored.id
        assert payload["track_id"] == track_id
        assert [row["rank"] for row in payload["candidates"]] == [0, 1]
        rejected = payload["candidates"][1]
        assert rejected["guard_ok"] is False
        assert rejected["reject_reason"] == "artist_guard"
        assert rejected["is_winner"] is False
        assert rejected["beatport_track_id"] == "2"

    def test_an_unknown_attempt(self, engine):
        refused(
            get(engine, "/api/v1/clean/attempts/424242/candidates"),
            404,
            "ATTEMPT_NOT_FOUND",
        )

    def test_an_attempt_id_that_is_not_a_number(self, engine):
        refused(
            get(engine, "/api/v1/clean/attempts/x/candidates"), 400, "INVALID_REQUEST"
        )

    def test_candidates_say_where_they_differ_from_the_track(self, engine):
        # CLEAN-12's comparison. The same key in two notations, a BPM Rekordbox
        # analysed a hair off Beatport's and a genre Beatport qualifies are not
        # differences; the version and the label are.
        [track_id] = add_tracks(
            track(
                "Compared",
                title="A Title (Extended Mix)",
                artist="An Artist & Guest",
                key="8A",
                bpm=127.98,
                genre="Techno",
                label="Label One",
            )
        )
        stored = attempt(
            track_id,
            candidate(
                1,
                title="A Title (Original Mix)",
                artists="Guest, An Artist",
                key="A Minor",
                bpm=128.0,
                genre="Techno (Peak Time / Driving)",
                label="Label Two",
                release_year=2020,
            ),
        )
        expected = {
            "title": False,
            "artists": False,
            "mix": True,
            "remixers": None,
            "label": True,
            "genre": False,
            "key": False,
            "bpm": False,
            "year": None,
        }

        matches = ok(get(engine, f"/api/v1/library/tracks/{track_id}/matches"))
        assert matches["track"]["mix"] == "Extended Mix"
        assert matches["track"]["key"] == "8A"
        assert matches["candidate"]["mix"] == "Original Mix"
        assert matches["candidate"]["differs"] == expected

        listed = ok(get(engine, f"/api/v1/clean/attempts/{stored.id}/candidates"))
        [only] = listed["candidates"]
        assert only["differs"] == expected
        assert only["mix"] == "Original Mix"


# ---------------------------------------------------------------- decisions


@pytest.mark.unit
class TestDecidingOneTrack:
    def test_accepting_a_candidate_that_did_not_win(self, engine):
        [track_id] = add_tracks(track("Second"))
        stored = attempt(track_id, candidate(1), candidate(2))
        runner_up = candidates_of(stored.id)[1]

        payload = ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {
                    "decision": "accept",
                    "track_id": track_id,
                    "candidate_id": runner_up.id,
                },
            )
        )

        assert payload["match"]["state"] == "accepted"
        assert payload["match"]["decided_by"] == "user"
        assert payload["match"]["candidate_id"] == runner_up.id

    def test_reject_then_clear(self, engine):
        [track_id] = add_tracks(track("Back"))
        attempt(track_id, candidate(1))

        rejected = ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "reject", "track_id": track_id},
            )
        )
        assert rejected["match"]["state"] == "rejected"

        cleared = ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "clear", "track_id": track_id},
            )
        )
        assert cleared["match"]["state"] == "needs_review"
        assert cleared["match"]["decided_by"] == "auto"

    def test_clearing_a_track_never_answered_is_not_matched(self, engine):
        [track_id] = add_tracks(track("Unanswered"))
        cleared = ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "clear", "track_id": track_id},
            )
        )
        assert cleared["match"]["state"] == "not_matched"

    @pytest.mark.parametrize(
        "body, word",
        [
            ({"decision": "accept"}, "candidate_id"),
            ({"decision": "reject", "candidate_id": 1}, "names no candidate"),
            ({"decision": "maybe"}, "decision"),
            ({"decision": "accept", "candidate_id": "1"}, "candidate_id"),
            ({"decision": "accept", "candidate_id": True}, "candidate_id"),
        ],
    )
    def test_a_decision_that_cannot_be_honoured(self, engine, body, word):
        [track_id] = add_tracks(track("Refused"))
        attempt(track_id, candidate(1))
        refused(
            post(engine, "/api/v1/clean/decide", {**body, "track_id": track_id}),
            400,
            "INVALID_REQUEST",
            word,
        )

    def test_another_tracks_candidate(self, engine):
        mine, theirs = add_tracks(track("Mine"), track("Theirs"))
        attempt(mine, candidate(1))
        other = attempt(theirs, candidate(2))
        refused(
            post(
                engine,
                "/api/v1/clean/decide",
                {
                    "decision": "accept",
                    "track_id": mine,
                    "candidate_id": candidates_of(other.id)[0].id,
                },
            ),
            400,
            "INVALID_REQUEST",
        )

    def test_an_unknown_track(self, engine):
        refused(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "reject", "track_id": 999999},
            ),
            404,
            "TRACK_NOT_FOUND",
        )

    def test_both_a_track_and_a_selection(self, engine):
        refused(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "reject", "track_id": 1, "selection": {"track_ids": [1]}},
            ),
            400,
            "INVALID_REQUEST",
            "not both",
        )

    def test_neither(self, engine):
        refused(
            post(engine, "/api/v1/clean/decide", {"decision": "reject"}),
            400,
            "INVALID_REQUEST",
            "not both or neither",
        )


@pytest.mark.unit
class TestDecidingASelection:
    def test_accepting_what_each_track_proposes_inline(self, engine):
        ids = add_tracks(track("P1"), track("P2"), track("P3"))
        for number, track_id in enumerate(ids):
            attempt(track_id, candidate(number))

        payload = ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "accept", "selection": ids_selection(*ids)},
            )
        )

        assert payload["applied"]["operation"] == "accept_match"
        assert payload["applied"]["changed"] == 3
        states = ok(get(engine, f"/api/v1/library/tracks/{ids[0]}/matches"))["state"]
        assert (states["state"], states["decided_by"]) == ("accepted", "user")

    def test_above_the_threshold_it_is_a_job(self, engine, store, monkeypatch):
        monkeypatch.setattr(batch_jobs, "BATCH_JOB_THRESHOLD", 1)
        ids = add_tracks(track("J1"), track("J2"))
        for number, track_id in enumerate(ids):
            attempt(track_id, candidate(number))

        payload = ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "reject", "selection": ids_selection(*ids)},
            ),
            202,
        )

        job = finished(store, payload["job_id"])
        assert job.state == JobState.SUCCEEDED
        assert job.result["changed"] == 2

    def test_clearing_a_selection_is_refused_with_the_way_to_do_it(self, engine):
        ids = add_tracks(track("C1"))
        refused(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "clear", "selection": ids_selection(*ids)},
            ),
            400,
            "INVALID_REQUEST",
            "undo",
        )

    def test_a_selection_names_no_candidate(self, engine):
        ids = add_tracks(track("N1"))
        refused(
            post(
                engine,
                "/api/v1/clean/decide",
                {
                    "decision": "accept",
                    "candidate_id": 1,
                    "selection": ids_selection(*ids),
                },
            ),
            400,
            "INVALID_REQUEST",
            "candidate_id",
        )


# ---------------------------------------------------- apply, edits, revert


def accepted_track(name: str) -> int:
    [track_id] = add_tracks(track(name, genre="Deep House", bpm=120.0))
    attempt(
        track_id,
        candidate(
            abs(hash(name)) % 100000,
            score=97,
            genre="Techno",
            key="A min",
            bpm="124",
            label="Drumcode",
        ),
    )
    state = resolve("IMatchRepository").get_match(track_id)
    assert state is not None and state.state == "accepted"
    return track_id


@pytest.mark.unit
class TestApplying:
    def test_one_track_answers_its_row(self, engine):
        track_id = accepted_track("Applied")

        row = ok(
            post(
                engine,
                "/api/v1/clean/apply",
                {"track_id": track_id, "fields": ["genre", "bpm"]},
            )
        )["track"]

        assert row["id"] == track_id
        assert row["genre"] == "Deep House"
        assert row["effective_genre"] == "Techno"
        assert row["effective_bpm"] == 124.0
        assert sorted(row["overridden"]) == ["bpm", "genre"]
        assert row["match_state"] == "accepted"

    def test_a_selection_applies_inline(self, engine):
        ids = [accepted_track("Sel1"), accepted_track("Sel2")]
        payload = ok(
            post(
                engine,
                "/api/v1/clean/apply",
                {"selection": ids_selection(*ids), "fields": ["label"]},
            )
        )
        assert payload["applied"]["operation"] == "apply_match"
        assert payload["applied"]["changed"] == 2

    def test_a_track_nobody_accepted(self, engine):
        [track_id] = add_tracks(track("Undecided"))
        refused(
            post(
                engine,
                "/api/v1/clean/apply",
                {"track_id": track_id, "fields": ["genre"]},
            ),
            400,
            "INVALID_REQUEST",
            "confirmed",
        )

    @pytest.mark.parametrize("fields", [None, [], "genre", [1], ["colour"]])
    def test_fields_that_are_not_fields(self, engine, fields):
        track_id = accepted_track(f"Fields{fields!r}")
        body: Dict[str, Any] = {"track_id": track_id}
        if fields is not None:
            body["fields"] = fields
        refused(post(engine, "/api/v1/clean/apply", body), 400, "INVALID_REQUEST")


@pytest.mark.unit
class TestApplyPreview:
    """The count the apply dialog's button shows; it asks, and writes nothing."""

    def test_a_selection_counts_each_field(self, engine):
        ids = [accepted_track("PreviewOne")]

        payload = ok(
            post(
                engine,
                "/api/v1/clean/apply-preview",
                {"selection": ids_selection(*ids), "fields": ["genre", "bpm", "year"]},
            )
        )

        # Beatport has no year for this candidate, so none would change.
        assert payload == {"tracks": 1, "fields": {"genre": 1, "bpm": 1, "year": 0}}

    def test_a_selection_counts_and_writes_nothing(self, engine):
        ids = [accepted_track("PreviewA"), accepted_track("PreviewB")]
        [undecided] = add_tracks(track("PreviewC"))

        payload = ok(
            post(
                engine,
                "/api/v1/clean/apply-preview",
                {"selection": ids_selection(*ids, undecided), "fields": ["label"]},
            )
        )
        assert payload == {"tracks": 2, "fields": {"label": 2}}

        # Still nothing applied: the same apply afterwards changes both.
        applied = ok(
            post(
                engine,
                "/api/v1/clean/apply",
                {"selection": ids_selection(*ids), "fields": ["label"]},
            )
        )
        assert applied["applied"]["changed"] == 2

    def test_a_value_you_already_have_is_not_counted(self, engine):
        ids = [accepted_track("PreviewD")]
        post(
            engine,
            "/api/v1/clean/apply",
            {"selection": ids_selection(*ids), "fields": ["label"]},
        )
        payload = ok(
            post(
                engine,
                "/api/v1/clean/apply-preview",
                {"selection": ids_selection(*ids), "fields": ["label"]},
            )
        )
        assert payload == {"tracks": 0, "fields": {"label": 0}}

    @pytest.mark.parametrize(
        "body",
        [
            {"fields": ["genre"]},
            {"fields": ["genre"], "track_id": 1},
            {"fields": [], "selection": {"track_ids": [1]}},
            {"fields": ["colour"], "selection": {"track_ids": [1]}},
            {"fields": ["key"], "selection": {"track_ids": [1]}},
            {"fields": ["genre"], "selection": {"track_ids": [1]}, "extra": True},
        ],
    )
    def test_a_request_that_is_not_one(self, engine, body):
        refused(
            post(engine, "/api/v1/clean/apply-preview", body), 400, "INVALID_REQUEST"
        )


@pytest.mark.unit
class TestHandEdits:
    def path(self, track_id: Any) -> str:
        return f"/api/v1/library/tracks/{track_id}/overrides"

    def test_several_fields_at_once(self, engine):
        [track_id] = add_tracks(track("Edited", genre="House", bpm=122.0))

        row = ok(
            post(
                engine,
                self.path(track_id),
                {"bpm": 126, "genre": "Techno", "year": 2020},
            )
        )["track"]

        assert row["effective_bpm"] == 126
        assert row["effective_genre"] == "Techno"
        assert row["effective_year"] == 2020
        assert row["bpm"] == 122.0
        history = ok(get(engine, f"/api/v1/library/tracks/{track_id}/history"))[
            "changes"
        ]
        assert {change["field"] for change in history} == {
            "cuepoint_bpm",
            "cuepoint_genre",
            "cuepoint_year",
        }
        assert {change["source"] for change in history} == {"cuepoint"}

    def test_null_clears_and_the_import_shows_through(self, engine):
        [track_id] = add_tracks(track("Cleared", genre="House"))
        ok(post(engine, self.path(track_id), {"genre": "Techno"}))
        row = ok(post(engine, self.path(track_id), {"genre": None}))["track"]
        assert row["effective_genre"] == "House"
        assert row["overridden"] == []

    def test_a_refused_value_writes_none_of_the_request(self, engine):
        [track_id] = add_tracks(track("Atomic", genre="House"))
        refused(
            post(engine, self.path(track_id), {"genre": "Techno", "bpm": 900}),
            400,
            "INVALID_REQUEST",
            "bpm",
        )
        row = ok(get(engine, f"/api/v1/library/tracks/{track_id}"))["track"]
        assert row["effective_genre"] == "House"
        assert (
            ok(get(engine, f"/api/v1/library/tracks/{track_id}/history"))["changes"]
            == []
        )

    def test_a_field_that_cannot_be_overridden(self, engine):
        [track_id] = add_tracks(track("Colour"))
        refused(
            post(engine, self.path(track_id), {"colour": "red"}),
            400,
            "INVALID_REQUEST",
            "colour",
        )

    def test_nothing_to_set(self, engine):
        [track_id] = add_tracks(track("Empty"))
        refused(post(engine, self.path(track_id), {}), 400, "INVALID_REQUEST")

    def test_an_unknown_track(self, engine):
        refused(post(engine, self.path(99999), {"genre": "x"}), 404, "TRACK_NOT_FOUND")

    def test_a_track_id_that_is_not_a_number(self, engine):
        refused(
            post(engine, self.path("seven"), {"genre": "x"}), 400, "INVALID_REQUEST"
        )


@pytest.mark.unit
class TestReverting:
    def changes(self, base: str, track_id: int) -> List[Dict[str, Any]]:
        return ok(get(base, f"/api/v1/library/tracks/{track_id}/history"))["changes"]

    def test_one_change(self, engine):
        [track_id] = add_tracks(track("Revert", genre="House"))
        ok(
            post(
                engine,
                f"/api/v1/library/tracks/{track_id}/overrides",
                {"genre": "Techno"},
            )
        )
        [change] = self.changes(engine, track_id)

        payload = ok(
            post(engine, "/api/v1/library/revert", {"change_id": change["id"]})
        )

        assert payload["revert"] == {
            "change_id": change["id"],
            "track_id": track_id,
            "field": "cuepoint_genre",
            "previous_value": "Techno",
            "restored_value": None,
            "changed": True,
        }
        row = ok(get(engine, f"/api/v1/library/tracks/{track_id}"))["track"]
        assert row["effective_genre"] == "House"

    def test_a_change_made_stale_by_a_later_one(self, engine):
        [track_id] = add_tracks(track("Stale"))
        path = f"/api/v1/library/tracks/{track_id}/overrides"
        ok(post(engine, path, {"genre": "First"}))
        ok(post(engine, path, {"genre": "Second"}))
        earlier = self.changes(engine, track_id)[-1]

        error = refused(
            post(engine, "/api/v1/library/revert", {"change_id": earlier["id"]}),
            409,
            "REVERT_STALE",
            "Second",
        )
        assert error["change_id"] == earlier["id"]

    def test_an_unknown_change(self, engine):
        refused(
            post(engine, "/api/v1/library/revert", {"change_id": 987654}),
            400,
            "INVALID_REQUEST",
            "987654",
        )

    def test_a_change_id_that_is_not_a_number(self, engine):
        refused(
            post(engine, "/api/v1/library/revert", {"change_id": "1"}),
            400,
            "INVALID_REQUEST",
            "change_id",
        )

    def test_a_batch_inline(self, engine):
        ids = add_tracks(track("R1"), track("R2"))
        applied = ok(
            post(
                engine,
                "/api/v1/library/batch",
                {
                    "selection": ids_selection(*ids),
                    "operation": {"kind": "set_rating", "value": 4},
                },
            )
        )["applied"]

        payload = ok(
            post(
                engine,
                "/api/v1/library/revert/batch",
                {"batch_id": applied["batch_id"]},
            )
        )

        assert payload["reverted"]["revert_of"] == applied["batch_id"]
        assert payload["reverted"]["changed"] == 2
        assert payload["reverted"]["skipped"] == 0

    def test_a_batch_above_the_threshold_is_a_job(self, engine, store, monkeypatch):
        ids = add_tracks(track("B1"), track("B2"), track("B3"))
        applied = ok(
            post(
                engine,
                "/api/v1/library/batch",
                {
                    "selection": ids_selection(*ids),
                    "operation": {"kind": "set_favorite", "value": True},
                },
            )
        )["applied"]
        monkeypatch.setattr(batch_jobs, "BATCH_JOB_THRESHOLD", 1)

        payload = ok(
            post(
                engine,
                "/api/v1/library/revert/batch",
                {"batch_id": applied["batch_id"]},
            ),
            202,
        )

        job = finished(store, payload["job_id"])
        assert job.state == JobState.SUCCEEDED
        assert job.result["revert_of"] == applied["batch_id"]

    def test_an_unknown_batch(self, engine):
        refused(
            post(engine, "/api/v1/library/revert/batch", {"batch_id": "not-a-batch"}),
            400,
            "INVALID_REQUEST",
        )


# --------------------------------------------- files, duplicates, artwork


@pytest.mark.unit
class TestFileChecks:
    def test_a_selection_is_checked_and_its_rows_say_so(self, engine, store):
        ids = add_tracks(track("Gone1"), track("Gone2"))

        payload = ok(
            post(
                engine, "/api/v1/clean/files/check", {"selection": ids_selection(*ids)}
            ),
            202,
        )

        assert payload["tracks"] == 2
        assert finished(store, payload["job_id"]).state == JobState.SUCCEEDED
        row = ok(get(engine, f"/api/v1/library/tracks/{ids[0]}"))["track"]
        assert row["file_status"] == "missing"

    def test_nothing_to_check(self, engine):
        refused(
            post(engine, "/api/v1/clean/files/check", {"selection": {"track_ids": []}}),
            400,
            "INVALID_REQUEST",
        )


@pytest.mark.unit
class TestFindingFiles:
    """Find in a folder: where a missing file is now, and nothing written (DEC-073)."""

    def checked(self, engine, store, *tracks):
        ids = add_tracks(*tracks)
        started = ok(
            post(
                engine, "/api/v1/clean/files/check", {"selection": ids_selection(*ids)}
            ),
            202,
        )
        finished(store, started["job_id"])
        return ids

    def test_a_missing_track_is_found_in_a_folder_and_nothing_changes(
        self, engine, store, tmp_path
    ):
        ids = self.checked(engine, store, track("Gone1"), track("Gone2"))
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "Gone1.mp3").write_bytes(b"x")

        payload = ok(
            post(
                engine,
                "/api/v1/clean/files/find",
                {"folder": str(tmp_path), "selection": ids_selection(*ids)},
            ),
            202,
        )

        assert payload["tracks"] == 2
        job = finished(store, payload["job_id"])
        assert job.state == JobState.SUCCEEDED
        assert job.result["found"] == [
            {"track_id": ids[0], "path": str(tmp_path / "sub" / "Gone1.mp3")}
        ]
        assert job.result["not_found"] == [ids[1]]
        row = ok(get(engine, f"/api/v1/library/tracks/{ids[0]}"))["track"]
        assert row["file_path"] == "/music/Gone1.mp3"
        assert row["file_status"] == "missing"

    def test_only_missing_tracks_are_looked_for(self, engine, store, tmp_path):
        present = tmp_path / "Here.mp3"
        present.write_bytes(b"x")
        ids = self.checked(
            engine, store, track("Here", file_path=str(present)), track("Gone")
        )

        payload = ok(
            post(
                engine,
                "/api/v1/clean/files/find",
                {"folder": str(tmp_path), "selection": ids_selection(*ids)},
            ),
            202,
        )

        assert payload["tracks"] == 1
        finished(store, payload["job_id"])

    def test_a_folder_that_is_not_a_folder(self, engine, store, tmp_path):
        ids = self.checked(engine, store, track("Gone"))
        a_file = tmp_path / "f.txt"
        a_file.write_text("x")

        for folder in (str(a_file), str(tmp_path / "nope"), "relative/dir", ""):
            refused(
                post(
                    engine,
                    "/api/v1/clean/files/find",
                    {"folder": folder, "selection": ids_selection(*ids)},
                ),
                400,
                "INVALID_REQUEST",
            )

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="Windows drops a trailing space when the test makes the folder",
    )
    def test_a_folder_name_ending_in_a_space_is_kept_as_written(
        self, engine, store, tmp_path
    ):
        ids = self.checked(engine, store, track("Gone"))
        spaced = tmp_path / "Moved "
        spaced.mkdir()
        (spaced / "Gone.mp3").write_bytes(b"x")

        payload = ok(
            post(
                engine,
                "/api/v1/clean/files/find",
                {"folder": str(spaced), "selection": ids_selection(*ids)},
            ),
            202,
        )

        job = finished(store, payload["job_id"])
        assert job.result["folder"] == str(spaced)
        assert len(job.result["found"]) == 1

    def test_nothing_missing_is_a_refusal(self, engine, store, tmp_path):
        present = tmp_path / "Here.mp3"
        present.write_bytes(b"x")
        ids = self.checked(engine, store, track("Here", file_path=str(present)))

        refused(
            post(
                engine,
                "/api/v1/clean/files/find",
                {"folder": str(tmp_path), "selection": ids_selection(*ids)},
            ),
            400,
            "INVALID_REQUEST",
            "nothing to look for",
        )

    def test_a_field_no_route_takes_is_named(self, engine):
        refused(
            post(engine, "/api/v1/clean/files/find", {"folder": "/", "path": "/x"}),
            400,
            "INVALID_REQUEST",
            "path",
        )

    def test_it_refuses_beside_an_import(self, engine, store, tmp_path):
        ids = self.checked(engine, store, track("Gone"))
        released = hold(store, "library_import")

        try:
            result = post(
                engine,
                "/api/v1/clean/files/find",
                {"folder": str(tmp_path), "selection": ids_selection(*ids)},
            )
        finally:
            released.set()

        assert result[0] == 409, result


@pytest.mark.unit
class TestPending:
    """M511 (WO-3): what CuePoint holds that is not in the files or the export."""

    def test_nothing_changed_nothing_pending(self, engine):
        add_tracks(track("Plain", genre="House"))
        assert ok(get(engine, "/api/v1/library/pending")) == {
            "values_not_in_files": 0,
            "changes_not_exported": 0,
            "last_export_at": None,
        }

    def test_an_edited_value_is_pending_in_both_ways_until_each_happens(self, engine):
        [track_id] = add_tracks(track("Edited", genre="House"))
        resolve("IMetadataService").set_override(track_id, "genre", "Techno")
        resolve("IMetadataService").set_override(track_id, "label", "Drumcode")

        pending = ok(get(engine, "/api/v1/library/pending"))

        # One per track and field, however the two are counted by track elsewhere.
        assert pending["values_not_in_files"] == 2
        assert pending["changes_not_exported"] == 2
        assert pending["last_export_at"] is None

    def test_a_field_changed_twice_is_one_change(self, engine):
        [track_id] = add_tracks(track("Twice", genre="House"))
        for value in ("Techno", "Minimal"):
            resolve("IMetadataService").set_override(track_id, "genre", value)
        assert ok(get(engine, "/api/v1/library/pending"))["changes_not_exported"] == 1


@pytest.mark.unit
class TestDuplicates:
    def scanned(self, base: str, store: JobStore) -> List[int]:
        ids = add_tracks(
            track("Same", title="Same Song", duration_seconds=300),
            track("Same too", title="Same Song", duration_seconds=301),
            track("Different", title="Another Song", duration_seconds=300),
        )
        payload = ok(
            post(base, "/api/v1/clean/duplicates/scan", {"signals": ["text"]}), 202
        )
        assert payload["signals"] == ["text"]
        assert finished(store, payload["job_id"]).state == JobState.SUCCEEDED
        return ids

    def test_scan_list_dismiss_and_restore(self, engine, store):
        ids = self.scanned(engine, store)

        listed = ok(get(engine, "/api/v1/clean/duplicates"))
        assert listed["total"] == 1
        [group] = listed["groups"]
        assert group["signal"] == "text"
        assert group["track_ids"] == sorted(ids[:2])
        assert group["dismissed"] is False

        dismissed = ok(
            post(engine, "/api/v1/clean/duplicates/dismiss", {"group_id": group["id"]})
        )
        assert dismissed["group"]["dismissed"] is True
        assert ok(get(engine, "/api/v1/clean/duplicates"))["total"] == 0
        assert (
            ok(get(engine, "/api/v1/clean/duplicates", include_dismissed="true"))[
                "total"
            ]
            == 1
        )

        refused(
            post(engine, "/api/v1/clean/duplicates/dismiss", {"group_id": group["id"]}),
            400,
            "INVALID_REQUEST",
            "already",
        )

        restored = ok(
            post(engine, "/api/v1/clean/duplicates/restore", {"group_id": group["id"]})
        )
        assert restored["group"]["dismissed"] is False
        assert ok(get(engine, "/api/v1/clean/duplicates", signal="text"))["total"] == 1

    def test_a_group_says_its_size_and_the_listing_the_tracks_it_holds(
        self, engine, store
    ):
        self.scanned(engine, store)
        listed = ok(get(engine, "/api/v1/clean/duplicates"))
        [group] = listed["groups"]
        assert group["track_count"] == 2
        assert (listed["total"], listed["track_total"]) == (1, 2)
        # Same title, so no word sets one apart; a text group is never "different mixes".
        assert [d["words"] for d in group["differing"]] == [[], []]
        assert group["mixes_differ"] is False

    def test_the_words_that_differ_are_named_per_member(self):
        from cuepoint.engine.clean_api import _listed_group
        from cuepoint.models.duplicate_group import (
            DuplicateGroup,
            DuplicateGroupMembers,
        )

        rows = {
            1: {"id": 1, "title": "Touch Me (Hotlap Remix)"},
            2: {"id": 2, "title": "Touch Me (Original Mix)"},
        }

        def listed(signal):
            return _listed_group(
                DuplicateGroupMembers(
                    group=DuplicateGroup(
                        signal=signal, group_key="k", computed_at="2026-10-27", id=1
                    ),
                    track_ids=(1, 2),
                ),
                rows,
            )

        beatport = listed("beatport")
        assert [d["words"] for d in beatport["differing"]] == [
            ["Hotlap", "Remix"],
            ["Original", "Mix"],
        ]
        assert beatport["mixes_differ"] is True
        assert beatport["track_count"] == 2
        # The same words under another signal are not a wrong match.
        assert listed("text")["mixes_differ"] is False

    def test_keep_stores_not_duplicates_and_names_nothing_to_delete(
        self, engine, store
    ):
        ids = self.scanned(engine, store)
        [group] = ok(get(engine, "/api/v1/clean/duplicates"))["groups"]

        refused(
            post(
                engine,
                "/api/v1/clean/duplicates/keep",
                {"group_id": group["id"], "track_id": ids[2]},
            ),
            400,
            "INVALID_REQUEST",
            "not in this group",
        )
        kept = ok(
            post(
                engine,
                "/api/v1/clean/duplicates/keep",
                {"group_id": group["id"], "track_id": ids[0]},
            )
        )
        assert kept["kept_track_id"] == ids[0]
        assert kept["group"]["dismissed"] is True
        assert ok(get(engine, "/api/v1/clean/duplicates"))["total"] == 0
        # Nothing was deleted: every track is still there, and Keep can be undone.
        for track_id in ids:
            ok(get(engine, f"/api/v1/library/tracks/{track_id}"))
        restored = ok(
            post(engine, "/api/v1/clean/duplicates/restore", {"group_id": group["id"]})
        )
        assert restored["group"]["dismissed"] is False

    def test_every_signal_when_none_are_named(self, engine, store):
        payload = ok(post(engine, "/api/v1/clean/duplicates/scan", {}), 202)
        assert payload["signals"] == ["path", "beatport", "text"]
        finished(store, payload["job_id"])

    def test_an_unknown_group(self, engine):
        refused(
            post(engine, "/api/v1/clean/duplicates/restore", {"group_id": 4242}),
            404,
            "NOT_FOUND",
        )

    @pytest.mark.parametrize(
        "params",
        [{"signal": "colour"}, {"include_dismissed": "maybe"}],
    )
    def test_a_listing_that_cannot_be_honoured(self, engine, params):
        refused(
            get(engine, "/api/v1/clean/duplicates", **params), 400, "INVALID_REQUEST"
        )

    def test_each_group_carries_its_members_as_library_rows(self, engine, store):
        ids = self.scanned(engine, store)

        [group] = ok(get(engine, "/api/v1/clean/duplicates"))["groups"]

        assert [member["id"] for member in group["members"]] == group["track_ids"]
        assert sorted(member["id"] for member in group["members"]) == sorted(ids[:2])
        assert {member["title"] for member in group["members"]} == {"Same Song"}
        member = group["members"][0]
        for field in ("file_path", "file_status", "match_state", "effective_key"):
            assert field in member, field

    def test_a_member_shows_the_values_a_user_sees(self, engine, store):
        # Members are Library rows, so a key typed in is the key shown: two
        # copies told apart by their effective values, not Rekordbox's.
        ids = self.scanned(engine, store)
        ok(post(engine, f"/api/v1/library/tracks/{ids[0]}/overrides", {"key": "Am"}))

        [group] = ok(get(engine, "/api/v1/clean/duplicates"))["groups"]

        [edited] = [m for m in group["members"] if m["id"] == ids[0]]
        [other] = [m for m in group["members"] if m["id"] == ids[1]]
        assert (edited["effective_key"], edited["overridden"]) == ("8A", ["key"])
        assert (other["effective_key"], other["overridden"]) == (None, [])

    def test_groups_are_paged_and_counted_whole(self, engine, store):
        add_tracks(
            track("A1", title="First Song", duration_seconds=200),
            track("A2", title="First Song", duration_seconds=200),
            track("B1", title="Second Song", duration_seconds=200),
            track("B2", title="Second Song", duration_seconds=200),
        )
        payload = ok(post(engine, "/api/v1/clean/duplicates/scan", {}), 202)
        finished(store, payload["job_id"])

        whole = ok(get(engine, "/api/v1/clean/duplicates"))
        assert (whole["total"], whole["limit"], whole["offset"]) == (2, None, 0)
        first = ok(get(engine, "/api/v1/clean/duplicates", limit=1))
        second = ok(get(engine, "/api/v1/clean/duplicates", limit=1, offset=1))

        assert (first["total"], first["limit"], len(first["groups"])) == (2, 1, 1)
        assert second["offset"] == 1
        assert [g["id"] for g in first["groups"] + second["groups"]] == [
            g["id"] for g in whole["groups"]
        ]
        assert ok(get(engine, "/api/v1/clean/duplicates", limit=0))["limit"] == 1

    @pytest.mark.parametrize("params", [{"limit": "many"}, {"offset": "x"}])
    def test_a_page_that_is_not_a_number(self, engine, params):
        refused(
            get(engine, "/api/v1/clean/duplicates", **params), 400, "INVALID_REQUEST"
        )

    @pytest.mark.parametrize("signals", ["text", ["colour"], [1]])
    def test_signals_that_are_not_signals(self, engine, signals):
        refused(
            post(engine, "/api/v1/clean/duplicates/scan", {"signals": signals}),
            400,
            "INVALID_REQUEST",
        )


@pytest.mark.unit
class TestTheNearestFolder:
    """Where "show in folder" takes a person, for a file that may not be there."""

    def test_a_file_that_is_there_is_shown_itself(self, engine, tmp_path):
        present = tmp_path / "present.mp3"
        present.write_bytes(b"x")
        [track_id] = add_tracks(track("Here", file_path=str(present)))

        payload = ok(get(engine, f"/api/v1/library/tracks/{track_id}/folder"))

        assert payload == {
            "track_id": track_id,
            "file_path": str(present),
            "file_exists": True,
            "folder": str(tmp_path),
        }

    def test_a_missing_file_leads_to_the_nearest_folder_still_there(
        self, engine, tmp_path
    ):
        gone = tmp_path / "moved" / "deeper" / "gone.mp3"
        [track_id] = add_tracks(track("Gone", file_path=str(gone)))

        payload = ok(get(engine, f"/api/v1/library/tracks/{track_id}/folder"))

        assert payload["file_exists"] is False
        assert payload["folder"] == str(tmp_path)

    def test_nothing_on_the_path_is_said_plainly(self, engine):
        path = "/Volumes/CuePoint-No-Such-Drive/Music/a.mp3"
        [track_id] = add_tracks(track("Unplugged", file_path=path))

        payload = ok(get(engine, f"/api/v1/library/tracks/{track_id}/folder"))

        assert (payload["file_exists"], payload["folder"]) == (False, None)

    def test_an_unknown_track(self, engine):
        refused(
            get(engine, "/api/v1/library/tracks/99999/folder"), 404, "TRACK_NOT_FOUND"
        )

    def test_a_track_id_that_is_not_a_number(self, engine):
        refused(
            get(engine, "/api/v1/library/tracks/abc/folder"),
            400,
            "INVALID_REQUEST",
            "track id",
        )

    def test_the_token_is_required(self, engine):
        [track_id] = add_tracks(track("Private"))
        status, payload = call(
            engine, "GET", f"/api/v1/library/tracks/{track_id}/folder", token=None
        )
        assert status == 401, payload


@pytest.mark.unit
class TestArtworkScans:
    def test_a_selection_is_scanned(self, engine, store):
        ids = add_tracks(track("Art"))
        payload = ok(
            post(
                engine, "/api/v1/clean/artwork/scan", {"selection": ids_selection(*ids)}
            ),
            202,
        )
        assert payload["tracks"] == 1
        assert payload["fetch_beatport"] is False
        finished(store, payload["job_id"])

    def test_fetching_beatport_must_be_a_boolean(self, engine):
        ids = add_tracks(track("ArtFlag"))
        refused(
            post(
                engine,
                "/api/v1/clean/artwork/scan",
                {"selection": ids_selection(*ids), "fetch_beatport": "yes"},
            ),
            400,
            "INVALID_REQUEST",
            "fetch_beatport",
        )

    def test_refused_beside_a_file_check(self, engine, store):
        ids = add_tracks(track("ArtBusy"))
        released = hold(store, "file_check")
        try:
            error = refused(
                post(
                    engine,
                    "/api/v1/clean/artwork/scan",
                    {"selection": ids_selection(*ids)},
                ),
                409,
                "LIBRARY_BUSY",
            )
            assert error["job_type"] == "file_check"
        finally:
            released.set()


# --------------------------------------------------------------- tag writes


KEY_ONLY = {"write_year": False, "write_label": False, "write_comment": False}


@pytest.fixture
def audio(tmp_path) -> List[int]:
    """Three real MP3s keyed Am (Beatport's, by an accepted match), each checked present."""
    paths = [
        audio_copy(tmp_path / "music", "mp3", f"song{number}.mp3")
        for number in range(3)
    ]
    ids = add_tracks(
        *[
            track(f"Song{number}", file_path=str(path), key="Am")
            for number, path in enumerate(paths)
        ]
    )
    for track_id in ids:
        accept_with_key(resolve("IDatabaseService"), track_id, "A Minor")
    record_files(
        *[
            TrackFileStatus(track_id, FILE_PRESENT, str(path), NOW, path.stat().st_size)
            for track_id, path in zip(ids, paths)
        ]
    )
    return ids


@pytest.mark.unit
class TestTagWrites:
    def preview(self, base: str, ids: List[int]) -> Dict[str, Any]:
        return ok(
            post(
                base,
                "/api/v1/clean/tags/preview",
                {"selection": ids_selection(*ids), "options": KEY_ONLY},
            )
        )["preview"]

    def written(self, base: str, store: JobStore, ids: List[int]) -> str:
        preview = self.preview(base, ids)
        started = ok(
            post(
                base, "/api/v1/clean/tags/write", {"preview_id": preview["preview_id"]}
            ),
            202,
        )
        assert started["preview_id"] == preview["preview_id"]
        job = finished(store, started["job_id"])
        assert job.state == JobState.SUCCEEDED, job.error
        return str(started["job_id"])

    def test_a_preview_answered_inline(self, engine, audio):
        preview = self.preview(engine, audio)
        assert preview["total"] == 3
        assert preview["files"] == 3
        assert preview["fields"]["key"] == 3
        assert preview["options"]["write_comment"] is False
        assert preview["options"]["embed_missing_artwork"] is False

    def test_a_preview_answered_as_a_job_keeps_the_jobs_id(
        self, engine, store, audio, monkeypatch
    ):
        monkeypatch.setattr(tag_write_jobs, "BATCH_JOB_THRESHOLD", 0)

        started = ok(
            post(
                engine,
                "/api/v1/clean/tags/preview",
                {"selection": ids_selection(*audio), "options": KEY_ONLY},
            ),
            202,
        )

        assert started["preview_id"] == started["job_id"]
        job = finished(store, started["job_id"])
        assert job.state == JobState.SUCCEEDED
        assert job.result["preview_id"] == started["job_id"]
        results = ok(get(engine, f"/api/v1/jobs/{started['job_id']}/results"))
        assert results["result"]["files"] == 3

    @pytest.mark.parametrize(
        "options, word",
        [
            ({"write_genre": "false"}, "write_genre"),
            ({"write_colour": True}, "write_colour"),
            ({"key_format": "open"}, "key_format"),
            ("everything", "options"),
        ],
    )
    def test_options_that_are_not_options(self, engine, audio, options, word):
        refused(
            post(
                engine,
                "/api/v1/clean/tags/preview",
                {"selection": ids_selection(*audio), "options": options},
            ),
            400,
            "INVALID_REQUEST",
            word,
        )

    def test_a_write_by_preview_id_is_refused_the_second_time(
        self, engine, store, audio
    ):
        preview = self.preview(engine, audio)
        first = ok(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"]},
            ),
            202,
        )
        finished(store, first["job_id"])

        error = refused(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"]},
            ),
            404,
            "TAG_WRITE_PREVIEW_NOT_FOUND",
            "preview again",
        )
        assert error["preview_id"] == preview["preview_id"]

    def test_a_write_with_options_writes_only_those_fields(
        self, engine, store, audio, tmp_path
    ):
        preview = ok(
            post(
                engine,
                "/api/v1/clean/tags/preview",
                {
                    "selection": ids_selection(*audio),
                    "options": {"write_year": False, "write_label": False},
                },
            )
        )["preview"]
        assert preview["fields"]["comment"] == 3

        started = ok(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"], "options": KEY_ONLY},
            ),
            202,
        )
        job = finished(store, started["job_id"])

        assert job.state == JobState.SUCCEEDED, job.error
        assert job.result["fields"]["key"] == 3 and job.result["fields"]["comment"] == 0
        record = ok(get(engine, "/api/v1/clean/tags/writes", job_id=started["job_id"]))
        assert {row["field"] for row in record["writes"]} == {"key"}

    def test_a_write_wider_than_its_preview_is_a_400_and_keeps_the_preview(
        self, engine, store, audio
    ):
        preview = self.preview(engine, audio)

        refused(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {
                    "preview_id": preview["preview_id"],
                    "options": {**KEY_ONLY, "write_comment": True},
                },
            ),
            400,
            "INVALID_REQUEST",
            "comment",
        )
        refused(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {
                    "preview_id": preview["preview_id"],
                    "options": {**KEY_ONLY, "embed_missing_artwork": True},
                },
            ),
            400,
            "INVALID_REQUEST",
            "artwork",
        )
        refused(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"], "options": {"write_genre": "x"}},
            ),
            400,
            "INVALID_REQUEST",
            "write_genre",
        )
        started = ok(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"]},
            ),
            202,
        )
        assert finished(store, started["job_id"]).state == JobState.SUCCEEDED

    def test_the_count_route_says_what_a_write_would_do(self, engine, store, audio):
        preview = ok(
            post(
                engine,
                "/api/v1/clean/tags/preview",
                {"selection": ids_selection(*audio), "options": {"write_year": False}},
            )
        )["preview"]
        assert "field_choices" in preview
        counted = ok(
            post(
                engine,
                "/api/v1/clean/tags/preview/count",
                {"preview_id": preview["preview_id"], "options": KEY_ONLY},
            )
        )
        assert counted["files"] == 3
        assert counted["fields"]["key"] == 3 and counted["fields"]["comment"] == 0
        assert set(counted["fields"]) == set(preview["fields"])
        nothing = ok(
            post(
                engine,
                "/api/v1/clean/tags/preview/count",
                {
                    "preview_id": preview["preview_id"],
                    "options": {**KEY_ONLY, "write_key": False, "write_genre": True},
                },
            )
        )
        assert nothing["files"] == 0 and nothing["fields"]["genre"] == 0

        # The preview is kept, and a write with the same options does what was counted.
        started = ok(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"], "options": KEY_ONLY},
            ),
            202,
        )
        job = finished(store, started["job_id"])
        assert job.result["written"] == counted["files"]
        assert job.result["fields"] == counted["fields"]

    def test_the_count_route_follows_keep_existing(
        self, engine, store, audio, tmp_path
    ):
        from cuepoint.data.tag_fields import display_value, read_tag_fields
        from cuepoint.data.tag_writer import write_key_comment_year_to_file

        held = tmp_path / "music" / "song0.mp3"
        write_key_comment_year_to_file(str(held), "C", None, None, None, None, None)
        preview = self.preview(engine, audio)
        base = {"preview_id": preview["preview_id"]}
        count = "/api/v1/clean/tags/preview/count"
        keep = {**KEY_ONLY, "keep_existing": True}

        replacing = ok(post(engine, count, {**base, "options": KEY_ONLY}))
        keeping = ok(post(engine, count, {**base, "options": keep}))

        assert (replacing["files"], keeping["files"]) == (3, 2)
        assert (replacing["fields"]["key"], keeping["fields"]["key"]) == (3, 2)
        assert preview["field_choices"]["key"]["normal"] == {"replace": 1, "fill": 2}

        started = ok(
            post(engine, "/api/v1/clean/tags/write", {**base, "options": keep}), 202
        )
        job = finished(store, started["job_id"])
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.result["written"] == keeping["files"]
        assert job.result["fields"] == keeping["fields"]
        assert display_value(read_tag_fields(held).value("key")) == "C"
        record = ok(get(engine, "/api/v1/clean/tags/writes", job_id=started["job_id"]))
        by_outcome = {}
        for row in record["writes"]:
            by_outcome.setdefault(row["outcome"], []).append(row)
        assert len(by_outcome["written"]) == 2
        [kept] = by_outcome["skipped"]
        assert (kept["track_id"], kept["field"]) == (audio[0], "key")
        assert record["restorable"] == 2

    def test_nothing_ticked_counts_nothing_and_keeps_the_preview(
        self, engine, store, audio
    ):
        preview = self.preview(engine, audio)
        base = {"preview_id": preview["preview_id"]}
        none = {
            "write_key": False,
            "write_year": False,
            "write_label": False,
            "write_bpm": False,
            "write_genre": False,
            "write_comment": False,
        }
        count = "/api/v1/clean/tags/preview/count"

        counted = ok(post(engine, count, {**base, "options": none}))

        assert counted["files"] == 0
        assert set(counted["fields"]) == set(preview["fields"])
        assert set(counted["fields"].values()) == {0}
        refused(
            post(engine, count, {**base, "options": {**none, "key_format": "x"}}),
            400,
            "INVALID_REQUEST",
            "key_format",
        )
        refused(
            post(engine, count, {"preview_id": "never-made", "options": none}),
            404,
            "TAG_WRITE_PREVIEW_NOT_FOUND",
        )
        # Omitted toggles mean their defaults: bpm and genre are off already.
        omitted = {"write_key": False, "write_year": False, "write_label": False}
        omitted["write_comment"] = False
        again = ok(post(engine, count, {**base, "options": omitted}))
        assert again["files"] == 0 and set(again["fields"].values()) == {0}
        started = ok(post(engine, "/api/v1/clean/tags/write", base), 202)
        assert finished(store, started["job_id"]).state == JobState.SUCCEEDED

    def test_a_write_that_changes_no_file_is_accepted_and_records_why(
        self, engine, store, audio, tmp_path
    ):
        from cuepoint.data.tag_writer import write_key_comment_year_to_file

        for number in range(3):
            path = tmp_path / "music" / f"song{number}.mp3"
            write_key_comment_year_to_file(
                str(path), "Am", None, None, None, None, None
            )
        preview = self.preview(engine, audio)
        assert preview["files"] == 0

        started = ok(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": preview["preview_id"], "options": KEY_ONLY},
            ),
            202,
        )
        job = finished(store, started["job_id"])

        assert job.state == JobState.SUCCEEDED, job.error
        assert job.result["total"] == 0 and job.result["written"] == 0
        record = ok(get(engine, "/api/v1/clean/tags/writes", job_id=started["job_id"]))
        assert record["total"] == 3 and record["restorable"] == 0
        assert {row["outcome"] for row in record["writes"]} == {"skipped"}

    def test_the_count_route_refuses_what_it_cannot_count(self, engine, audio):
        preview = self.preview(engine, audio)
        base = {"preview_id": preview["preview_id"]}
        count = "/api/v1/clean/tags/preview/count"

        refused(
            post(engine, count, {"preview_id": "never-made", "options": KEY_ONLY}),
            404,
            "TAG_WRITE_PREVIEW_NOT_FOUND",
        )
        refused(
            post(
                engine, count, {**base, "options": {**KEY_ONLY, "write_comment": True}}
            ),
            400,
            "INVALID_REQUEST",
            "comment",
        )
        refused(post(engine, count, base), 400, "INVALID_REQUEST", "options")
        refused(post(engine, count, {**base, "options": "all"}), 400, "INVALID_REQUEST")
        refused(post(engine, count, {"options": KEY_ONLY}), 400, "INVALID_REQUEST")
        refused(
            post(engine, count, {**base, "options": KEY_ONLY, "extra": 1}),
            400,
            "INVALID_REQUEST",
            "extra",
        )

    def test_an_unknown_preview(self, engine):
        refused(
            post(engine, "/api/v1/clean/tags/write", {"preview_id": "never-made"}),
            404,
            "TAG_WRITE_PREVIEW_NOT_FOUND",
        )

    def test_the_record_of_a_write_and_its_restore_by_job(self, engine, store, audio):
        job_id = self.written(engine, store, audio)

        record = ok(get(engine, "/api/v1/clean/tags/writes", job_id=job_id))
        assert record["total"] == 3
        assert record["unconfirmed"] == 0
        assert record["restorable"] == 3
        assert {row["field"] for row in record["writes"]} == {"key"}
        assert all(row["pending"] is False for row in record["writes"])
        assert set(record["writes"][0]) == {
            "id",
            "job_id",
            "track_id",
            "file_path",
            "field",
            "old_value",
            "old_value_read",
            "new_value",
            "outcome",
            "reason",
            "written_at",
            "pending",
            "restore_of",
        }

        started = ok(
            post(engine, "/api/v1/clean/tags/restore", {"job_id": job_id}), 202
        )
        assert started["writes"] == 3
        assert started["unconfirmed"] == 0
        assert started["restored_job_id"] == job_id
        assert finished(store, started["job_id"]).state == JobState.SUCCEEDED

        after = ok(get(engine, "/api/v1/clean/tags/writes", job_id=job_id))
        assert after["restorable"] == 0

    def test_a_restore_by_track(self, engine, store, audio):
        self.written(engine, store, audio)
        started = ok(
            post(engine, "/api/v1/clean/tags/restore", {"track_id": audio[1]}), 202
        )
        assert started["writes"] == 1
        assert started["track_id"] == audio[1]
        finished(store, started["job_id"])
        track_record = ok(get(engine, "/api/v1/clean/tags/writes", track_id=audio[1]))
        assert track_record["restorable"] == 0
        assert track_record["total"] == 2

    def test_a_write_interrupted_after_its_record_shows_unconfirmed_rows(
        self, engine, store, audio
    ):
        job_id = self.written(engine, store, audio)
        # What an engine killed between recording and confirming leaves behind.
        with resolve("IDatabaseService").transaction() as connection:
            connection.execute(
                "UPDATE file_writes SET pending = 1 WHERE job_id = ?", (job_id,)
            )

        record = ok(get(engine, "/api/v1/clean/tags/writes", job_id=job_id))
        assert record["unconfirmed"] == 3
        assert record["restorable_unconfirmed"] == 3
        assert all(row["pending"] is True for row in record["writes"])

        started = ok(
            post(engine, "/api/v1/clean/tags/restore", {"job_id": job_id}), 202
        )
        assert started["writes"] == 3
        assert started["unconfirmed"] == 3
        assert finished(store, started["job_id"]).state == JobState.SUCCEEDED

    def test_the_record_is_paged(self, engine, store, audio):
        job_id = self.written(engine, store, audio)
        page = ok(
            get(engine, "/api/v1/clean/tags/writes", job_id=job_id, limit=1, offset=1)
        )
        assert len(page["writes"]) == 1
        assert page["total"] == 3
        assert (page["limit"], page["offset"]) == (1, 1)
        everything = ok(get(engine, "/api/v1/clean/tags/writes", job_id=job_id))
        assert page["writes"][0] == everything["writes"][1]

    @pytest.mark.parametrize(
        "params",
        [
            {},
            {"job_id": "x", "track_id": 1},
            {"track_id": "one"},
            {"job_id": "x", "limit": "all"},
        ],
    )
    def test_a_record_that_cannot_be_read(self, engine, params):
        refused(
            get(engine, "/api/v1/clean/tags/writes", **params), 400, "INVALID_REQUEST"
        )

    @pytest.mark.parametrize(
        "body, status",
        [
            ({}, 400),
            ({"job_id": "x", "track_id": 1}, 400),
            ({"job_id": "nothing-written"}, 400),
        ],
    )
    def test_a_restore_that_cannot_be_honoured(self, engine, body, status):
        refused(
            post(engine, "/api/v1/clean/tags/restore", body), status, "INVALID_REQUEST"
        )

    def test_a_preview_is_refused_beside_a_running_tag_write(
        self, engine, store, audio
    ):
        released = hold(store, "tag_write")
        try:
            error = refused(
                post(
                    engine,
                    "/api/v1/clean/tags/preview",
                    {"selection": ids_selection(*audio), "options": KEY_ONLY},
                ),
                409,
                "LIBRARY_BUSY",
            )
            assert error["job_type"] == "tag_write"
        finally:
            released.set()


# ---------------------------------------------------------- health and rows


@pytest.fixture
def troubled(engine, tmp_path) -> Dict[str, int]:
    """A library holding every problem Health counts, each on its own track."""
    present = tmp_path / "present.mp3"
    present.write_bytes(b"not really audio")
    ids = add_tracks(
        track("Missing"),
        track("Unreadable", key="Am", bpm=120.0, genre="House"),
        track(
            "Dup A",
            title="Twin",
            duration_seconds=240,
            key="Am",
            bpm=120.0,
            genre="House",
        ),
        track(
            "Dup B",
            title="Twin",
            duration_seconds=241,
            key="Am",
            bpm=120.0,
            genre="House",
        ),
        track("Review", key="Am", bpm=120.0, genre="House"),
        track("Disputed", key="Am", bpm=120.0, genre="House"),
        track("Accepted", key="Am", bpm=120.0, genre="House"),
        track("No art", file_path=str(present), key="Am", bpm=120.0, genre="House"),
        # Rekordbox's key is not a key (DEC-201): this one counts as missing.
        track("Rekordbox only", key="Am", bpm=120.0, genre="House"),
    )
    names = dict(
        zip(
            [
                "missing",
                "unreadable",
                "dup_a",
                "dup_b",
                "review",
                "disputed",
                "accepted",
                "no_art",
                "rekordbox_only",
            ],
            ids,
        )
    )
    # Every other track has a key of its own, typed in; Rekordbox's is not one.
    for name, track_id in names.items():
        if name not in ("missing", "rekordbox_only"):
            resolve("IMetadataService").set_override(track_id, "key", "Am")
    record_files(
        TrackFileStatus(names["missing"], FILE_MISSING, "/music/Missing.mp3", NOW),
        TrackFileStatus(
            names["unreadable"], FILE_UNREADABLE, "/music/Unreadable.mp3", NOW
        ),
        TrackFileStatus(names["no_art"], FILE_PRESENT, str(present), NOW, 16),
    )
    attempt(names["review"], candidate(10))
    first = attempt(names["disputed"], candidate(20))
    resolve("IMatchStateService").accept(
        names["disputed"], candidates_of(first.id)[0].id
    )
    attempt(names["disputed"], candidate(21))
    attempt(names["accepted"], candidate(30, score=97))
    # A user's decision no newer attempt disputes: decided by a person, and so
    # the track that tells "disputed" apart from "decided by a user".
    [rejected] = add_tracks(track("Rejected", key="Am", bpm=120.0, genre="House"))
    resolve("IMetadataService").set_override(rejected, "key", "Am")
    attempt(rejected, candidate(40))
    resolve("IMatchStateService").reject(rejected)
    names["rejected"] = rejected
    with resolve("IDatabaseService").transaction():
        resolve("IArtworkRepository").record_embedded(
            [EmbeddedRecord(names["no_art"], "none", None, NOW, str(present))]
        )
    resolve("IDuplicateService").scan(["text"])
    return names


@pytest.mark.unit
class TestSyncingAReview:
    """Sync: a read-only preview, then one job that writes the files and, for what it
    wrote, accepts the ticked tracks and copies the values, all under one batch."""

    ALL = {
        "write_key": False,
        "write_genre": True,
        "write_label": True,
        "write_year": True,
        "write_bpm": True,
        "write_comment": False,
        "embed_missing_artwork": False,
        "keep_existing": False,
    }

    def only(self, *names: str, keep: bool = False) -> Dict[str, Any]:
        options = {key: False for key in self.ALL}
        for name in names:
            options[f"write_{name}"] = True
        options["keep_existing"] = keep
        return options

    @pytest.fixture
    def ticked(self, tmp_path):
        """Two real MP3s matched with certainty (so ticked): ``first`` and ``second``."""
        paths = [
            audio_copy(tmp_path / "music", "mp3", f"sync{number}.mp3")
            for number in range(2)
        ]
        ids = add_tracks(
            *[
                track(
                    f"Sync{number}",
                    file_path=str(path),
                    genre="Deep House",
                    label="Rekordbox Label",
                    bpm=120.0,
                    year=1999,
                )
                for number, path in enumerate(paths)
            ]
        )
        for number, track_id in enumerate(ids):
            attempt(
                track_id,
                candidate(
                    300 + number,
                    score=99.0,
                    genre="Techno",
                    label="Drumcode",
                    bpm="124",
                    release_year=2020,
                ),
            )
        record_files(
            *[
                TrackFileStatus(
                    track_id, FILE_PRESENT, str(path), NOW, path.stat().st_size
                )
                for track_id, path in zip(ids, paths)
            ]
        )
        return ids, paths

    def preview(self, base: str, ids: List[int]) -> Dict[str, Any]:
        return ok(
            post(
                base,
                "/api/v1/clean/sync-preview",
                {"selection": ids_selection(*ids), "options": self.ALL},
            )
        )["preview"]

    def sync(
        self, base: str, store: JobStore, ids: List[int], options: Dict[str, Any]
    ) -> Job:
        preview = self.preview(base, ids)
        started = ok(
            post(
                base,
                "/api/v1/clean/sync",
                {"preview_id": preview["preview_id"], "options": options},
            ),
            202,
        )
        return finished(store, started["job_id"])

    def file_value(self, path: Path, name: str) -> Optional[str]:
        from cuepoint.data.tag_fields import display_value, read_tag_fields

        return display_value(read_tag_fields(str(path)).value(name))

    def layer(self, track_id: int) -> Any:
        return resolve("IMetadataService").get(track_id)

    def test_the_preview_counts_what_would_change_and_writes_nothing(
        self, engine, ticked
    ):
        ids, paths = ticked
        before = [path.read_bytes() for path in paths]

        preview = self.preview(engine, ids)

        # The match's values are laid over what the tracks show, so every field counts.
        assert preview["files"] == 2
        assert preview["fields"]["genre"] == 2
        assert preview["fields"]["bpm"] == 2
        assert preview["fields"]["label"] == 2
        assert preview["fields"]["year"] == 2
        # Nothing was written: not to a file, not to CuePoint's own values, not a decision.
        assert [path.read_bytes() for path in paths] == before
        for track_id in ids:
            record = self.layer(track_id)
            assert record is None or all(
                getattr(record, name) is None
                for name in ("genre", "label", "bpm", "year")
            )
            state = resolve("IMatchRepository").get_match(track_id)
            assert state.decided_by == "auto"

    def test_tracks_of_several_playlists_sync_as_one_job_and_one_undo(
        self, engine, store, ticked
    ):
        """M509 (WO-2): "Sync all reviewed" needs no new route. The selection is
        the union of each playlist's ticked ids, and the job, its batch and its
        undo are one however many playlists the tracks came from."""
        ids, _paths = ticked
        job = self.sync(engine, store, ids, self.only("genre"))
        assert job.state == JobState.SUCCEEDED
        synced = job.result["synced"]
        assert synced["tracks"] == 2 and synced["batch_id"] == job.id

    def test_the_preview_keeps_the_key_the_track_already_shows(self, engine, tmp_path):
        path = audio_copy(tmp_path / "music", "mp3", "keyed.mp3")
        [track_id] = add_tracks(track("Keyed", file_path=str(path), key="Gm"))
        resolve("IMetadataService").set_override(track_id, "key", "Gm")
        attempt(track_id, candidate(310, score=80.0, key="A min"))
        record_files(
            TrackFileStatus(track_id, FILE_PRESENT, str(path), NOW, path.stat().st_size)
        )
        options = {**self.ALL, "write_key": True}

        preview = ok(
            post(
                engine,
                "/api/v1/clean/sync-preview",
                {"selection": ids_selection(track_id), "options": options},
            )
        )["preview"]

        # The person's own key (Gm) wins over the match's (Am); without one, the match's would show.
        [change] = preview["changes"]
        assert change["fields"]["key"]["to"] == "Gm"

    def test_only_the_ticked_fields_reach_the_files_and_the_layer(
        self, engine, store, ticked
    ):
        ids, paths = ticked

        job = self.sync(engine, store, ids, self.only("genre"))

        assert job.state == JobState.SUCCEEDED, job.error
        for track_id, path in zip(ids, paths):
            assert self.file_value(path, "genre") == "Techno"
            assert self.file_value(path, "bpm") is None
            assert self.file_value(path, "label") is None
            record = self.layer(track_id)
            assert record.genre == "Techno"
            # What was not ticked is untouched in CuePoint's own values too.
            assert record.bpm is None and record.label is None and record.year is None
            state = resolve("IMatchRepository").get_match(track_id)
            assert (state.state, state.decided_by) == ("accepted", "user")
        assert job.result["synced"] == {"tracks": 2, "values": 2, "batch_id": job.id}

    def test_a_value_you_typed_stays_unless_it_is_ticked_and_written(
        self, engine, store, ticked
    ):
        ids, paths = ticked
        resolve("IMetadataService").set_override(ids[0], "genre", "Mine")

        job = self.sync(engine, store, ids, self.only("bpm"))
        assert job.state == JobState.SUCCEEDED, job.error
        # Genre was not ticked: the typed one is still there, and the file has none.
        assert self.layer(ids[0]).genre == "Mine"
        assert self.file_value(paths[0], "genre") is None

        job = self.sync(engine, store, ids, self.only("genre"))
        assert job.state == JobState.SUCCEEDED, job.error
        # Ticked and written: the match's value replaces it, in the file and in the layer alike.
        assert self.file_value(paths[0], "genre") == "Techno"
        assert self.layer(ids[0]).genre == "Techno"

    def test_a_field_a_file_keeps_is_not_copied(self, engine, store, ticked):
        from mutagen.id3 import ID3, TCON

        ids, paths = ticked
        tags = ID3()
        tags.add(TCON(encoding=3, text="Held"))
        tags.save(str(paths[1]))
        resolve("IMetadataService").set_override(ids[1], "genre", "Mine")

        job = self.sync(engine, store, ids, self.only("genre", keep=True))

        assert job.state == JobState.SUCCEEDED, job.error
        # The first file had no genre: written, so copied.
        assert self.file_value(paths[0], "genre") == "Techno"
        assert self.layer(ids[0]).genre == "Techno"
        # The second kept its own, so nothing was written and nothing was copied: the layer
        # still holds what it held, and the files and the values agree.
        assert self.file_value(paths[1], "genre") == "Held"
        assert self.layer(ids[1]).genre == "Mine"
        assert job.result["synced"]["values"] == 1

    def test_a_write_that_fails_leaves_the_values_and_decisions_alone(
        self, engine, store, ticked, monkeypatch
    ):
        ids, paths = ticked
        before = [path.read_bytes() for path in paths]

        from cuepoint.services.tag_write_service import TagWriteService

        def refuse(
            self: Any,
            planned: Any,
            options: Any,
            job_id: Any,
            tally: Any,
            *a: Any,
            **k: Any,
        ) -> None:
            tally.failed += 1

        monkeypatch.setattr(TagWriteService, "_write_file", refuse)

        job = self.sync(engine, store, ids, self.only("genre", "bpm"))

        assert [path.read_bytes() for path in paths] == before
        assert job.result["written"] == 0
        for track_id in ids:
            record = self.layer(track_id)
            assert record is None or (record.genre is None and record.bpm is None)
            assert resolve("IMatchRepository").get_match(track_id).decided_by == "auto"

    def comment_sync(
        self,
        base: str,
        store: JobStore,
        ids: List[int],
        text: str,
        *,
        keep: bool = False,
        names: tuple = ("genre",),
    ) -> Job:
        """A Sync with the Comment row ticked, previewed and sent as the window does."""
        options = {
            **self.only(*names, keep=False),
            "write_comment": True,
            "comment_text": text,
        }
        preview = ok(
            post(
                base,
                "/api/v1/clean/sync-preview",
                {"selection": ids_selection(*ids), "options": options},
            )
        )["preview"]
        started = ok(
            post(
                base,
                "/api/v1/clean/sync",
                {
                    "preview_id": preview["preview_id"],
                    "options": {**options, "keep_existing": keep},
                },
            ),
            202,
        )
        return finished(store, started["job_id"])

    def test_the_comment_is_the_text_typed_and_is_counted_in_the_preview(
        self, engine, ticked
    ):
        ids, _ = ticked

        options = {**self.only("genre"), "write_comment": True, "comment_text": "ok"}
        preview = ok(
            post(
                engine,
                "/api/v1/clean/sync-preview",
                {"selection": ids_selection(*ids), "options": options},
            )
        )["preview"]

        assert preview["fields"]["comment"] == 2
        assert preview["field_choices"]["comment"] == {"fill": 2, "replace": 0}
        assert preview["changes"][0]["fields"]["comment"]["to"] == "ok"

    def test_a_synced_comment_reaches_the_file_but_is_not_a_copied_value(
        self, engine, store, ticked
    ):
        ids, paths = ticked

        job = self.comment_sync(engine, store, ids, "checked")

        assert job.state == JobState.SUCCEEDED, job.error
        for track_id, path in zip(ids, paths):
            assert self.file_value(path, "comment") == "checked"
            assert self.file_value(path, "genre") == "Techno"
            # The comment is the person's text, not a Beatport value: nothing of it is copied.
            assert self.layer(track_id).genre == "Techno"
        assert job.result["synced"]["values"] == 2

    def test_keeping_the_files_values_keeps_a_comment_already_there(
        self, engine, store, ticked
    ):
        from mutagen.id3 import COMM, ID3

        ids, paths = ticked
        tags = ID3()
        tags.add(COMM(encoding=3, lang="eng", desc="", text="mine"))
        tags.save(str(paths[1]))

        job = self.comment_sync(engine, store, ids, "ok", keep=True)

        assert job.state == JobState.SUCCEEDED, job.error
        assert self.file_value(paths[0], "comment") == "ok"
        assert self.file_value(paths[1], "comment") == "mine"

    def test_without_keep_a_comment_in_the_file_is_replaced(
        self, engine, store, ticked
    ):
        from mutagen.id3 import COMM, ID3

        ids, paths = ticked
        tags = ID3()
        tags.add(COMM(encoding=3, lang="eng", desc="", text="mine"))
        tags.save(str(paths[1]))

        job = self.comment_sync(engine, store, ids, "ok", keep=False)

        assert job.state == JobState.SUCCEEDED, job.error
        assert self.file_value(paths[1], "comment") == "ok"

    def test_undoing_the_save_puts_the_comment_back(self, engine, store, ticked):
        from mutagen.id3 import COMM, ID3

        ids, paths = ticked
        tags = ID3()
        tags.add(COMM(encoding=3, lang="eng", desc="", text="mine"))
        tags.save(str(paths[1]))
        job = self.comment_sync(engine, store, ids, "ok")
        assert self.file_value(paths[0], "comment") == "ok"

        undo = ok(post(engine, "/api/v1/clean/tags/restore", {"job_id": job.id}), 202)
        restored = finished(store, undo["job_id"])

        assert restored.state == JobState.SUCCEEDED, restored.error
        assert self.file_value(paths[0], "comment") is None
        assert self.file_value(paths[1], "comment") == "mine"

    def test_a_request_that_does_not_name_the_comment_does_not_write_it(
        self, engine, store, ticked
    ):
        ids, paths = ticked
        options = {
            key: value
            for key, value in self.only("genre").items()
            if key != "write_comment"
        }
        preview = ok(
            post(
                engine,
                "/api/v1/clean/sync-preview",
                {"selection": ids_selection(*ids), "options": options},
            )
        )["preview"]
        started = ok(
            post(
                engine,
                "/api/v1/clean/sync",
                {"preview_id": preview["preview_id"], "options": options},
            ),
            202,
        )

        job = finished(store, started["job_id"])

        assert "comment" not in preview["field_choices"]
        assert job.state == JobState.SUCCEEDED, job.error
        for path in paths:
            assert self.file_value(path, "comment") is None

    def test_a_comment_is_one_clean_line_within_the_cap(self, engine, store, ticked):
        ids, paths = ticked

        job = self.comment_sync(engine, store, ids, "  line one\nline\x00 two\t ")

        assert job.state == JobState.SUCCEEDED, job.error
        assert self.file_value(paths[0], "comment") == "line one line two"
        status, body = post(
            engine,
            "/api/v1/clean/sync-preview",
            {
                "selection": ids_selection(*ids),
                "options": {
                    **self.only("genre"),
                    "write_comment": True,
                    "comment_text": "x" * 256,
                },
            },
        )
        assert status == 400, body

    def test_a_sync_that_cannot_start_writes_nothing(self, engine, ticked):
        ids, _ = ticked
        refused(
            post(
                engine,
                "/api/v1/clean/sync",
                {"preview_id": "nope", "options": self.only("genre")},
            ),
            404,
            "TAG_WRITE_PREVIEW_NOT_FOUND",
        )
        for track_id in ids:
            assert resolve("IMatchRepository").get_match(track_id).decided_by == "auto"

    def test_undoing_the_save_restores_the_files_and_reverts_the_values(
        self, engine, store, ticked
    ):
        ids, paths = ticked
        before = [path.read_bytes() for path in paths]
        job = self.sync(engine, store, ids, self.only("genre", "bpm"))
        assert job.state == JobState.SUCCEEDED, job.error
        assert self.layer(ids[0]).genre == "Techno"

        undo = ok(post(engine, "/api/v1/clean/tags/restore", {"job_id": job.id}), 202)
        restored = finished(store, undo["job_id"])

        assert restored.state == JobState.SUCCEEDED, restored.error
        assert restored.result["values_reverted"] > 0
        for track_id, path, bytes_before in zip(ids, paths, before):
            assert self.file_value(path, "genre") is None
            assert path.read_bytes() != b""
            record = self.layer(track_id)
            assert record is None or (record.genre is None and record.bpm is None)
            # The decision goes back too: the track is the matcher's own again.
            assert resolve("IMatchRepository").get_match(track_id).decided_by == "auto"
        assert bytes_before is not None

    def test_a_restore_of_an_ordinary_save_has_no_values_to_revert(
        self, engine, store, audio
    ):
        started = ok(
            post(
                engine,
                "/api/v1/clean/tags/preview",
                {"selection": ids_selection(*audio), "options": KEY_ONLY},
            )
        )["preview"]
        write = ok(
            post(
                engine,
                "/api/v1/clean/tags/write",
                {"preview_id": started["preview_id"]},
            ),
            202,
        )
        finished(store, write["job_id"])

        undo = ok(
            post(engine, "/api/v1/clean/tags/restore", {"job_id": write["job_id"]}),
            202,
        )

        assert finished(store, undo["job_id"]).result["values_reverted"] == 0


@pytest.mark.unit
class TestTickingAReviewAsAWhole:
    def review_run(self, ids: List[int]) -> str:
        resolve("IMatchJobRepository").create(
            "tick-run", ids, rematch=False, selected=len(ids), created_at=NOW
        )
        return "tick-run"

    def test_tick_all_does_not_accept_a_proposal_the_guards_turned_down(self, engine):
        sure, guarded = add_tracks(track("TickSure"), track("TickGuarded"))
        attempt(sure, candidate(400, score=99.0))
        attempt(guarded, candidate(401, score=80.0, guard_ok=False))
        run = self.review_run([sure, guarded])
        ok(
            post(
                engine,
                "/api/v1/clean/match/ticks",
                {"ticked": False, "scope": {"job_id": run}},
            )
        )

        answer = ok(
            post(
                engine,
                "/api/v1/clean/match/ticks",
                {"ticked": True, "scope": {"job_id": run}},
            )
        )

        assert answer["changed"] == 1 and answer["skipped"] == 1
        assert resolve("IMatchRepository").get_match(sure).state == "accepted"
        assert resolve("IMatchRepository").get_match(guarded).state == "needs_review"
        # Named on its own, it can be ticked.
        ok(
            post(
                engine,
                "/api/v1/clean/match/ticks",
                {"ticked": True, "track_ids": [guarded]},
            )
        )
        assert resolve("IMatchRepository").get_match(guarded).state == "accepted"

    def test_ticking_is_refused_while_a_match_runs(self, engine, store):
        [one] = add_tracks(track("TickBusy"))
        attempt(one, candidate(410, score=99.0))
        released = hold(store, "clean_match")
        try:
            refused(
                post(
                    engine,
                    "/api/v1/clean/match/ticks",
                    {"ticked": False, "track_ids": [one]},
                ),
                409,
                "MATCH_RUNNING",
            )
        finally:
            released.set()

    def test_a_long_tick_runs_as_a_job_and_names_its_batch(
        self, engine, store, monkeypatch
    ):
        from cuepoint.services import batch_service

        monkeypatch.setattr(batch_service, "BATCH_JOB_THRESHOLD", 1)
        ids = add_tracks(track("TickJobA"), track("TickJobB"), track("TickJobC"))
        for number, track_id in enumerate(ids):
            attempt(track_id, candidate(420 + number, score=99.0))
        run = self.review_run(ids)

        started = ok(
            post(
                engine,
                "/api/v1/clean/match/ticks",
                {"ticked": False, "scope": {"job_id": run}},
            ),
            202,
        )

        job = finished(store, started["job_id"])
        assert job.state == JobState.SUCCEEDED, job.error
        assert job.result["changed"] == 3
        assert job.result["batch_id"] == started["batch_id"]
        ok(
            post(
                engine,
                "/api/v1/library/revert/batch",
                {"batch_id": started["batch_id"]},
            )
        )

    def test_a_decision_a_newer_search_disagrees_with_is_check_and_marked(self, engine):
        [one] = add_tracks(track("TickDisputed"))
        attempt(one, candidate(430, score=99.0, title="First"))
        resolve("IMatchStateService").accept(
            one, resolve("IMatchRepository").get_match(one).candidate_id
        )
        attempt(one, candidate(431, score=99.0, title="Another"))
        run = self.review_run([one])

        row = ok(get(engine, "/api/v1/clean/match/review", job_id=run))["tracks"][0]

        assert (row["status"], row["disputed"], row["ticked"]) == (
            "to_check",
            True,
            True,
        )


@pytest.mark.unit
class TestHealth:
    def test_every_count_equals_the_librarys_count_of_its_rules(self, engine, troubled):
        report = ok(get(engine, "/api/v1/clean/health"))

        assert report["track_count"] == len(troubled)
        assert [count["id"] for count in report["counts"]] == [
            health.id for health in HEALTH_RULES
        ]
        for count in report["counts"]:
            assert count["count"] > 0, count
            assert browse_total(engine, count["rules"]) == count["count"], count

    def test_each_count_finds_the_track_it_is_about(self, engine, troubled):
        counts = {c["id"]: c for c in ok(get(engine, "/api/v1/clean/health"))["counts"]}
        expected = {
            "missing_files": {troubled["missing"], troubled["unreadable"]},
            "duplicates": {troubled["dup_a"], troubled["dup_b"]},
            "needs_review": {troubled["review"]},
            "disputed": {troubled["disputed"]},
            "missing_key": {troubled["missing"], troubled["rekordbox_only"]},
            "missing_bpm": {troubled["missing"]},
            "missing_genre": {troubled["missing"]},
            "no_artwork": {troubled["no_art"]},
        }
        for health_id, track_ids in expected.items():
            assert set(browse_ids(engine, counts[health_id]["rules"])) == track_ids, (
                health_id
            )
        assert troubled["accepted"] not in browse_ids(
            engine, counts["not_matched"]["rules"]
        )

    def test_the_key_count_is_beatports_and_says_so(self, engine, troubled):
        counts = {c["id"]: c for c in ok(get(engine, "/api/v1/clean/health"))["counts"]}
        assert counts["missing_key"]["label"] == "No Beatport key"
        # Rekordbox's own key does not keep a track out of it (DEC-201).
        assert troubled["rekordbox_only"] in browse_ids(
            engine, counts["missing_key"]["rules"]
        )

    def test_a_key_edited_in_is_no_longer_missing(self, engine, troubled):
        before = {
            c["id"]: c["count"]
            for c in ok(get(engine, "/api/v1/clean/health"))["counts"]
        }
        ok(
            post(
                engine,
                f"/api/v1/library/tracks/{troubled['missing']}/overrides",
                {"key": "8A"},
            )
        )
        after = {
            c["id"]: c["count"]
            for c in ok(get(engine, "/api/v1/clean/health"))["counts"]
        }
        assert after["missing_key"] == before["missing_key"] - 1
        assert after["missing_bpm"] == before["missing_bpm"]

    def test_the_shape(self, engine, troubled):
        report = ok(get(engine, "/api/v1/clean/health"))
        assert set(report) == {
            "track_count",
            "counts",
            "detections",
            "unavailable_roots",
        }
        assert set(report["counts"][0]) == {"id", "label", "count", "rules"}
        assert report["counts"][0]["rules"]["match"] == "all"
        assert [d["id"] for d in report["detections"]] == [
            "files",
            "duplicates",
            "artwork",
            "waveforms",
        ]

    def test_an_empty_library_counts_nothing(self, engine):
        report = ok(get(engine, "/api/v1/clean/health"))
        assert report["track_count"] == 0
        assert {count["count"] for count in report["counts"]} == {0}
        assert report["unavailable_roots"] == []
        assert [d["last_run_at"] for d in report["detections"]] == [None] * 4

    def test_each_detection_says_when_it_last_ran(self, engine, store):
        ids = add_tracks(track("Checked"), track("Also checked"))
        before = {
            d["id"]: d for d in ok(get(engine, "/api/v1/clean/health"))["detections"]
        }
        assert before["files"]["last_run_at"] is None

        started = ok(
            post(
                engine, "/api/v1/clean/files/check", {"selection": ids_selection(*ids)}
            ),
            202,
        )
        finished(store, started["job_id"])
        scanned = ok(post(engine, "/api/v1/clean/duplicates/scan", {}), 202)
        finished(store, scanned["job_id"])

        after = {
            d["id"]: d for d in ok(get(engine, "/api/v1/clean/health"))["detections"]
        }
        feed = resolve("IActivityRepository")
        [checked] = feed.recent_events(limit=1, event_type="clean.files.checked")
        [looked] = feed.recent_events(limit=1, event_type="clean.duplicates.scanned")
        assert (after["files"]["last_run_at"], after["files"]["last_summary"]) == (
            checked.created_at,
            checked.summary,
        )
        assert after["duplicates"]["last_run_at"] == looked.created_at
        assert after["artwork"]["last_run_at"] is None
        assert after["files"]["job_type"] == "file_check"

    def test_a_disconnected_drive_is_one_line_per_root(self, engine):
        on_e = add_tracks(
            track("E1", file_path="E:\\Music\\a.mp3"),
            track("E2", file_path="E:\\Music\\Deeper\\b.mp3"),
        )
        [moved] = add_tracks(track("Moved", file_path="D:\\Music\\c.mp3"))
        record_files(
            *(
                TrackFileStatus(
                    track_id,
                    FILE_MISSING,
                    path,
                    NOW,
                    reason="root_unavailable",
                )
                for track_id, path in zip(
                    on_e, ["E:\\Music\\a.mp3", "E:\\Music\\Deeper\\b.mp3"]
                )
            ),
            # Found on a missing drive at a path the track no longer has.
            TrackFileStatus(
                moved, FILE_MISSING, "F:\\Old\\c.mp3", NOW, reason="root_unavailable"
            ),
        )

        report = ok(get(engine, "/api/v1/clean/health"))

        assert report["unavailable_roots"] == [
            {
                "root": "E:\\",
                "tracks": 2,
                "summary": "2 tracks on E:\\, and the drive is not connected",
            }
        ]


@pytest.mark.unit
class TestRowsSayWhatTheirFiltersFind:
    @pytest.mark.parametrize(
        "field, values",
        [
            ("match_state", ["not_matched", "needs_review", "accepted"]),
            ("file_status", ["missing", "unreadable", "present", "not_checked"]),
            ("artwork", ["none", "unknown"]),
        ],
    )
    def test_a_rows_value_is_the_one_its_filter_selects(
        self, engine, troubled, field, values
    ):
        rows = ok(get(engine, "/api/v1/library/search", mode="browse", limit=100))[
            "tracks"
        ]
        for value in values:
            marked = {row["id"] for row in rows if row[field] == value}
            assert marked, (field, value)
            assert set(browse_ids(engine, rule(field, "is", value))) == marked, (
                field,
                value,
            )

    def test_the_dispute_flag(self, engine, troubled):
        rows = ok(get(engine, "/api/v1/library/search", mode="browse", limit=100))[
            "tracks"
        ]
        marked = {row["id"] for row in rows if row["match_disputed"] is True}
        assert marked == {troubled["disputed"]}
        assert set(browse_ids(engine, rule("match_disputed", "is", True))) == marked
        assert all(isinstance(row["match_disputed"], bool) for row in rows)

    def test_global_search_and_the_inspector_carry_them_too(self, engine, troubled):
        found = ok(get(engine, "/api/v1/library/search", q="Review"))["tracks"]
        assert found[0]["match_state"] == "needs_review"
        detail = ok(get(engine, f"/api/v1/library/tracks/{troubled['missing']}"))[
            "track"
        ]
        assert detail["file_status"] == "missing"
        assert detail["match_disputed"] is False


# ------------------------------------------------------------------- export


@pytest.mark.unit
class TestExportingAReviewList:
    def body(self, path: Path, ids: List[int], **extra: Any) -> Dict[str, Any]:
        return {
            "selection": ids_selection(*ids),
            "format": "csv",
            "file_path": str(path),
            **extra,
        }

    def test_a_csv_of_states_and_decided_candidates(self, engine, troubled, tmp_path):
        target = tmp_path / "review.csv"
        ids = [troubled["accepted"], troubled["review"], troubled["missing"]]

        payload = ok(post(engine, "/api/v1/clean/export", self.body(target, ids)))

        assert payload["count"] == 3
        assert payload["format"] == "csv"
        assert payload["columns"] == list(REVIEW_COLUMNS)
        with open(target, newline="", encoding="utf-8-sig") as handle:
            header = next(csv.reader(handle))
        # A public shape, spelled out: a column may be added at the end, and a
        # rename or a reordering has to fail here rather than in a spreadsheet.
        assert header == [
            "track_id",
            "artist",
            "title",
            "remixer",
            "album",
            "key",
            "bpm",
            "genre",
            "label",
            "year",
            "file_path",
            "match_state",
            "match_decided_by",
            "match_disputed",
            "match_score",
            "match_decided_at",
            "candidate_beatport_track_id",
            "candidate_url",
            "candidate_title",
            "candidate_artists",
            "candidate_remixers",
            "candidate_label",
            "candidate_genre",
            "candidate_key",
            "candidate_bpm",
            "candidate_release_name",
            "candidate_release_date",
            "candidate_release_year",
        ]
        with open(target, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
        assert [int(row["track_id"]) for row in rows] == ids
        assert rows[0]["match_state"] == "accepted"
        assert rows[0]["match_disputed"] == "false"
        assert rows[0]["match_decided_by"] == "auto"
        assert rows[0]["candidate_url"].endswith("/30")
        assert rows[1]["match_state"] == "needs_review"
        assert rows[2]["match_state"] == "not_matched"
        assert rows[2]["candidate_url"] == ""

    @pytest.mark.parametrize(
        "file_format, suffix",
        [("json", ".json"), ("excel", ".xlsx"), ("xlsx", ".xlsx")],
    )
    def test_json_and_excel(self, engine, troubled, tmp_path, file_format, suffix):
        target = tmp_path / f"review{suffix}"
        payload = ok(
            post(
                engine,
                "/api/v1/clean/export",
                self.body(target, [troubled["accepted"]], format=file_format),
            )
        )
        assert payload["count"] == 1
        assert target.stat().st_size > 0

    def test_an_existing_file_is_replaced_only_when_asked(
        self, engine, troubled, tmp_path
    ):
        target = tmp_path / "review.csv"
        target.write_text("mine", encoding="utf-8")
        body = self.body(target, [troubled["accepted"]])

        error = refused(
            post(engine, "/api/v1/clean/export", body), 409, "EXPORT_FILE_EXISTS"
        )
        assert error["file_path"] == str(target)
        assert target.read_text(encoding="utf-8") == "mine"

        ok(post(engine, "/api/v1/clean/export", {**body, "overwrite": True}))
        assert target.read_text(encoding="utf-8-sig").startswith("track_id,")

    @pytest.mark.parametrize(
        "change, word",
        [
            ({"file_path": "review.csv"}, "absolute"),
            ({"format": "json"}, ".json"),
            ({"format": "pdf"}, "format"),
            ({"overwrite": "yes"}, "overwrite"),
            ({"selection": {"track_ids": []}}, ""),
        ],
    )
    def test_an_export_that_cannot_be_honoured(
        self, engine, troubled, tmp_path, change, word
    ):
        body = {**self.body(tmp_path / "review.csv", [troubled["accepted"]]), **change}
        refused(
            post(engine, "/api/v1/clean/export", body), 400, "INVALID_REQUEST", word
        )
        assert not (tmp_path / "review.csv").exists()


# -------------------------------------------------- correct (C14, DEC-068)


def proposed_track(name: str, **fields: Any) -> Tuple[int, int]:
    """A track whose match waits for review: ``(track id, candidate id)``."""
    [track_id] = add_tracks(track(name, genre="Deep House", bpm=120.0, key="8A"))
    values: Dict[str, Any] = {
        "genre": "Techno",
        "key": "A min",
        "bpm": "124",
        "label": "Drumcode",
        "score": 80.0,
    }
    values.update(fields)
    attempt(track_id, candidate(abs(hash(name)) % 100000, **values), candidate(7))
    state = resolve("IMatchRepository").get_match(track_id)
    assert state is not None and state.state == "needs_review"
    return track_id, int(state.candidate_id or 0)


@pytest.mark.unit
class TestCorrectingOneTrack:
    def test_it_accepts_applies_and_answers_the_row_with_one_batch(self, engine):
        track_id, candidate_id = proposed_track("Corrected")

        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {
                    "track_id": track_id,
                    "candidate_id": candidate_id,
                    "fields": ["genre", "bpm"],
                },
            )
        )

        assert payload["match"]["state"] == "accepted"
        assert payload["match"]["decided_by"] == "user"
        assert payload["match"]["candidate_id"] == candidate_id
        assert payload["applied"] == ["genre", "bpm"]
        assert payload["skipped"] == [] and payload["unchanged"] == []
        assert payload["key"] is None
        assert payload["batch_id"]
        row = payload["track"]
        assert row["id"] == track_id
        assert (row["effective_genre"], row["effective_bpm"]) == ("Techno", 124.0)
        assert row["effective_label"] is None
        assert sorted(row["overridden"]) == ["bpm", "genre"]
        assert row["match_state"] == "accepted"

    def test_a_correct_that_changes_nothing_has_no_batch_to_undo(self, engine):
        track_id, candidate_id = proposed_track("TwiceOver")
        body = {"track_id": track_id, "candidate_id": candidate_id, "fields": ["bpm"]}
        first = ok(post(engine, "/api/v1/clean/correct", body))
        assert first["changed"] is True and first["batch_id"]

        again = ok(post(engine, "/api/v1/clean/correct", body))

        assert again["changed"] is False
        assert again["batch_id"] is None
        assert again["unchanged"] == ["bpm"]

    def test_no_fields_is_only_an_accept(self, engine):
        track_id, candidate_id = proposed_track("JustAccept")

        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {"track_id": track_id, "candidate_id": candidate_id, "fields": []},
            )
        )

        assert payload["match"]["state"] == "accepted"
        assert payload["applied"] == []
        assert payload["track"]["overridden"] == []

    def test_a_field_with_no_value_is_skipped_and_named(self, engine):
        track_id, candidate_id = proposed_track("Skips", label=None)

        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {
                    "track_id": track_id,
                    "candidate_id": candidate_id,
                    "fields": ["label", "genre"],
                },
            )
        )

        assert payload["skipped"] == ["label"]
        assert payload["applied"] == ["genre"]

    def test_replace_key_clears_the_persons_own_key(self, engine):
        track_id, candidate_id = proposed_track("KeyMine")
        ok(post(engine, f"/api/v1/library/tracks/{track_id}/overrides", {"key": "5A"}))

        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {
                    "track_id": track_id,
                    "candidate_id": candidate_id,
                    "fields": [],
                    "replace_key": True,
                },
            )
        )

        assert payload["key"] == "replaced"
        assert payload["track"]["key_source"] == "beatport"
        assert payload["track"]["effective_key"] == "8A"

    def test_undo_is_reverting_the_batch(self, engine):
        track_id, candidate_id = proposed_track("Undone")
        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {
                    "track_id": track_id,
                    "candidate_id": candidate_id,
                    "fields": ["genre"],
                },
            )
        )

        ok(
            post(
                engine,
                "/api/v1/library/revert/batch",
                {"batch_id": payload["batch_id"]},
            )
        )

        states = ok(get(engine, f"/api/v1/library/tracks/{track_id}/matches"))["state"]
        assert states["state"] == "needs_review"
        metadata = resolve("IMetadataService").get(track_id)
        assert metadata is None or metadata.genre is None

    def test_another_tracks_candidate(self, engine):
        track_id, _ = proposed_track("Mine")
        _, theirs = proposed_track("Theirs")
        refused(
            post(
                engine,
                "/api/v1/clean/correct",
                {"track_id": track_id, "candidate_id": theirs, "fields": []},
            ),
            400,
            "INVALID_REQUEST",
        )

    def test_an_unknown_track_and_an_unknown_candidate(self, engine):
        track_id, candidate_id = proposed_track("Known")
        refused(
            post(
                engine,
                "/api/v1/clean/correct",
                {"track_id": 999999, "candidate_id": candidate_id, "fields": []},
            ),
            404,
            "TRACK_NOT_FOUND",
        )
        refused(
            post(
                engine,
                "/api/v1/clean/correct",
                {"track_id": track_id, "candidate_id": 999999, "fields": []},
            ),
            404,
            "CANDIDATE_NOT_FOUND",
        )

    @pytest.mark.parametrize(
        "extra, word",
        [
            ({"fields": None}, "fields"),
            ({"fields": "genre"}, "fields"),
            ({"fields": [1]}, "fields"),
            ({"fields": ["colour"]}, "colour"),
            ({"fields": ["key"]}, "replace_key"),
            ({"fields": [], "replace_key": "yes"}, "replace_key"),
            ({"fields": [], "surprise": 1}, "surprise"),
        ],
    )
    def test_a_body_that_cannot_be_honoured(self, engine, extra, word):
        track_id, candidate_id = proposed_track(f"Bad{word}{extra}")
        body: Dict[str, Any] = {"track_id": track_id, "candidate_id": candidate_id}
        body.update(extra)
        refused(
            post(engine, "/api/v1/clean/correct", body), 400, "INVALID_REQUEST", word
        )

    def test_a_single_track_needs_its_candidate(self, engine):
        track_id, _ = proposed_track("NoCandidate")
        refused(
            post(engine, "/api/v1/clean/correct", {"track_id": track_id, "fields": []}),
            400,
            "INVALID_REQUEST",
            "candidate_id",
        )

    def test_a_track_and_a_selection_together_or_neither(self, engine):
        track_id, candidate_id = proposed_track("Both")
        refused(
            post(
                engine,
                "/api/v1/clean/correct",
                {
                    "track_id": track_id,
                    "candidate_id": candidate_id,
                    "fields": [],
                    "selection": ids_selection(track_id),
                },
            ),
            400,
            "INVALID_REQUEST",
        )
        refused(
            post(engine, "/api/v1/clean/correct", {"fields": []}),
            400,
            "INVALID_REQUEST",
        )

    def test_the_token_is_required(self, engine):
        status, _ = call(engine, "POST", "/api/v1/clean/correct", {}, token=None)
        assert status == 401


@pytest.mark.unit
class TestCorrectingASelection:
    def test_each_track_takes_what_it_proposes_inline(self, engine):
        first, _ = proposed_track("Sel1")
        second, _ = proposed_track("Sel2")

        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {"selection": ids_selection(first, second), "fields": ["genre"]},
            )
        )

        assert payload["applied"]["operation"] == "correct_match"
        assert payload["applied"]["changed"] == 2
        for track_id in (first, second):
            assert resolve("IMetadataService").get(track_id).genre == "Techno"
            state = resolve("IMatchRepository").get_match(track_id)
            assert state.state == "accepted"

    def test_above_the_threshold_it_is_a_job(self, engine, store, monkeypatch):
        monkeypatch.setattr(batch_jobs, "BATCH_JOB_THRESHOLD", 1)
        first, _ = proposed_track("Job1")
        second, _ = proposed_track("Job2")

        payload = ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {"selection": ids_selection(first, second), "fields": []},
            ),
            202,
        )

        job = finished(store, payload["job_id"])
        assert job.state == JobState.SUCCEEDED
        assert job.result["changed"] == 2

    def test_a_selection_names_no_candidate(self, engine):
        first, _ = proposed_track("SelNamed")
        refused(
            post(
                engine,
                "/api/v1/clean/correct",
                {"selection": ids_selection(first), "fields": [], "candidate_id": 1},
            ),
            400,
            "INVALID_REQUEST",
            "candidate_id",
        )

    def test_fields_are_validated_before_any_track_is_touched(self, engine):
        first, _ = proposed_track("SelBad")
        refused(
            post(
                engine,
                "/api/v1/clean/correct",
                {"selection": ids_selection(first), "fields": ["colour"]},
            ),
            400,
            "INVALID_REQUEST",
            "colour",
        )
        states = ok(get(engine, f"/api/v1/library/tracks/{first}/matches"))["state"]
        assert states["state"] == "needs_review"


# ----------------------------------------- past searches (C14, DEC-065)


@pytest.mark.unit
class TestPastSearches:
    def plan(self, ids: List[int], job_id: str, label: Optional[str] = None) -> str:
        resolve("IMatchJobRepository").create(
            job_id,
            ids,
            rematch=False,
            selected=len(ids),
            created_at=NOW,
            label=label,
        )
        return job_id

    def test_the_shape_of_a_run(self, engine):
        ids = add_tracks(track("A"), track("B"), track("C"))
        job_id = self.plan(ids, "run-1", 'Playlist "all"')
        resolve("IMatchJobRepository").mark_done(job_id, 0)
        resolve("IMatchJobRepository").mark_done(job_id, 1)

        payload = ok(get(engine, "/api/v1/clean/match/jobs"))

        assert payload["total"] == 1
        assert payload["jobs"] == [
            {
                "job_id": "run-1",
                "created_at": NOW,
                "label": 'Playlist "all"',
                "rematch": False,
                "selected": 3,
                "excluded": 0,
                "planned": 3,
                "done": 2,
                "found": 0,
                "waiting": 0,
                "not_found": 2,
                "rejected": 0,
                "disputed": 0,
                "status": "stopped",
                "finished_at": None,
                "search_failed": 0,
                "latest_job_id": "run-1",
                "resume_job_id": "run-1",
                "stop_reason": None,
            }
        ]

    def test_it_is_searched_and_paged(self, engine):
        ids = add_tracks(track("Pg"))
        for number in range(3):
            self.plan(ids, f"run-{number}", f"Label {number}")

        page = ok(get(engine, "/api/v1/clean/match/jobs", limit=2, offset=1))
        found = ok(get(engine, "/api/v1/clean/match/jobs", q="label 1"))

        assert page["total"] == 3
        assert [job["job_id"] for job in page["jobs"]] == ["run-1", "run-0"]
        assert [job["job_id"] for job in found["jobs"]] == ["run-1"]

    @pytest.mark.parametrize(
        "params", [{"limit": "x"}, {"limit": 0}, {"limit": 1000}, {"offset": -1}]
    )
    def test_a_page_that_cannot_be_honoured(self, engine, params):
        refused(
            get(engine, "/api/v1/clean/match/jobs", **params), 400, "INVALID_REQUEST"
        )

    def test_the_resumable_list_keeps_its_shape(self, engine):
        ids = add_tracks(track("Same"), track("Shape"))
        self.plan(ids, "run-r", "Named")

        listed = ok(get(engine, "/api/v1/clean/match/resumable"))

        assert set(listed["jobs"][0]) == {
            "job_id",
            "remaining",
            "planned",
            "selected",
            "excluded",
            "rematch",
            "created_at",
            "resumed_from",
        }

    def test_a_match_started_with_a_label_stores_it(self, engine, store, monkeypatch):
        def write_the_plan(job: Job, jobs: JobStore, prepare: Any) -> None:
            prepare(resolve("IMatchService"))
            jobs.finish(job, state=JobState.SUCCEEDED, result={})

        monkeypatch.setattr(match_jobs, "run_match_job", write_the_plan)
        ids = add_tracks(track("Lab1"), track("Lab2"))

        payload = ok(
            post(
                engine,
                "/api/v1/clean/match",
                {"selection": ids_selection(*ids), "label": "  Whole library  "},
            ),
            202,
        )
        finished(store, payload["job_id"])

        listed = ok(get(engine, "/api/v1/clean/match/jobs"))["jobs"]
        assert [job["label"] for job in listed] == ["Whole library"]

    @pytest.mark.parametrize("label", [7, "", "x" * 201])
    def test_a_label_that_cannot_be_kept(self, engine, label):
        ids = add_tracks(track(f"BadLab{len(str(label))}"))
        refused(
            post(
                engine,
                "/api/v1/clean/match",
                {"selection": ids_selection(*ids), "label": label},
            ),
            400,
            "INVALID_REQUEST",
            "label",
        )


@pytest.mark.unit
class TestDeletingPastSearches:
    """Forgetting a run removes its record, never a track's match (I3)."""

    URL = "/api/v1/clean/match/jobs/delete"

    def plan(self, ids: List[int], job_id: str) -> str:
        resolve("IMatchJobRepository").create(
            job_id, ids, rematch=False, selected=len(ids), created_at=NOW
        )
        return job_id

    def listed(self, engine) -> List[str]:
        return [
            j["job_id"] for j in ok(get(engine, "/api/v1/clean/match/jobs"))["jobs"]
        ]

    def test_the_runs_named_go_and_the_count_comes_back(self, engine):
        ids = add_tracks(track("DelA"), track("DelB"))
        for name in ("del-1", "del-2", "del-3"):
            self.plan(ids, name)

        assert ok(post(engine, self.URL, {"job_ids": ["del-1", "del-3", "nope"]})) == {
            "deleted": 2
        }

        assert self.listed(engine) == ["del-2"]

    def test_what_a_track_was_matched_to_stays(self, engine):
        [one] = add_tracks(track("DelKeep"))
        attempt(one, candidate(610, score=99.0))
        self.plan([one], "del-keep")
        before = resolve("IMatchRepository").get_match(one)

        ok(post(engine, self.URL, {"job_ids": ["del-keep"]}))

        assert self.listed(engine) == []
        assert resolve("IMatchRepository").get_match(one) == before
        assert resolve("IMatchRepository").latest_attempt(one) is not None

    @pytest.mark.parametrize(
        "body",
        [
            {},
            {"job_ids": []},
            {"job_ids": "run-1"},
            {"job_ids": [7]},
            {"job_ids": [""]},
            {"job_ids": [f"run-{n}" for n in range(201)]},
            {"job_ids": ["run-1"], "extra": 1},
        ],
    )
    def test_a_list_that_cannot_be_honoured(self, engine, body):
        refused(post(engine, self.URL, body), 400, "INVALID_REQUEST")

    def test_the_most_it_takes_is_two_hundred(self, engine):
        ok(post(engine, self.URL, {"job_ids": [f"none-{n}" for n in range(200)]}))

    def test_a_running_run_is_refused_and_nothing_goes(self, engine):
        from cuepoint.persistence.job_repository import JobRecord

        ids = add_tracks(track("DelBusy"))
        self.plan(ids, "del-done")
        self.plan(ids, "del-busy")
        resolve("IJobRepository").save(
            JobRecord(
                id="del-busy",
                type="clean_match",
                state="running",
                demo=False,
                progress=None,
                error=None,
                created_at=NOW,
                updated_at=NOW,
            )
        )

        error = refused(
            post(engine, self.URL, {"job_ids": ["del-done", "del-busy"]}),
            409,
            "MATCH_RUNNING",
        )

        assert error["job_id"] == "del-busy"
        assert sorted(self.listed(engine)) == ["del-busy", "del-done"]

    def test_a_run_a_queued_resume_will_take_over_is_refused(self, engine, store):
        """The resume's plan row is written only when it starts: until then the run is its."""
        ids = add_tracks(track("DelQueued"), track("DelQueued2"))
        self.plan(ids, "del-a")
        resolve("IMatchJobRepository").mark_done("del-a", 0)
        released = hold(store, "clean_match")
        try:
            queued = ok(
                post(engine, "/api/v1/clean/match/resume", {"job_id": "del-a"}), 202
            )
            assert queued["job_id"] != "del-a"

            error = refused(
                post(engine, self.URL, {"job_ids": ["del-a"]}), 409, "MATCH_RUNNING"
            )

            assert error["job_id"] == queued["job_id"]
            assert self.listed(engine) == ["del-a"]
        finally:
            released.set()

    def test_a_run_a_queued_match_again_selects_is_refused(self, engine, store):
        ids = add_tracks(track("DelAgain"))
        self.plan(ids, "del-b")
        released = hold(store, "clean_match")
        try:
            rule = {"field": "match_run", "operator": "is", "value": "del-b"}
            ok(
                post(
                    engine,
                    "/api/v1/clean/match",
                    {
                        "selection": {
                            "query": {"filters": {"match": "all", "rules": [rule]}}
                        },
                        "rematch": True,
                    },
                ),
                202,
            )

            refused(
                post(engine, self.URL, {"job_ids": ["del-b"]}), 409, "MATCH_RUNNING"
            )

            assert self.listed(engine) == ["del-b"]
        finally:
            released.set()

    def test_it_needs_the_token(self, engine):
        refused(
            call(engine, "POST", self.URL, {"job_ids": ["x"]}, token=None),
            401,
            "UNAUTHORIZED",
        )


# ------------------------------ the review of one run (the Review tab)


def failed_attempt(track_id: int, message: str = "Beatport could not be reached"):
    """An attempt the matcher could not finish: an error, never a no-match."""
    result = TrackResult(
        playlist_index=1,
        title="A Title",
        artist="An Artist",
        matched=False,
        error=message,
    )
    return resolve("IMatchRepository").add_attempt(track_id, "job", result, QUESTION)


@pytest.mark.unit
class TestMatchReview:
    """Every track of a run with where it stands and whether it is ticked, for one table."""

    def run_of(self, ids: List[int], job_id: str = "review-run") -> str:
        resolve("IMatchJobRepository").create(
            job_id,
            ids,
            rematch=False,
            selected=len(ids),
            created_at=NOW,
            label="hJ",
        )
        for position in range(len(ids)):
            resolve("IMatchJobRepository").mark_done(job_id, position)
        return job_id

    def five_ways(self) -> Tuple[str, Dict[str, int]]:
        """One run holding a track in each place a track can be, and one the guards refused."""
        ids = add_tracks(
            track("Sure", title="Sure Thing", bpm=124.0),
            track("Check", title="Physical", bpm=120.0, key="8A"),
            track("Nothing"),
            track("Broken"),
            track("Guarded"),
        )
        sure, check, nothing, broken, guarded = ids
        attempt(sure, candidate(1, score=99.0, title="Sure Thing", bpm="124"))
        attempt(
            check,
            candidate(
                2,
                score=80.0,
                title="Physical (Extended Mix)",
                bpm="126",
                key="A min",
            ),
        )
        attempt(nothing, winner=None)
        failed_attempt(broken)
        attempt(guarded, candidate(3, score=80.0, guard_ok=False))
        return self.run_of(ids), dict(
            sure=sure, check=check, nothing=nothing, broken=broken, guarded=guarded
        )

    def review(self, engine, job_id: str, **params: Any) -> Dict[str, Any]:
        return ok(get(engine, "/api/v1/clean/match/review", job_id=job_id, **params))

    def row(self, engine, job_id: str, track_id: int) -> Dict[str, Any]:
        rows = self.review(engine, job_id)["tracks"]
        return next(entry for entry in rows if entry["track_id"] == track_id)

    def tick(self, engine, ticked: bool, **body: Any) -> Dict[str, Any]:
        return ok(post(engine, "/api/v1/clean/match/ticks", {"ticked": ticked, **body}))

    def test_every_track_says_where_it_stands_and_whether_it_is_ticked(self, engine):
        job_id, ids = self.five_ways()

        payload = self.review(engine, job_id)

        by_track = {row["track_id"]: row for row in payload["tracks"]}
        assert {
            name: (by_track[track_id]["status"], by_track[track_id]["ticked"])
            for name, track_id in ids.items()
        } == {
            "sure": ("matched", True),
            # A proposal is ticked while its guards passed, and not when they did not.
            "check": ("to_check", True),
            "nothing": ("not_found", False),
            "broken": ("search_failed", False),
            "guarded": ("to_check", False),
        }
        assert payload["counts"] == {
            "matched": 1,
            "to_check": 2,
            "not_found": 1,
            "search_failed": 1,
        }
        assert payload["ticked"] == 2
        assert payload["total"] == 5
        assert payload["job_id"] == job_id

    def test_a_track_to_check_names_its_match_and_what_differs(self, engine):
        job_id, ids = self.five_ways()

        row = self.row(engine, job_id, ids["check"])

        assert row["candidate"]["title"] == "Physical (Extended Mix)"
        assert row["candidate"]["id"] > 0
        assert row["candidate"]["mix"] == "Extended Mix"
        assert row["tickable"] is True
        assert "bpm" in row["differing"]
        assert "key" not in row["differing"]  # 8A is A minor

    def test_a_track_nothing_was_found_for_has_no_match_and_cannot_be_ticked(
        self, engine
    ):
        job_id, ids = self.five_ways()

        nothing = self.row(engine, job_id, ids["nothing"])

        assert nothing["candidate"] is None
        assert nothing["differing"] == []
        assert nothing["tickable"] is False

    def test_a_row_is_a_plain_shape(self, engine):
        job_id, _ = self.five_ways()

        row = self.review(engine, job_id)["tracks"][0]

        assert set(row) == {
            "track_id",
            "title",
            "artist",
            "status",
            "ticked",
            "disputed",
            "tickable",
            "cursor",
            "candidate",
            "differing",
            "key",
            "key_source",
            "genre",
        }

    def test_a_row_carries_the_key_and_genre_the_track_had_before_the_match(
        self, engine
    ):
        ids = add_tracks(
            track("Both", genre="Techno"),
            track("Neither"),
            track("Corrected", genre="House"),
            track("InFile", key="Am"),
        )
        for number, track_id in enumerate(ids):
            attempt(
                track_id,
                candidate(300 + number, score=80.0, key="A min", genre="Deep House"),
            )
        resolve("IMetadataService").set_override(ids[2], "key", "5A")
        resolve("IMetadataService").set_override(ids[2], "genre", "Minimal")
        job_id = self.run_of(ids, "before-run")

        rows = {row["track_id"]: row for row in self.review(engine, job_id)["tracks"]}

        # The key is Camelot and is the one before the match, never the match's own.
        assert rows[ids[0]]["key"] is None
        assert rows[ids[0]]["key_source"] is None
        assert rows[ids[0]]["genre"] == "Techno"
        # The file's own key counts as the key it had, until a match or a correction says otherwise.
        assert (rows[ids[3]]["key"], rows[ids[3]]["key_source"]) == ("8A", "file")
        assert (rows[ids[1]]["key"], rows[ids[1]]["genre"]) == (None, None)
        assert (rows[ids[2]]["key"], rows[ids[2]]["genre"]) == ("5A", "Minimal")
        # A correction beats Beatport, so the review shows it as the key, not as a change.
        assert rows[ids[2]]["key_source"] == "yours"

    def test_the_match_names_its_key_in_camelot_beside_the_old_one(self, engine):
        job_id, ids = self.five_ways()

        row = self.row(engine, job_id, ids["check"])

        assert row["candidate"]["key_camelot"] == "8A"
        assert self.row(engine, job_id, ids["sure"])["candidate"]["key_camelot"] is None

    def test_a_row_nothing_was_found_for_still_says_its_key_and_genre(self, engine):
        [track_id] = add_tracks(track("Quiet", genre="Techno"))
        attempt(track_id, winner=None)
        resolve("IMetadataService").set_override(track_id, "key", "Am")
        job_id = self.run_of([track_id], "quiet-run")

        row = self.review(engine, job_id)["tracks"][0]

        assert (row["key"], row["genre"]) == ("8A", "Techno")

    def scored(self, scores: List[Optional[float]], job_id: str) -> List[int]:
        ids = add_tracks(*[track(f"Scored{n}") for n in range(len(scores))])
        for number, (track_id, score) in enumerate(zip(ids, scores)):
            if score is None:
                attempt(track_id, winner=None)
            else:
                attempt(track_id, candidate(400 + number, score=score))
        self.run_of(ids, job_id)
        return ids

    def test_score_order_lists_the_lowest_match_first_and_no_match_last(self, engine):
        ids = self.scored([90.0, None, 70.0, 80.0, 70.0], "score-run")

        listed = self.review(engine, "score-run", order="score")["tracks"]
        planned = self.review(engine, "score-run")["tracks"]

        # Ties keep the list order; the track with no match comes last.
        assert [row["track_id"] for row in listed] == [
            ids[2],
            ids[4],
            ids[3],
            ids[0],
            ids[1],
        ]
        assert [row["track_id"] for row in planned] == ids
        assert self.review(engine, "score-run", order="list")["tracks"] == planned

    def test_score_order_pages_read_on_skip_and_repeat_nothing(self, engine):
        ids = self.scored([90.0, None, 70.0, 80.0, 70.0, 95.0, None], "score-pages")
        whole = [
            row["track_id"]
            for row in self.review(engine, "score-pages", order="score")["tracks"]
        ]

        seen: List[int] = []
        after = None
        while True:
            extra = {} if after is None else {"after": after}
            page = self.review(engine, "score-pages", order="score", limit=2, **extra)[
                "tracks"
            ]
            if not page:
                break
            seen += [row["track_id"] for row in page]
            after = page[-1]["cursor"]
            # Unticking between pages moves nothing.
            self.tick(engine, False, track_ids=[row["track_id"] for row in page[:1]])

        assert seen == whole
        assert sorted(seen) == sorted(ids)

    def test_an_order_that_is_not_one_is_refused(self, engine):
        job_id, _ = self.five_ways()
        refused(
            get(engine, "/api/v1/clean/match/review", job_id=job_id, order="name"),
            400,
            "INVALID_REQUEST",
            "order",
        )

    def test_a_list_cursor_is_not_a_score_cursor(self, engine):
        ids = self.scored([90.0, 70.0], "mixed-cursor")
        listed = self.review(engine, "mixed-cursor")["tracks"]
        refused(
            get(
                engine,
                "/api/v1/clean/match/review",
                job_id="mixed-cursor",
                order="score",
                after=listed[0]["cursor"],
            ),
            400,
            "INVALID_REQUEST",
            "cursor",
        )
        assert ids

    def test_unticking_a_match_keeps_its_status_and_its_candidate(self, engine):
        job_id, ids = self.five_ways()

        answer = self.tick(engine, False, track_ids=[ids["sure"]])

        assert (answer["changed"], answer["skipped"]) == (1, 0)
        row = self.row(engine, job_id, ids["sure"])
        # The refused match is still the one shown, struck through by the table.
        assert (row["status"], row["ticked"]) == ("matched", False)
        assert row["candidate"]["title"] == "Sure Thing"
        state = resolve("IMatchRepository").get_match(ids["sure"])
        assert (state.state, state.decided_by) == ("rejected", "user")
        assert self.review(engine, job_id)["ticked"] == 1

    def test_ticking_it_again_accepts_the_same_candidate(self, engine):
        job_id, ids = self.five_ways()
        before = self.row(engine, job_id, ids["sure"])["candidate"]["id"]
        self.tick(engine, False, track_ids=[ids["sure"]])

        self.tick(engine, True, track_ids=[ids["sure"]])

        row = self.row(engine, job_id, ids["sure"])
        assert (row["status"], row["ticked"]) == ("matched", True)
        assert row["candidate"]["id"] == before
        state = resolve("IMatchRepository").get_match(ids["sure"])
        assert (state.state, state.decided_by) == ("accepted", "user")

    def test_a_proposal_the_guards_refused_can_be_ticked_by_choice(self, engine):
        job_id, ids = self.five_ways()

        self.tick(engine, True, track_ids=[ids["guarded"]])

        row = self.row(engine, job_id, ids["guarded"])
        assert (row["status"], row["ticked"]) == ("matched", True)

    def test_a_track_with_no_match_cannot_be_ticked_and_is_left_alone(self, engine):
        job_id, ids = self.five_ways()

        answer = self.tick(engine, True, track_ids=[ids["nothing"], ids["broken"]])

        assert (answer["changed"], answer["skipped"]) == (0, 2)
        assert answer["batch_id"] is None
        assert self.row(engine, job_id, ids["broken"])["status"] == "search_failed"

    def test_a_track_already_as_asked_writes_nothing(self, engine):
        job_id, ids = self.five_ways()

        answer = self.tick(engine, True, track_ids=[ids["sure"]])

        assert (answer["changed"], answer["batch_id"]) == (0, None)
        state = resolve("IMatchRepository").get_match(ids["sure"])
        assert state.decided_by == "auto"

    def test_a_whole_review_is_ticked_or_unticked_at_once(self, engine):
        job_id, ids = self.five_ways()

        off = self.tick(engine, False, scope={"job_id": job_id})

        assert off["changed"] == 2  # the two that were ticked
        assert self.review(engine, job_id)["ticked"] == 0
        on = self.tick(engine, True, scope={"job_id": job_id})
        # Every track with a match, except the proposal the guards turned down (ticked only
        # by naming it); those with no match are skipped too.
        assert (on["changed"], on["skipped"]) == (2, 3)
        assert self.review(engine, job_id)["ticked"] == 2

    def test_one_batch_names_the_decisions_a_tick_made(self, engine):
        job_id, ids = self.five_ways()

        answer = self.tick(engine, False, scope={"job_id": job_id})

        assert answer["batch_id"]
        revert = ok(
            post(
                engine,
                "/api/v1/library/revert/batch",
                {"batch_id": answer["batch_id"]},
            )
        )
        assert revert
        assert self.review(engine, job_id)["ticked"] == 2

    def test_a_tick_does_not_move_a_row(self, engine):
        job_id, ids = self.five_ways()
        before = [row["track_id"] for row in self.review(engine, job_id)["tracks"]]

        self.tick(engine, False, track_ids=[before[0], before[1]])

        after = [row["track_id"] for row in self.review(engine, job_id)["tracks"]]
        assert after == before == list(ids.values())

    def test_a_tick_survives_a_re_match(self, engine):
        job_id, ids = self.five_ways()
        self.tick(engine, False, track_ids=[ids["sure"]])

        attempt(ids["sure"], candidate(1, score=99.0, title="Sure Thing"))

        assert self.row(engine, job_id, ids["sure"])["ticked"] is False

    def test_ticked_ids_answers_the_tracks_sync_takes_to_the_files(self, engine):
        job_id, ids = self.five_ways()
        self.tick(engine, False, track_ids=[ids["sure"]])

        answer = self.review(engine, job_id, ticked_ids="true")

        assert answer["ids"] == [ids["check"]]
        assert answer["tracks"] == []
        assert answer["ticked"] == 1

    def test_ticked_ids_names_the_ticked_tracks_still_to_check(self, engine):
        job_id, ids = self.five_ways()

        answer = self.review(engine, job_id, ticked_ids="true")

        # The sure match and the one to check are both ticked; only the second is unchecked.
        assert answer["ids"] == [ids["sure"], ids["check"]]
        assert answer["to_check_ids"] == [ids["check"]]

        self.tick(engine, False, track_ids=[ids["check"]])
        answer = self.review(engine, job_id, ticked_ids="true")
        assert answer["ids"] == [ids["sure"]]
        assert answer["to_check_ids"] == []

    def test_a_playlist_is_ticked_through_its_scope(self, engine):
        from tests.unit.persistence.match_status_support import add_playlist

        first, second = add_tracks(track("PlayA"), track("PlayB"))
        attempt(first, candidate(300, score=99.0))
        attempt(second, candidate(301, score=99.0))
        playlist = add_playlist(resolve("IDatabaseService"), "Mine", [first])

        self.tick(engine, False, scope={"playlist_id": playlist})

        assert resolve("IMatchRepository").get_match(first).state == "rejected"
        # The other playlist's track was not named, so it is not touched.
        assert resolve("IMatchRepository").get_match(second).state == "accepted"

    @pytest.mark.parametrize(
        "body",
        [
            {},
            {"ticked": "yes", "track_ids": [1]},
            {"ticked": True},
            {"ticked": True, "track_ids": [1], "scope": {}},
            {"ticked": True, "track_ids": []},
            {"ticked": True, "track_ids": ["1"]},
            {"ticked": True, "track_ids": [True]},
            {"ticked": True, "scope": {"job_id": "x", "playlist_id": 1}},
            {"ticked": True, "scope": {"nope": 1}},
            {"ticked": True, "track_ids": [1], "extra": 1},
        ],
    )
    def test_a_request_that_is_not_a_tick_is_a_400(self, engine, body):
        refused(post(engine, "/api/v1/clean/match/ticks", body), 400, "INVALID_REQUEST")

    def test_a_tick_on_an_unknown_run_is_404(self, engine):
        refused(
            post(
                engine,
                "/api/v1/clean/match/ticks",
                {"ticked": True, "scope": {"job_id": "nope"}},
            ),
            404,
            "MATCH_JOB_NOT_FOUND",
        )

    def test_an_unknown_run_is_404(self, engine):
        refused(
            get(engine, "/api/v1/clean/match/review", job_id="nope"),
            404,
            "MATCH_JOB_NOT_FOUND",
        )

    def test_a_run_and_a_playlist_together_are_400(self, engine):
        refused(
            get(
                engine,
                "/api/v1/clean/match/review",
                job_id="x",
                playlist_id=1,
            ),
            400,
            "INVALID_REQUEST",
            "one",
        )

    def test_without_a_run_it_reviews_every_matched_track(self, engine):
        self.five_ways()

        payload = ok(get(engine, "/api/v1/clean/match/review"))

        assert payload["job_id"] is None
        assert payload["total"] == 5

    def test_a_resumed_run_is_one_run(self, engine):
        ids = add_tracks(track("ResumeA"), track("ResumeB"), track("ResumeC"))
        jobs = resolve("IMatchJobRepository")
        jobs.create("first", ids, rematch=False, selected=3, created_at=NOW)
        jobs.mark_done("first", 0)
        jobs.take_over("first", "second", NOW)
        for position in (1, 2):
            jobs.mark_done("second", position)
        attempt(ids[0], candidate(50, score=80.0))

        payload = ok(get(engine, "/api/v1/clean/match/review", job_id="first"))

        assert [row["track_id"] for row in payload["tracks"]] == ids
        assert payload["total"] == 3

    def test_a_playlist_reviews_its_matched_tracks_only(self, engine):
        from tests.unit.persistence.match_status_support import add_playlist

        inside, outside, unmatched = add_tracks(
            track("In"), track("Out"), track("Never")
        )
        attempt(inside, candidate(60, score=80.0))
        attempt(outside, candidate(61, score=80.0))
        playlist = add_playlist(
            resolve("IDatabaseService"), "Mine", [inside, unmatched]
        )

        payload = ok(get(engine, "/api/v1/clean/match/review", playlist_id=playlist))

        assert [row["track_id"] for row in payload["tracks"]] == [inside]

    def test_a_limit_trims_the_rows_but_not_the_counts(self, engine):
        job_id, ids = self.five_ways()

        payload = self.review(engine, job_id, limit=2)

        assert len(payload["tracks"]) == 2
        assert payload["total"] == 5
        assert sum(payload["counts"].values()) == 5
        refused(
            get(engine, "/api/v1/clean/match/review", job_id=job_id, limit=0),
            400,
            "INVALID_REQUEST",
            "limit",
        )

    def test_a_page_read_on_after_ticks_skips_no_track(self, engine):
        ids = add_tracks(*[track(f"Page{n}") for n in range(5)])
        for track_id in ids:
            attempt(track_id, candidate(100 + track_id, score=80.0))
        job_id = self.run_of(ids, "page-run")

        first = self.review(engine, job_id, limit=2)["tracks"]
        # Between the pages the person unticks the two they have read: nothing moves.
        self.tick(engine, False, track_ids=[row["track_id"] for row in first])
        rest = self.review(engine, job_id, after=first[-1]["cursor"])["tracks"]

        assert [row["track_id"] for row in first + rest] == ids

    def test_a_playlist_page_read_on_after_a_rename_skips_no_track(self, engine):
        from tests.unit.persistence.match_status_support import add_playlist

        ids = add_tracks(*[track(f"Rename{n}", artist=f"Artist {n}") for n in range(4)])
        for track_id in ids:
            attempt(track_id, candidate(200 + track_id, score=80.0))
        playlist = add_playlist(resolve("IDatabaseService"), "Mine", ids)

        first = ok(
            get(
                engine,
                "/api/v1/clean/match/review",
                playlist_id=playlist,
                limit=2,
            )
        )["tracks"]
        # Between the pages the first track read is renamed, and so would sort
        # elsewhere in a listing kept by name.
        with resolve("IDatabaseService").transaction() as connection:
            connection.execute(
                "UPDATE tracks SET artist = 'Zzz', title = 'Zzz' WHERE id = ?",
                (first[0]["track_id"],),
            )
        rest = ok(
            get(
                engine,
                "/api/v1/clean/match/review",
                playlist_id=playlist,
                after=first[-1]["cursor"],
            )
        )["tracks"]

        assert {row["track_id"] for row in first} | {
            row["track_id"] for row in rest
        } == set(ids)

    def test_a_cursor_that_is_not_one_is_refused(self, engine):
        job_id, _ = self.five_ways()
        refused(
            get(engine, "/api/v1/clean/match/review", job_id=job_id, after="nonsense"),
            400,
            "INVALID_REQUEST",
            "cursor",
        )

    def test_choosing_another_candidate_ticks_the_row(self, engine):
        track_id, _ = proposed_track("UseThis")
        job_id = self.run_of([track_id], "use-run")
        other = resolve("IMatchRepository").candidates_for(
            resolve("IMatchRepository").get_match(track_id).attempt_id
        )
        chosen = next(
            entry
            for entry in other
            if entry.id != resolve("IMatchRepository").get_match(track_id).candidate_id
        )
        self.tick(engine, False, track_ids=[track_id])

        ok(
            post(
                engine,
                "/api/v1/clean/decide",
                {"decision": "accept", "track_id": track_id, "candidate_id": chosen.id},
            )
        )

        row = self.row(engine, job_id, track_id)
        assert (row["status"], row["ticked"]) == ("matched", True)
        assert row["candidate"]["id"] == chosen.id

    def test_a_run_that_only_failed_reports_failed_searches_not_not_found(self, engine):
        ids = add_tracks(track("FailOne"), track("FailTwo"))
        for track_id in ids:
            failed_attempt(track_id)
        self.run_of(ids, "failed-run")

        run = ok(get(engine, "/api/v1/clean/match/jobs"))["jobs"][0]

        assert (run["not_found"], run["search_failed"]) == (0, 2)


# ------------------------------- searching Beatport by hand (the Review's Search panel)


class _Catalog:
    """A signed-in catalog that answers with fixed hits, or fails as asked."""

    def __init__(self, hits=None, fail: Optional[str] = None, signed_in=True):
        from cuepoint.data.catalog_search import CatalogHit

        self.hits = [
            CatalogHit(url=url, details=details) for url, details in (hits or [])
        ]
        self.fail = fail
        self.signed_in = signed_in
        self.asked: List[str] = []

    def available(self) -> bool:
        return self.signed_in

    def search(self, query: str, max_results: int):
        from cuepoint.data.catalog_search import CatalogSearchError

        self.asked.append(query)
        if self.fail:
            raise CatalogSearchError(self.fail, "down")
        return self.hits[:max_results]


@pytest.fixture
def catalog(monkeypatch):
    from cuepoint.data import catalog_search, search_health

    monkeypatch.delenv("CUEPOINT_SKIP_BEATPORT", raising=False)
    search_health.reset()
    catalog_search.clear_prefetched()
    made: List[Any] = []

    def install(hits=None, **kwargs: Any) -> _Catalog:
        provider = _Catalog(hits, **kwargs)
        catalog_search.set_provider(provider)
        made.append(provider)
        return provider

    yield install
    catalog_search.set_provider(None)
    catalog_search.clear_prefetched()
    search_health.reset()


HITS = [
    (
        "https://www.beatport.com/track/glue/1",
        (
            "Glue (Original Mix)",
            "Bicep",
            "8A",
            2017,
            "130",
            "Ninja Tune",
            "Electro",
            "Bicep",
            "2017-09-01",
        ),
    ),
    (
        "https://www.beatport.com/track/glue-edit/2",
        (
            "Glue (Edit)",
            "Bicep",
            "8A",
            2017,
            "130",
            "Ninja Tune",
            "Electro",
            "Bicep",
            "2017-09-01",
        ),
    ),
]


@pytest.mark.unit
class TestSearchByHand:
    def track_id(self) -> int:
        [track_id] = add_tracks(track("Glue", artist="Bicep"))
        return track_id

    def test_without_a_sign_in_it_says_so_instead_of_searching(self, engine, catalog):
        catalog(signed_in=False)
        refused(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": self.track_id(), "query": "glue bicep"},
            ),
            409,
            "BEATPORT_SIGN_IN_NEEDED",
        )

    def test_it_needs_words(self, engine, catalog):
        catalog(HITS)
        refused(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": self.track_id(), "query": "   "},
            ),
            400,
            "INVALID_REQUEST",
            "search",
        )

    def test_the_results_are_scored_against_the_track_and_stored_as_an_attempt(
        self, engine, catalog
    ):
        provider = catalog(HITS)
        track_id = self.track_id()

        answer = ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "  glue   bicep original "},
            )
        )

        assert provider.asked == ["glue bicep original"]
        assert answer["query"] == "glue bicep original"
        assert answer["failure"] is None
        assert answer["total"] == 2
        assert all(entry["differs"] is not None for entry in answer["candidates"])
        assert {entry["title"] for entry in answer["candidates"]} == {
            "Glue (Original Mix)",
            "Glue (Edit)",
        }
        attempts = resolve("IMatchRepository").attempts_for(track_id)
        assert [attempt.id for attempt in attempts] == [answer["attempt_id"]]
        # Never accepted by a hand search, however certain: the person presses Use this.
        assert answer["state"]["state"] == "needs_review"
        assert all("differing" in entry for entry in answer["candidates"])

    def test_one_result_is_then_accepted_with_the_existing_correct(
        self, engine, catalog
    ):
        catalog(HITS)
        track_id = self.track_id()
        answer = ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "glue bicep"},
            )
        )
        edit = next(e for e in answer["candidates"] if e["title"] == "Glue (Edit)")

        ok(
            post(
                engine,
                "/api/v1/clean/correct",
                {"track_id": track_id, "candidate_id": edit["id"], "fields": []},
            )
        )

        state = resolve("IMatchRepository").get_match(track_id)
        assert (state.state, state.candidate_id) == ("accepted", edit["id"])

    def test_a_certain_result_is_still_only_proposed(self, engine, catalog):
        catalog([HITS[0]])
        track_id = self.track_id()

        answer = ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "glue bicep original mix"},
            )
        )

        assert answer["candidates"][0]["score"] >= 95
        state = resolve("IMatchRepository").get_match(track_id)
        assert (state.state, state.decided_by) == ("needs_review", "auto")
        assert state.candidate_id == answer["candidates"][0]["id"]

    def test_a_state_the_track_already_has_is_left_alone(self, engine, catalog):
        catalog(HITS)
        track_id, candidate_id = proposed_track("HasState")
        before = resolve("IMatchRepository").get_match(track_id)

        ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "has state"},
            )
        )

        after = resolve("IMatchRepository").get_match(track_id)
        assert (after.state, after.candidate_id) == (before.state, before.candidate_id)

    def test_words_that_are_not_text_are_a_bad_request(self, engine, catalog):
        catalog(HITS)
        for query in (7, ["glue"], {"q": "glue"}):
            refused(
                post(
                    engine,
                    "/api/v1/clean/match/search",
                    {"track_id": self.track_id(), "query": query},
                ),
                400,
                "INVALID_REQUEST",
                "text",
            )

    def test_it_waits_while_a_match_runs(self, engine, catalog, store):
        catalog(HITS)
        release = hold(store, match_jobs.JOB_TYPE_CLEAN_MATCH)
        try:
            refused(
                post(
                    engine,
                    "/api/v1/clean/match/search",
                    {"track_id": self.track_id(), "query": "glue bicep"},
                ),
                409,
                "MATCH_RUNNING",
            )
        finally:
            release.set()

    def test_a_search_that_failed_says_it_failed_not_that_nothing_was_found(
        self, engine, catalog
    ):
        catalog(fail="network")
        track_id = self.track_id()

        answer = ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "glue bicep"},
            )
        )

        assert answer["failure"] == "network"
        assert answer["failure_message"]
        assert answer["total"] == 0
        attempt = resolve("IMatchRepository").latest_attempt(track_id)
        assert attempt.outcome == "error"

    def test_a_person_decision_survives_the_search(self, engine, catalog):
        catalog(HITS)
        track_id = self.track_id()
        ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "glue"},
            )
        )
        resolve("IMatchStateService").reject(track_id)

        ok(
            post(
                engine,
                "/api/v1/clean/match/search",
                {"track_id": track_id, "query": "glue bicep"},
            )
        )

        state = resolve("IMatchRepository").get_match(track_id)
        assert (state.state, state.decided_by) == ("rejected", "user")
