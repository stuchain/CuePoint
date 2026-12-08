#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""The library's waveform analysis as a background job (WAVE-03).

A real job store, a real library and ``waveforms.db``, real settings on disk,
and a stand-in decoder that can hold a file mid-decode for as long as a test
needs. So these prove the specification's list for the job itself:

- it starts after a whole-library check, and refuses to start beside a job it
  gives way to;
- an import starting mid-run makes it step aside, and the check after the import
  starts it again; no such job ever waits for it;
- pause persists across a restart of the settings, a new engine does not start
  it, resume does, and the status strip's Stop is Pause;
- a request while paused analyses exactly the requested tracks, a request mid-run
  is next, and the queue drops the oldest beyond its cap;
- the launch run starts only in its three stated conditions;
- exactly one activity event per run;
- a decoder that cannot analyse makes the analysis unavailable, once.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, List, Optional

import pytest

from cuepoint.data.audio_decode import DecodeCancelled, DecodeFailed, DecoderUnavailable
from cuepoint.engine import waveform_jobs
from cuepoint.engine.file_check_jobs import JOB_TYPE_FILE_CHECK
from cuepoint.engine.jobs import Job, JobState, JobStore
from cuepoint.engine.library_jobs import JOB_TYPE_LIBRARY_IMPORT
from cuepoint.engine.tag_write_jobs import JOB_TYPE_TAG_WRITE
from cuepoint.engine.waveform_jobs import (
    ERROR_ANALYSIS_FAILED,
    ERROR_DECODER_UNAVAILABLE,
    JOB_TYPE_WAVEFORM_ANALYSIS,
    MAX_REQUESTS,
    PROGRESS_MESSAGE,
    SETTING_PAUSED,
    STEPS_ASIDE_FOR,
    AnalysisSettings,
    analysis_after_file_check,
    bind,
    schedule_launch_analysis,
)
from cuepoint.models.waveform import STORED_READY
from cuepoint.models.waveform_analysis import (
    ANALYSIS_IDLE,
    ANALYSIS_PAUSED,
    ANALYSIS_RUNNING,
    ANALYSIS_UNAVAILABLE,
    STOP_DATA_DELETED,
    STOP_PAUSED,
    STOP_STEPPED_ASIDE,
    AnalysisRunResult,
)
from cuepoint.persistence.waveform_store import WaveformStoreError
from cuepoint.services.config_service import ConfigService
from tests.fixtures.job_settling import wait_until_settled
from tests.fixtures.waveform_library import WaveformLibrary, envelope

TIMEOUT = 15.0


def wait_for(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + TIMEOUT
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError(f"Timed out waiting for {what}")


class Gate:
    """Holds a decode until released, and says when one is held."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def __call__(self, source: str):
        self.entered.set()
        assert self.release.wait(TIMEOUT), "a held decode was never released"
        return envelope()


@pytest.fixture
def lib(tmp_path):
    library = WaveformLibrary(tmp_path / "library")
    yield library
    library.close()


@pytest.fixture
def config_file(tmp_path) -> Path:
    return tmp_path / "config.yaml"


@pytest.fixture
def engine(lib, config_file):
    """A job store and the analysis bound to it, as the engine makes them."""
    store = JobStore()
    settings = AnalysisSettings(lambda config=ConfigService(config_file): config)
    analysis = bind(
        store,
        service=lambda: lib.analysis,
        settings=settings,
        workers=1,
        detail_service=lambda: lib.waveforms,
    )
    yield store, analysis
    for job in store.list_all():
        if job.type != JOB_TYPE_WAVEFORM_ANALYSIS and job.state.value == "running":
            store.request_cancel(job.id)
    wait_until_settled(store, "the test's jobs")


def analysis_jobs(store: JobStore) -> List[Job]:
    return sorted(
        (job for job in store.list_all() if job.type == JOB_TYPE_WAVEFORM_ANALYSIS),
        key=lambda job: job.created_at,
    )


def hold(store: JobStore, job_type: str) -> threading.Event:
    """Start a job of ``job_type`` that runs until the event is set."""
    done = threading.Event()

    def runner(job: Job) -> None:
        assert done.wait(TIMEOUT)

    store.create_job(job_type=job_type, runner=runner)
    return done


def settle(store: JobStore) -> None:
    wait_until_settled(store, "the analysis")


class TestStarting:
    def test_a_whole_library_check_starts_a_run_that_analyses_everything(
        self, lib, engine
    ):
        store, _ = engine
        for name in ("a", "b", "c"):
            lib.add(name)

        job = analysis_after_file_check(store, "import")
        settle(store)

        assert job is not None and job.state == JobState.SUCCEEDED
        assert job.result["trigger"] == "file_check"
        assert job.result["analysed"] == 3
        assert lib.stored() == {"a": STORED_READY, "b": STORED_READY, "c": STORED_READY}

    def test_its_progress_reads_as_the_strip_says_it(self, lib, engine):
        store, _ = engine
        lib.add("a")

        job = analysis_after_file_check(store, "import")
        settle(store)

        assert job.progress.status_message == PROGRESS_MESSAGE
        assert (job.progress.completed_tracks, job.progress.total_tracks) == (1, 1)
        assert job.progress.matched_count == 1

    @pytest.mark.parametrize("busy", STEPS_ASIDE_FOR)
    def test_it_refuses_to_start_beside_a_job_it_gives_way_to(self, lib, engine, busy):
        store, analysis = engine
        lib.add("a")
        done = hold(store, busy)

        assert analysis.start("file_check") is None
        assert analysis_jobs(store) == []
        done.set()
        settle(store)

    def test_a_job_it_gave_way_to_starts_it_again_as_it_ends(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        done = hold(store, JOB_TYPE_TAG_WRITE)
        analysis.start("file_check")
        done.set()
        settle(store)

        jobs = analysis_jobs(store)
        assert len(jobs) == 1 and jobs[0].result["trigger"] == JOB_TYPE_TAG_WRITE
        assert lib.stored() == {"a": STORED_READY}

    def test_a_start_while_running_is_the_running_job(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate

        first = analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)
        again = analysis.start("resume")
        gate.release.set()
        settle(store)

        assert again is first
        assert len(analysis_jobs(store)) == 1


class TestSteppingAside:
    def test_an_import_mid_run_makes_it_step_aside_and_the_check_after_brings_it_back(
        self, lib, engine
    ):
        store, analysis = engine
        for name in ("a", "b", "c"):
            lib.add(name, added=f"2026-01-0{'cba'.index(name) + 1}")
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate
        first = analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        # The import starts and never waits; as it ends it starts a file check,
        # as the real one does.
        check_done = threading.Event()
        import_done = threading.Event()

        def importing(job: Job) -> None:
            assert import_done.wait(TIMEOUT)

            def checking(check: Job) -> None:
                assert check_done.wait(TIMEOUT)

            store.create_job(job_type=JOB_TYPE_FILE_CHECK, runner=checking)

        imported = store.create_job(job_type=JOB_TYPE_LIBRARY_IMPORT, runner=importing)
        gate.release.set()
        wait_for(lambda: first.state == JobState.CANCELLED, "the step aside")
        assert first.error["reason"] == STOP_STEPPED_ASIDE
        assert lib.stored() == {"a": STORED_READY}

        import_done.set()
        wait_for(
            lambda: any(job.type == JOB_TYPE_FILE_CHECK for job in store.list_all()),
            "the check after the import",
        )
        # Nothing analyses while the check decides which files may be opened.
        assert len(analysis_jobs(store)) == 1
        # The real check outlasts the import's own end; a slow runner may not
        # have recorded that end yet, and the check ending first starts the run
        # as the import's instead.
        wait_for(lambda: imported.state == JobState.SUCCEEDED, "the import's end")
        check_done.set()
        settle(store)

        jobs = analysis_jobs(store)
        assert len(jobs) == 2
        assert jobs[1].state == JobState.SUCCEEDED
        assert jobs[1].result["trigger"] == JOB_TYPE_FILE_CHECK
        assert sorted(lib.stored()) == ["a", "b", "c"]

    def test_the_job_it_steps_aside_for_never_waits_for_it(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        ran = threading.Event()
        store.create_job(job_type=JOB_TYPE_LIBRARY_IMPORT, runner=lambda job: ran.set())

        assert ran.wait(TIMEOUT), "the import waited for the analysis"
        gate.release.set()
        settle(store)

    def test_a_failed_import_with_no_check_after_still_brings_it_back(
        self, lib, engine
    ):
        store, analysis = engine
        lib.add("a")
        lib.add("b")
        gate = Gate()
        lib.decoder.default = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        def failing(job: Job) -> None:
            raise RuntimeError("not a Rekordbox export")

        store.create_job(job_type=JOB_TYPE_LIBRARY_IMPORT, runner=failing)
        gate.release.set()
        lib.decoder.default = envelope()
        settle(store)

        jobs = analysis_jobs(store)
        assert [job.state for job in jobs] == [JobState.CANCELLED, JobState.SUCCEEDED]
        assert sorted(lib.stored()) == ["a", "b"]


class TestPauseAndResume:
    def test_pause_stops_a_running_job_and_says_so(self, lib, engine, config_file):
        store, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        gate = Gate()
        lib.decoder.default = gate
        job = analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        status = analysis.pause()
        gate.release.set()
        settle(store)

        assert status.state == ANALYSIS_PAUSED and status.paused
        assert job.state == JobState.CANCELLED
        assert job.error["reason"] == STOP_PAUSED
        assert len(lib.stored()) == 1
        assert ConfigService(config_file).get(SETTING_PAUSED) is True

    def test_pause_persists_and_a_new_engine_does_not_start(
        self, lib, engine, config_file
    ):
        store, analysis = engine
        lib.add("a")
        analysis.pause()

        restarted = JobStore()
        again = bind(
            restarted,
            service=lambda: lib.analysis,
            settings=AnalysisSettings(lambda: ConfigService(config_file)),
            workers=1,
        )

        assert again.status().state == ANALYSIS_PAUSED
        assert again.start_at_launch() is None
        assert again.start("file_check") is None
        assert restarted.list_all() == []

    def test_resume_clears_it_and_starts_a_run(self, lib, engine, config_file):
        store, analysis = engine
        lib.add("a")
        analysis.pause()

        status = analysis.resume()
        settle(store)

        assert not status.paused
        assert ConfigService(config_file).get(SETTING_PAUSED) is False
        assert analysis_jobs(store)[0].result["trigger"] == "resume"
        assert lib.stored() == {"a": STORED_READY}

    def test_resume_while_a_paused_run_finishes_its_file_runs_again(self, lib, engine):
        store, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        gate = Gate()
        lib.decoder.default = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        analysis.pause()
        analysis.resume()
        lib.decoder.default = envelope()
        gate.release.set()
        settle(store)

        assert [job.state for job in analysis_jobs(store)] == [
            JobState.CANCELLED,
            JobState.SUCCEEDED,
        ]
        assert sorted(lib.stored()) == ["a", "b"]

    def test_the_strips_stop_is_pause(self, lib, engine, config_file):
        store, analysis = engine
        lib.add("a")
        lib.add("b")
        gate = Gate()
        lib.decoder.default = gate
        job = analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        store.request_cancel(job.id)
        gate.release.set()
        settle(store)

        assert job.state == JobState.CANCELLED and job.error["reason"] == STOP_PAUSED
        assert ConfigService(config_file).get(SETTING_PAUSED) is True
        assert analysis.status().state == ANALYSIS_PAUSED

    def test_a_cancel_before_the_run_registered_is_still_a_pause(
        self, lib, engine, config_file
    ):
        store, analysis = engine
        lib.add("a")
        job = analysis.start("file_check")
        job.cancel_requested = True
        settle(store)

        assert job.state == JobState.CANCELLED
        assert ConfigService(config_file).get(SETTING_PAUSED) is True

    def test_a_pause_that_cannot_be_saved_stops_nothing(self, lib, engine):
        store, analysis = engine
        lib.add("a")

        class Unsaveable:
            def get(self, key, default=None):
                return False

            def set(self, key, value):
                pass

            def save(self):
                from cuepoint.exceptions.cuepoint_exceptions import ConfigurationError

                raise ConfigurationError(message="read-only disk")

        broken = bind(
            JobStore(),
            service=lambda: lib.analysis,
            settings=AnalysisSettings(lambda: Unsaveable()),
        )
        from cuepoint.exceptions.cuepoint_exceptions import ConfigurationError

        with pytest.raises(ConfigurationError):
            broken.pause()


class TestRequests:
    def test_a_request_while_paused_analyses_exactly_the_requested(self, lib, engine):
        store, analysis = engine
        for name in ("a", "b", "c"):
            lib.add(name)
        analysis.pause()

        job = analysis.request([lib.id("b")])
        settle(store)

        assert job is not None and job.state == JobState.SUCCEEDED
        assert lib.decoder.names() == ["b"]
        assert job.result["whole_library"] is False
        assert analysis.status().state == ANALYSIS_PAUSED

    def test_a_request_mid_run_is_analysed_next(self, lib, engine):
        store, analysis = engine
        for name in ("d", "c", "b", "a"):
            lib.add(name, added=f"2026-01-0{'abcd'.index(name) + 1}")
        gate = Gate()
        lib.decoder.answers[str(lib.path("d"))] = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        analysis.request([lib.id("a")])
        gate.release.set()
        settle(store)

        assert lib.decoder.names()[:2] == ["d", "a"]
        assert len(analysis_jobs(store)) == 1

    def test_the_queue_keeps_the_newest_two_hundred_and_moves_a_repeat_forward(
        self, lib, engine
    ):
        store, analysis = engine
        lib.add("held")
        gate = Gate()
        lib.decoder.default = gate
        analysis.request([lib.id("held")])
        assert gate.entered.wait(TIMEOUT)

        analysis.request(range(1_000, 1_000 + MAX_REQUESTS))
        analysis.request([5_000, 5_001])
        analysis.request([1_010])

        queued = []
        while (track_id := analysis._take_request()) is not None:
            queued.append(track_id)
        gate.release.set()
        settle(store)

        assert len(queued) == MAX_REQUESTS
        assert queued[:3] == [1_010, 5_000, 5_001]
        # The two oldest went to make room.
        assert 1_000 + MAX_REQUESTS - 1 not in queued
        assert 1_000 + MAX_REQUESTS - 2 not in queued
        assert 1_000 in queued

    def test_a_request_without_a_decoder_does_nothing(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.decoder_path = None

        assert analysis.request([lib.id("a")]) is None
        assert store.list_all() == []

    def test_requests_that_arrive_as_a_paused_run_ends_are_still_served(
        self, lib, engine
    ):
        store, analysis = engine
        for name in ("a", "b"):
            lib.add(name, added=f"2026-01-0{'ba'.index(name) + 1}")
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        analysis.pause()
        analysis.request([lib.id("b")])
        gate.release.set()
        settle(store)

        assert lib.decoder.names() == ["a", "b"]
        assert analysis_jobs(store)[-1].result["whole_library"] is False

    def test_a_whole_run_asked_for_during_a_request_run_follows_it(self, lib, engine):
        store, analysis = engine
        for name in ("a", "b", "c"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate
        analysis.request([lib.id("a")])
        assert gate.entered.wait(TIMEOUT)

        analysis.start("file_check", verify=True)
        gate.release.set()
        settle(store)

        jobs = analysis_jobs(store)
        assert [job.result["whole_library"] for job in jobs] == [False, True]
        assert sorted(lib.stored()) == ["a", "b", "c"]


class TestAtLaunch:
    def test_it_starts_when_unpaused_with_a_decoder_and_work(self, lib, engine):
        store, analysis = engine
        lib.add("a")

        job = analysis.start_at_launch()
        settle(store)

        assert job is not None and job.result["trigger"] == "launch"

    def test_not_when_paused(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        analysis.pause()

        assert analysis.start_at_launch() is None

    def test_not_without_a_decoder(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.decoder_path = None

        assert analysis.start_at_launch() is None
        assert analysis.status().state == ANALYSIS_UNAVAILABLE

    def test_not_when_every_present_file_has_a_row_that_counts(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.add("never-checked", checked=False)
        lib.analysis.run(_Whole(), trigger="setup", workers=1)

        assert analysis.start_at_launch() is None
        assert store.list_all() == []

    def test_it_is_scheduled_after_the_delay(self, lib, engine):
        store, analysis = engine
        lib.add("a")

        timer = schedule_launch_analysis(store, delay_seconds=0.05)
        timer.join(TIMEOUT)
        settle(store)

        assert lib.stored() == {"a": STORED_READY}


class _Whole:
    def next_request(self) -> Optional[int]:
        return None

    def pending_requests(self) -> int:
        return 0

    def whole_library(self) -> bool:
        return True

    def verify(self) -> bool:
        return False

    def counted(self) -> None:
        pass

    def stop_reason(self) -> Optional[str]:
        return None


class TestActivity:
    def test_exactly_one_event_per_run(self, lib, engine):
        store, analysis = engine
        for name in ("a", "b"):
            lib.add(name)

        analysis.start("file_check")
        settle(store)
        lib.add("c")
        analysis.request([lib.id("c")])
        settle(store)

        events = lib.events()
        assert len(events) == 2
        assert [event.detail["whole_library"] for event in events] == [False, True]

    def test_a_stepped_aside_run_says_so(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.add("b")
        gate = Gate()
        lib.decoder.default = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)
        done = hold(store, JOB_TYPE_FILE_CHECK)
        gate.release.set()
        wait_for(lambda: len(lib.events()) == 1, "the first run's event")
        lib.decoder.default = envelope()
        done.set()
        settle(store)

        events = lib.events()
        assert events[-1].detail["stopped"] == STOP_STEPPED_ASIDE
        assert "stopped for a library change" in events[-1].summary


class TestFailures:
    def test_a_decoder_that_cannot_analyse_makes_it_unavailable_once(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.add("b")
        lib.decoder.default = DecoderUnavailable("graph dropped")

        job = analysis.start("file_check")
        settle(store)

        assert job.state == JobState.FAILED
        assert job.error["code"] == ERROR_DECODER_UNAVAILABLE
        assert analysis.status().state == ANALYSIS_UNAVAILABLE
        assert analysis.start("file_check") is None
        assert analysis.request([lib.id("a")]) is None
        assert len(lib.decoder.opened) == 1

    def test_the_decoders_reason_rides_with_the_report_pythone1e(self, lib, engine):
        """PYTHON-1E: the report carried only the code; the decoder's reason was dropped."""
        store, analysis = engine
        lib.add("a")
        lib.decoder.default = DecoderUnavailable(
            "could not run 'C:\\Program Files\\CuePoint\\mpv.exe': [WinError 5] Access is denied"
        )
        seen = []
        store.add_listeners(
            ended=lambda job: seen.append(
                (str(job.cause), getattr(job.cause, "report_extra", None))
            )
        )

        analysis.start("file_check")
        settle(store)

        message, extra = seen[-1]
        assert message == ERROR_DECODER_UNAVAILABLE
        assert "WinError 5" in extra["decoder_failure"]

    def test_a_store_that_cannot_be_written_fails_the_job(
        self, lib, engine, monkeypatch
    ):
        store, analysis = engine
        lib.add("a")

        def put(row):
            raise WaveformStoreError(
                message="disk full", error_code="WAVEFORM_STORE_IO"
            )

        monkeypatch.setattr(lib.store, "put", put)

        job = analysis.start("file_check")
        settle(store)

        assert job.state == JobState.FAILED
        assert job.error["code"] == "WAVEFORM_STORE_IO"

    def test_an_unexpected_failure_fails_the_job_with_its_own_code(self, lib, engine):
        store, analysis = engine
        lib.add("a")

        def boom(source):
            raise RuntimeError("unexpected")

        lib.decoder.default = boom

        job = analysis.start("file_check")
        settle(store)

        assert job.state == JobState.FAILED
        assert job.error["code"] == ERROR_ANALYSIS_FAILED

    def test_a_failed_file_is_not_retried_by_the_next_run(self, lib, engine):
        store, analysis = engine
        lib.add("broken")
        lib.decoder.default = DecodeFailed("undecodable", "stub")
        analysis.start("file_check")
        settle(store)

        analysis.start("file_check")
        settle(store)

        assert lib.decoder.names() == ["broken"]


class TestStatus:
    def test_idle_with_its_counts(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.add("b")
        lib.decoder.answers[str(lib.path("b"))] = DecodeFailed("undecodable", "stub")
        analysis.start("file_check")
        settle(store)

        status = analysis.status()

        assert status.state == ANALYSIS_IDLE and status.job_id is None
        assert (status.present, status.analysed, status.failed) == (2, 1, 1)
        assert status.remaining == 0

    def test_running_names_its_job(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate
        job = analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        status = analysis.status()
        gate.release.set()
        settle(store)

        assert status.state == ANALYSIS_RUNNING and status.job_id == job.id
        assert status.remaining == 1

    def test_a_run_counts_the_library_afresh_when_it_starts(self, lib, engine):
        """Regression (WAVE-07): a count taken before an import's file check
        was kept for five seconds into the run that followed it, so a fresh
        import's status said nothing was present while every file waited, and
        a pause in that window read as nothing left to do."""
        store, analysis = engine
        assert analysis.status().present == 0  # counted before the files are checked
        lib.add("a")
        lib.add("b")
        gate = Gate()
        lib.decoder.default = gate
        analysis.start("file_check")
        assert gate.entered.wait(TIMEOUT)

        status = analysis.status()
        gate.release.set()
        settle(store)

        assert (status.state, status.present, status.remaining) == (
            ANALYSIS_RUNNING,
            2,
            2,
        )

    @staticmethod
    def _slow_plan(analysis):
        """Make the library count block until released; returns its handles."""
        real = analysis._service()
        entered = threading.Event()
        release = threading.Event()
        calls: List[int] = []

        class SlowPlan:
            def __getattr__(self, name):
                return getattr(real, name)

            def plan(self, *args, **kwargs):
                calls.append(1)
                entered.set()
                assert release.wait(TIMEOUT)
                return real.plan(*args, **kwargs)

        analysis._service = lambda: SlowPlan()
        return entered, release, calls

    def test_concurrent_statuses_count_the_library_once(self, lib, engine):
        """Regression: every concurrent cache miss walked the whole library, so
        a pile of status reads took seconds each on a big one."""
        _, analysis = engine
        lib.add("a")
        lib.add("b")
        entered, release, calls = self._slow_plan(analysis)
        results: list = []
        started = threading.Semaphore(0)

        def read():
            started.release()
            results.append(analysis.status())

        threads = [threading.Thread(target=read) for _ in range(8)]
        for thread in threads:
            thread.start()
        assert entered.wait(TIMEOUT)
        for _ in threads:
            assert started.acquire(timeout=TIMEOUT)
        # Every thread is in status(); those that are not the leader wait on
        # the count, so the count has still been made once.
        assert len(calls) == 1
        release.set()
        for thread in threads:
            thread.join(TIMEOUT)

        assert not any(thread.is_alive() for thread in threads)
        assert len(calls) == 1
        assert len(results) == 8
        assert {(r.present, r.remaining) for r in results} == {
            (results[0].present, results[0].remaining)
        }
        assert results[0].present == 2

    def test_forgetting_the_count_mid_flight_makes_waiters_recount(self, lib, engine):
        """A run starting while a count is under way outdates it: the count is
        not kept, and a caller that waited on it counts again."""
        _, analysis = engine
        lib.add("a")
        entered, release, calls = self._slow_plan(analysis)
        results: list = []
        leader = threading.Thread(
            target=lambda: results.append(analysis._library_count())
        )
        leader.start()
        assert entered.wait(TIMEOUT)
        waiter = threading.Thread(
            target=lambda: results.append(analysis._library_count())
        )
        waiter.start()
        waiter.join(0.3)
        assert waiter.is_alive()  # waiting on the count under way
        with analysis._lock:
            analysis._forget_count()
        release.set()
        leader.join(TIMEOUT)
        waiter.join(TIMEOUT)

        assert not leader.is_alive() and not waiter.is_alive()
        assert len(calls) == 2  # the waiter counted again
        assert len(results) == 2

    def test_a_count_that_dies_does_not_block_later_statuses(self, lib, engine):
        _, analysis = engine

        class Dying:
            def plan(self, *args, **kwargs):
                raise KeyboardInterrupt

        analysis._service = lambda: Dying()
        with pytest.raises(KeyboardInterrupt):
            analysis._library_count()

        assert analysis._count_flight is None

    def test_unavailable_says_why(self, lib, engine):
        _, analysis = engine
        lib.decoder_path = None

        status = analysis.status()

        assert status.state == ANALYSIS_UNAVAILABLE
        assert status.to_dict()["reason"] == "decoder_missing"


def test_every_job_it_steps_aside_for_is_one_the_tag_and_library_jobs_name():
    assert set(STEPS_ASIDE_FOR) == {
        "library_import",
        "library_refresh_apply",
        "file_check",
        "tag_write",
        "tag_restore",
    }


def test_the_engine_binds_one_analysis_per_store(lib):
    store = JobStore()
    first = bind(store, service=lambda: lib.analysis)

    assert waveform_jobs.coordinator(store) is first


class TestDeletingTheData:
    """ "Delete waveform data" (WAVE-05): the store empties, and the analysis
    starts again unless paused, with nothing landing after the deletion."""

    def analysed(self, lib, engine, *names: str) -> None:
        store, analysis = engine
        for name in names:
            lib.add(name)
        analysis.start("test")
        settle(store)
        assert lib.stored() == {name: STORED_READY for name in names}

    def test_it_empties_the_store_and_the_library_is_analysed_again(self, lib, engine):
        store, analysis = engine
        self.analysed(lib, engine, "a", "b")

        result = analysis.delete_data()
        settle(store)

        assert result.waveforms == 2
        assert lib.stored() == {"a": STORED_READY, "b": STORED_READY}
        assert sorted(lib.decoder.names()) == ["a", "a", "b", "b"]
        runs = analysis_jobs(store)
        assert runs[-1].state == JobState.SUCCEEDED

    def test_while_paused_the_store_stays_empty(self, lib, engine):
        store, analysis = engine
        self.analysed(lib, engine, "a")
        analysis.pause()
        jobs_before = len(analysis_jobs(store))

        analysis.delete_data()
        settle(store)

        assert lib.stored() == {}
        assert len(analysis_jobs(store)) == jobs_before
        assert analysis.status().state == ANALYSIS_PAUSED

    def test_a_running_job_stops_first_and_nothing_lands_after(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        lib.add("b")
        gate = Gate()
        lib.decoder.default = gate
        job = analysis.start("test")
        assert gate.entered.wait(TIMEOUT)
        # Paused in the settings only, so the run is not stopped by a pause and
        # nothing starts after the deletion: what the store holds afterwards is
        # only what landed after it.
        analysis._settings.set_paused(True)
        results: List[object] = []
        deleting = threading.Thread(
            target=lambda: results.append(analysis.delete_data())
        )
        deleting.start()
        time.sleep(0.2)
        waiting = deleting.is_alive()
        gate.release.set()
        deleting.join(TIMEOUT)
        settle(store)

        assert waiting, "the deletion did not wait for the file in flight"
        assert results and results[0].waveforms == 1
        assert lib.stored() == {}
        finished = store.get(job.id)
        assert finished.state == JobState.CANCELLED
        assert finished.error["reason"] == STOP_DATA_DELETED
        assert finished.result["stopped"] == STOP_DATA_DELETED

    def test_nothing_starts_while_the_store_is_emptied(self, lib, engine, monkeypatch):
        store, analysis = engine
        lib.add("a")
        inside, release = threading.Event(), threading.Event()
        clear = lib.store.clear

        def slow_clear():
            inside.set()
            assert release.wait(TIMEOUT)
            return clear()

        monkeypatch.setattr(lib.store, "clear", slow_clear)
        deleting = threading.Thread(target=analysis.delete_data)
        deleting.start()
        assert inside.wait(TIMEOUT)

        started = analysis.start("test")
        requested = analysis.request([lib.id("a")])
        empty_jobs = analysis_jobs(store)
        release.set()
        # Settling only means something once the deletion has started the
        # analysis again: a slow Windows runner took over 15 s to get there.
        deleting.join(4 * TIMEOUT)
        assert not deleting.is_alive()
        settle(store)

        assert started is None and requested is None
        assert empty_jobs == []
        assert lib.stored() == {"a": STORED_READY}

    def test_requests_survive_a_deletion_while_paused(self, lib, engine, monkeypatch):
        store, analysis = engine
        self.analysed(lib, engine, "a", "b")
        analysis.pause()
        inside, release = threading.Event(), threading.Event()
        clear = lib.store.clear

        def slow_clear():
            inside.set()
            assert release.wait(TIMEOUT)
            return clear()

        monkeypatch.setattr(lib.store, "clear", slow_clear)
        deleting = threading.Thread(target=analysis.delete_data)
        deleting.start()
        assert inside.wait(TIMEOUT)
        analysis.request([lib.id("b")])
        release.set()
        deleting.join(TIMEOUT)
        settle(store)

        assert lib.stored() == {"b": STORED_READY}
        assert analysis.status().state == ANALYSIS_PAUSED

    def test_a_store_that_cannot_be_emptied_raises_and_the_analysis_carries_on(
        self, lib, engine, monkeypatch
    ):
        store, analysis = engine
        lib.add("a")

        def broken():
            raise WaveformStoreError(message="disk full", error_code="X")

        monkeypatch.setattr(lib.store, "clear", broken)

        with pytest.raises(WaveformStoreError):
            analysis.delete_data()
        settle(store)

        assert lib.stored() == {"a": STORED_READY}

    def test_the_status_says_what_the_store_takes_on_disk(self, lib, engine):
        _, analysis = engine
        self.analysed(lib, engine, "a")

        size = analysis.status().store_bytes

        assert size == lib.store.disk_bytes() > 0
        assert analysis.status().to_dict()["store_bytes"] == size

    def test_a_status_whose_size_cannot_be_read_still_answers(
        self, lib, engine, monkeypatch
    ):
        _, analysis = engine

        def broken():
            raise OSError("gone")

        monkeypatch.setattr(lib.store, "disk_bytes", broken)

        assert analysis.status().store_bytes == 0

    def test_the_run_it_stopped_says_why_in_activity(self):
        result = AnalysisRunResult(
            trigger="launch", whole_library=True, analysed=3, stopped=STOP_DATA_DELETED
        )

        assert result.summary_line() == (
            "Analyzed 3 waveforms; stopped to delete the waveform data"
        )


def test_the_paused_setting_is_read_through_the_coordinator(lib, engine):
    _, analysis = engine
    assert analysis.paused() is False
    analysis.pause()
    assert analysis.paused() is True


class TestTheDetailFill:
    """T4 (ADR-011): a cache fill on one worker, not a job."""

    def detail_of(self, lib, name: str):
        return lib.store.get_detail(
            str(lib.path(name)), lib.waveforms.analysis_version, 1
        )

    def test_it_makes_the_detail_and_the_overview_from_one_decode(self, lib, engine):
        store, analysis = engine
        lib.add("a")

        assert analysis.request_detail(lib.id("a")) is True
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

        assert lib.decoder.names() == ["a"]
        assert lib.stored() == {"a": STORED_READY}

    def test_it_is_not_a_job(self, lib, engine):
        store, analysis = engine
        lib.add("a")

        analysis.request_detail(lib.id("a"))
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

        assert store.list_all() == []
        assert lib.events() == []

    def test_it_runs_while_the_analysis_is_paused(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        analysis.pause()

        assert analysis.request_detail(lib.id("a")) is True
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

        assert analysis.status().paused is True
        assert analysis_jobs(store) == []

    def test_it_says_when_a_track_is_in_flight(self, lib, engine):
        _, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate

        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)

        assert analysis.detail_in_flight(lib.id("a")) is True
        assert analysis.detail_in_flight(999) is False
        gate.release.set()
        wait_for(lambda: not analysis.detail_in_flight(lib.id("a")), "the end")

    def test_the_same_track_asked_twice_is_one_decode(self, lib, engine):
        _, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate

        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)
        assert analysis.request_detail(lib.id("a")) is True
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")
        wait_for(lambda: not analysis.detail_in_flight(lib.id("a")), "the end")

        assert lib.decoder.names() == ["a"]

    def test_a_prepare_ahead_request_makes_the_detail_when_idle(self, lib, engine):
        _, analysis = engine
        lib.add("a")

        assert analysis.request_detail(lib.id("a"), low=True) is True
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

    def test_a_prepare_ahead_request_is_turned_away_while_a_decode_is_going(
        self, lib, engine
    ):
        _, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)

        assert analysis.request_detail(lib.id("b"), low=True) is False
        assert analysis.detail_in_flight(lib.id("b")) is False
        gate.release.set()
        wait_for(lambda: not analysis.detail_in_flight(lib.id("a")), "the end")

    def test_a_newer_prepare_ahead_request_replaces_a_low_decode_in_flight(
        self, lib, engine
    ):
        _, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"), low=True)
        assert gate.entered.wait(TIMEOUT)

        assert analysis.request_detail(lib.id("b"), low=True) is True
        with analysis._lock:
            assert analysis._detail_run.cancelled.is_set()
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "b") is not None, "the newest guess")

    def test_a_newer_prepare_ahead_request_replaces_a_queued_low_one(self, lib, engine):
        _, analysis = engine
        for name in ("b", "c"):
            lib.add(name)
        # Hold the worker back so the first request stays queued.
        analysis._detail_blocked = lambda: True

        assert analysis.request_detail(lib.id("b"), low=True) is True
        assert analysis.request_detail(lib.id("c"), low=True) is True
        with analysis._lock:
            assert analysis._detail_queued == lib.id("c")
            assert analysis._detail_queued_low is True

    def test_a_prepare_ahead_request_never_cancels_a_wanted_decode(self, lib, engine):
        _, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)
        assert analysis.request_detail(lib.id("b"), low=True) is False
        with analysis._lock:
            assert not analysis._detail_run.cancelled.is_set()
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the wanted one")

    def test_a_prepare_ahead_request_never_replaces_a_wanted_one_in_the_queue(
        self, lib, engine
    ):
        _, analysis = engine
        for name in ("a", "b", "c"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)
        analysis.request_detail(lib.id("b"))
        assert analysis.request_detail(lib.id("c"), low=True) is False
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "b") is not None, "the wanted one")
        wait_for(lambda: not analysis.detail_in_flight(lib.id("b")), "the end")

        assert self.detail_of(lib, "c") is None

    def test_a_wanted_request_cancels_a_prepare_ahead_decode_of_another_track(
        self, lib, engine
    ):
        _, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"), low=True)
        assert gate.entered.wait(TIMEOUT)
        analysis.request_detail(lib.id("b"))
        with analysis._lock:
            assert analysis._detail_run.cancelled.is_set()
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "b") is not None, "the wanted one")

    def test_a_wanted_request_for_the_same_track_keeps_the_decode(self, lib, engine):
        _, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"), low=True)
        assert gate.entered.wait(TIMEOUT)
        assert analysis.request_detail(lib.id("a")) is True
        with analysis._lock:
            assert not analysis._detail_run.cancelled.is_set()
            assert analysis._detail_run.low is False
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

    def test_a_newer_request_replaces_a_queued_one_and_the_running_one_finishes(
        self, lib, engine
    ):
        _, analysis = engine
        for name in ("a", "b", "c"):
            lib.add(name)
        gate = Gate()
        lib.decoder.answers[str(lib.path("a"))] = gate

        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)
        analysis.request_detail(lib.id("b"))
        analysis.request_detail(lib.id("c"))
        assert analysis.detail_in_flight(lib.id("b")) is False
        gate.release.set()
        wait_for(lambda: self.detail_of(lib, "c") is not None, "the newest")
        wait_for(lambda: not analysis.detail_in_flight(lib.id("c")), "the end")

        assert lib.decoder.names() == ["a", "c"]
        assert self.detail_of(lib, "a") is not None
        assert self.detail_of(lib, "b") is None

    @pytest.mark.parametrize("busy", STEPS_ASIDE_FOR)
    def test_it_waits_for_a_job_it_gives_way_to(self, lib, engine, busy):
        store, analysis = engine
        lib.add("a")
        done = hold(store, busy)

        assert analysis.request_detail(lib.id("a")) is True
        time.sleep(0.3)
        assert lib.decoder.opened == []
        assert analysis.detail_in_flight(lib.id("a")) is True

        done.set()
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

    def test_it_waits_for_the_last_of_two_such_jobs(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        first = hold(store, JOB_TYPE_TAG_WRITE)
        second = hold(store, JOB_TYPE_FILE_CHECK)
        analysis.request_detail(lib.id("a"))

        first.set()
        time.sleep(0.3)
        assert lib.decoder.opened == []
        second.set()
        wait_for(lambda: self.detail_of(lib, "a") is not None, "the detail")

    def test_it_cancels_a_decode_already_going_for_a_job_that_starts(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate
        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)
        run = analysis._detail_run
        assert run is not None and not run.cancelled.is_set()

        done = hold(store, JOB_TYPE_TAG_WRITE)
        wait_for(lambda: run.cancelled.is_set(), "the cancel")
        gate.release.set()
        done.set()

    def test_a_crashed_worker_is_replaced_by_the_next_request(
        self, lib, engine, monkeypatch
    ):
        _, analysis = engine
        lib.add("a")
        lib.add("b")

        def boom(run):
            raise RuntimeError("boom")

        original = analysis._make_detail
        monkeypatch.setattr(analysis, "_make_detail", boom)
        analysis.request_detail(lib.id("a"))
        wait_for(lambda: analysis._detail_worker is None, "the worker to end")

        monkeypatch.setattr(analysis, "_make_detail", original)
        analysis.request_detail(lib.id("b"))
        wait_for(lambda: self.detail_of(lib, "b") is not None, "the next detail")

    def test_it_refuses_without_a_decoder_or_a_track_id(self, lib, engine):
        _, analysis = engine
        lib.add("a")

        assert analysis.request_detail(0) is False
        assert analysis.request_detail(True) is False
        lib.decoder_path = None
        assert analysis.request_detail(lib.id("a")) is False
        assert lib.decoder.opened == []

    def test_a_failure_does_not_stop_the_worker(self, lib, engine):
        _, analysis = engine
        lib.add("a")
        lib.add("b")
        lib.decoder.answers[str(lib.path("a"))] = RuntimeError("boom")

        analysis.request_detail(lib.id("a"))
        wait_for(lambda: not analysis.detail_in_flight(lib.id("a")), "the failure")
        analysis.request_detail(lib.id("b"))
        wait_for(lambda: self.detail_of(lib, "b") is not None, "the next detail")

    def test_delete_data_drops_what_is_queued_cancels_the_decode_and_waits(
        self, lib, engine
    ):
        from cuepoint.services.waveform_service import WaveformService

        store, analysis = engine
        for name in ("a", "b"):
            lib.add(name)
        entered = threading.Event()
        opened: List[str] = []

        def decode(source, decoder, cancel):
            opened.append(Path(source).name)
            entered.set()
            deadline = time.monotonic() + TIMEOUT
            while time.monotonic() < deadline:
                if cancel is not None and cancel():
                    raise DecodeCancelled()
                time.sleep(0.01)
            raise AssertionError("never cancelled")

        service = WaveformService(
            lib.files,
            lib.store,
            decoder=lambda: lib.decoder_path,
            decode_file=decode,
        )
        own_store = JobStore()
        cancelling = bind(
            own_store, service=lambda: lib.analysis, detail_service=lambda: service
        )
        cancelling.request_detail(lib.id("a"))
        assert entered.wait(TIMEOUT)
        cancelling.request_detail(lib.id("b"))

        deleted = cancelling.delete_data(wait_seconds=TIMEOUT)

        assert deleted.waveforms == 0
        assert opened == ["a"]
        assert cancelling.detail_in_flight(lib.id("a")) is False
        assert cancelling.detail_in_flight(lib.id("b")) is False
        assert lib.store.detail_count() == 0

    def test_delete_data_cancels_the_analysis_before_waiting_for_the_detail(
        self, lib, engine
    ):
        import types

        _, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate
        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)
        order: List[str] = []
        ended = threading.Event()
        ended.set()
        analysis._job = object()
        analysis._control = types.SimpleNamespace(
            owed=None, stop=None, ended=ended, whole=False
        )
        analysis._request_cancel = lambda job: order.append("cancel")
        run = analysis._detail_run

        def waiting(timeout=None):
            order.append("wait")
            gate.release.set()
            return True

        run.ended = types.SimpleNamespace(wait=waiting, set=run.ended.set)

        try:
            analysis.delete_data(wait_seconds=TIMEOUT)
        finally:
            analysis._job = None
            analysis._control = None

        assert order[:2] == ["cancel", "wait"]

    def test_nothing_is_written_after_the_store_is_emptied(self, lib, engine):
        store, analysis = engine
        lib.add("a")
        gate = Gate()
        lib.decoder.default = gate
        analysis.request_detail(lib.id("a"))
        assert gate.entered.wait(TIMEOUT)

        done = threading.Event()

        def deleting() -> None:
            analysis.delete_data(wait_seconds=TIMEOUT)
            done.set()

        threading.Thread(target=deleting, daemon=True).start()
        time.sleep(0.2)
        assert not done.is_set(), "the deletion did not wait for the decode"
        gate.release.set()
        assert done.wait(TIMEOUT)
        settle(store)

        assert lib.store.detail_count() <= 1
