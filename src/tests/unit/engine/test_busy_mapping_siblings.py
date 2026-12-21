"""J3: a locked library is a 503 LIBRARY_BUSY refusal on Discover, Export,
Statistics and Waveforms, as it is on Clean, Sets and Organization."""

from __future__ import annotations

import sqlite3

import pytest

from cuepoint.engine import (
    discover_api,
    rekordbox_export_api,
    statistics_api,
    waveforms_api,
)

LOCKED = sqlite3.OperationalError("database is locked")


@pytest.mark.parametrize(
    "module", [discover_api, rekordbox_export_api, statistics_api, waveforms_api]
)
def test_locked_database_is_503_library_busy(module):
    status, payload = module.status_for(LOCKED)
    assert (status, payload["error"]["code"]) == (503, "LIBRARY_BUSY")


def test_other_errors_still_500():
    status, payload = discover_api.status_for(RuntimeError("boom"))
    assert (status, payload["error"]["code"]) == (500, "DISCOVER_FAILED")


def test_discover_write_waits_for_a_busy_library(monkeypatch):
    from cuepoint.services import busy_wait

    calls = []

    def flaky(data, job_store):
        calls.append(1)
        if len(calls) < 3:
            raise LOCKED
        return 200, {"ok": True}

    monkeypatch.setitem(
        discover_api._POST_ROUTES, discover_api.FOLLOWS_SEEN_PATH, flaky
    )
    monkeypatch.setattr(busy_wait, "REQUEST_INTERVAL_SECONDS", 0.0)
    assert discover_api.handle_post(
        discover_api.FOLLOWS_SEEN_PATH, b"{}", job_store=None
    ) == (200, {"ok": True})
    assert len(calls) == 3
