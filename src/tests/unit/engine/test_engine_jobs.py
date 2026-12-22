"""Tests for the engine's job routes (Phase 3 P0).

The file-based match these were first written against retired with inKey
(CLEAN-14); the routes serve every job type, so a generic job stands in.
"""

import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

from cuepoint.compat.gui_types import ProgressInfo
from cuepoint.engine.jobs import JobState, JobStore
from cuepoint.engine.server import EngineConfig, start_engine_thread


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _auth_request(
    url: str, token: str, *, data: bytes | None = None, method: str = "GET"
):
    headers = {"Authorization": f"Bearer {token}"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    return urllib.request.urlopen(req, timeout=5)


@pytest.fixture
def engine():
    port = _free_port()
    token = "job-test-token"
    store = JobStore()
    config = EngineConfig(host="127.0.0.1", port=port, token=token)
    server, thread = start_engine_thread(config, store=store)
    try:
        yield f"http://127.0.0.1:{port}", token, store
    finally:
        server.shutdown()
        thread.join(timeout=2)


def _finished_job(store: JobStore, *, result=None):
    done = threading.Event()

    def runner(job):
        store.report_progress(
            job,
            ProgressInfo(
                completed_tracks=5,
                total_tracks=5,
                matched_count=0,
                unmatched_count=0,
                status_message="Done",
            ),
        )
        store.finish(job, state=JobState.SUCCEEDED, result=result)
        done.set()

    job = store.create_job(job_type="library_refresh_preview", runner=runner)
    assert done.wait(timeout=5)
    return job


def test_status_reports_type_state_and_progress(engine):
    base, token, store = engine
    job = _finished_job(store)

    with _auth_request(f"{base}/api/v1/jobs/{job.id}", token) as resp:
        status = json.loads(resp.read().decode("utf-8"))

    assert status["id"] == job.id
    assert status["type"] == "library_refresh_preview"
    assert status["state"] == "succeeded"
    assert status["progress"]["total_tracks"] == 5
    assert "result" not in status


def test_results_serve_what_the_job_produced(engine):
    base, token, store = engine
    job = _finished_job(store, result={"added": 3})

    with _auth_request(f"{base}/api/v1/jobs/{job.id}/results", token) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    assert payload == {"id": job.id, "state": "succeeded", "result": {"added": 3}}


def test_results_carry_no_match_rows_since_inkey_retired(engine):
    # CLEAN-14 removed `results` and `batch_results`, which only the file-based
    # match ever filled.
    base, token, store = engine
    job = _finished_job(store)

    with _auth_request(f"{base}/api/v1/jobs/{job.id}/results", token) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    assert payload == {"id": job.id, "state": "succeeded"}


def test_job_routes_need_the_token(engine):
    base, _token, store = engine
    job = _finished_job(store)

    for suffix in ("", "/results"):
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f"{base}/api/v1/jobs/{job.id}{suffix}", timeout=5)
        assert exc.value.code == 401


def test_get_unknown_job_returns_404(engine):
    base, token, _store = engine
    for suffix in ("", "/results", "/events"):
        with pytest.raises(urllib.error.HTTPError) as exc:
            _auth_request(f"{base}/api/v1/jobs/does-not-exist{suffix}", token)
        assert exc.value.code == 404
        body = json.loads(exc.value.read().decode("utf-8"))
        assert body["error"]["code"] == "JOB_NOT_FOUND"


# ------------------------------------------------- J2 queued match vs refresh, J5 memory


def test_queued_match_waits_for_a_refresh_that_started_meanwhile():
    """A queued match does not run while a refresh apply runs (J2)."""
    import threading

    from cuepoint.engine.jobs import JobStore
    from cuepoint.engine.library_refresh import (
        JOB_TYPE_LIBRARY_REFRESH_APPLY,
        LIBRARY_JOB_TYPES,
    )
    from cuepoint.engine.match_jobs import JOB_TYPE_CLEAN_MATCH, MATCH_JOB_CONFLICTS

    store = JobStore()
    release_first = threading.Event()
    release_refresh = threading.Event()
    refresh_running = threading.Event()
    ran_during_refresh = threading.Event()
    second_done = threading.Event()

    def match(runner):
        return store.create_job(
            job_type=JOB_TYPE_CLEAN_MATCH,
            runner=runner,
            exclusive=True,
            conflicts_with=MATCH_JOB_CONFLICTS,
            queue=True,
        )

    match(lambda job: release_first.wait(5))

    def second(job):
        if refresh_running.is_set():
            ran_during_refresh.set()
        second_done.set()

    queued = match(second)
    assert queued.waited

    def refresh(job):
        refresh_running.set()
        release_refresh.wait(5)
        refresh_running.clear()

    store.create_job(
        job_type=JOB_TYPE_LIBRARY_REFRESH_APPLY,
        runner=refresh,
        exclusive=True,
        conflicts_with=LIBRARY_JOB_TYPES,
    )
    assert refresh_running.wait(2)
    release_first.set()
    assert not second_done.wait(0.5)
    assert queued.state.value == "queued"
    release_refresh.set()
    assert second_done.wait(5)
    assert not ran_during_refresh.is_set()


def test_a_queued_job_held_for_a_refresh_can_still_be_cancelled():
    import threading

    from cuepoint.engine.jobs import JobStore

    store = JobStore()
    release_first = threading.Event()
    release_other = threading.Event()
    ran = threading.Event()

    store.create_job(
        job_type="a",
        runner=lambda job: release_first.wait(5),
        queue=True,
        exclusive=True,
        conflicts_with=("other",),
    )
    queued = store.create_job(
        job_type="a",
        runner=lambda job: ran.set(),
        queue=True,
        exclusive=True,
        conflicts_with=("other",),
    )
    store.create_job(job_type="other", runner=lambda job: release_other.wait(5))
    release_first.set()
    threading.Event().wait(0.3)  # held for the other job now
    assert queued.state.value == "queued"
    store.request_cancel(queued.id)
    release_other.set()
    for _ in range(100):
        if queued.state.value == "cancelled":
            break
        threading.Event().wait(0.05)
    assert queued.state.value == "cancelled"
    assert not ran.is_set()


def test_the_store_keeps_only_the_newest_finished_jobs(monkeypatch):
    """Finished jobs, with their results, do not pile up in memory (J5)."""
    import time

    from cuepoint.engine import jobs
    from cuepoint.engine.jobs import MAX_FINISHED_JOBS_KEPT, JobStore

    monkeypatch.setattr(jobs, "FINISHED_JOB_GRACE_SECONDS", 0.0, raising=False)
    store = JobStore()
    created = []
    for _ in range(MAX_FINISHED_JOBS_KEPT + 30):
        created.append(store.create_job(job_type="t", runner=lambda job: None))
        deadline = time.monotonic() + 5
        while created[-1].state.value in ("queued", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.001)
    kept = {job.id for job in store.list_all()}
    assert len(kept) <= MAX_FINISHED_JOBS_KEPT + 1
    assert created[-1].id in kept
    assert created[0].id not in kept


def _run_to_end(store, count):
    jobs = []
    for _ in range(count):
        jobs.append(store.create_job(job_type="quick", runner=lambda job: None))
        _wait_for_state(jobs[-1], "succeeded")
    return jobs


def _wait_for_state(job, state):
    import time

    deadline = time.monotonic() + 5
    while job.state.value != state:
        assert time.monotonic() < deadline
        time.sleep(0.001)


def test_a_long_early_job_is_still_readable_after_it_finishes(monkeypatch):
    """Eviction goes by when a job finished, not when it was created (J5)."""
    from cuepoint.engine import jobs
    from cuepoint.engine.jobs import MAX_FINISHED_JOBS_KEPT, JobStore

    monkeypatch.setattr(jobs, "FINISHED_JOB_GRACE_SECONDS", 0.0, raising=False)
    store = JobStore()
    release = threading.Event()
    long_job = store.create_job(job_type="long", runner=lambda job: release.wait(5))
    others = _run_to_end(store, MAX_FINISHED_JOBS_KEPT + 5)
    release.set()
    _wait_for_state(long_job, "succeeded")

    _run_to_end(store, 1)

    assert store.get(long_job.id) is long_job
    assert store.get(others[0].id) is None


def test_a_job_that_just_finished_is_kept_for_a_grace_time(monkeypatch):
    """A stream still reading a job that just ended finds it (J5)."""
    from cuepoint.engine import jobs
    from cuepoint.engine.jobs import MAX_FINISHED_JOBS_KEPT, JobStore

    monkeypatch.setattr(jobs, "FINISHED_JOB_GRACE_SECONDS", 60.0, raising=False)
    store = JobStore()
    created = _run_to_end(store, MAX_FINISHED_JOBS_KEPT + 5)

    assert store.get(created[0].id) is created[0]

    monkeypatch.setattr(jobs, "FINISHED_JOB_GRACE_SECONDS", 0.0)
    _run_to_end(store, 1)
    assert store.get(created[0].id) is None
