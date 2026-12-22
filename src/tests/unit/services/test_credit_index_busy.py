"""The credit-index rebuild waits for a busy library instead of failing (X4)."""

from __future__ import annotations

import sqlite3

import pytest

from cuepoint.services import busy_wait
from cuepoint.services.credit_index_service import CreditIndexService


class _Credits:
    def __init__(self, refusals: int) -> None:
        self.refusals = refusals
        self.built = None
        self.left = 3

    def track_count(self) -> int:
        return 3

    def rebuild_chunk(self, after_id: int, limit: int):
        if self.refusals:
            self.refusals -= 1
            raise sqlite3.OperationalError("database is locked")
        read, self.left = self.left, 0
        return after_id + read, read

    def mark_built(self, version, stamp) -> None:
        self.built = version


def test_a_busy_chunk_is_tried_again(monkeypatch):
    monkeypatch.setattr(busy_wait, "BACKGROUND_INTERVAL_SECONDS", 0.001)
    credits = _Credits(refusals=2)
    result = CreditIndexService(credits, chunk_size=10).rebuild()
    assert result.tracks == 3
    assert credits.built is not None


def test_a_busy_chunk_fails_once_the_patience_runs_out(monkeypatch):
    monkeypatch.setattr(busy_wait, "BACKGROUND_INTERVAL_SECONDS", 0.001)
    monkeypatch.setattr(busy_wait, "BACKGROUND_PATIENCE_SECONDS", 0.01)
    with pytest.raises(sqlite3.OperationalError):
        CreditIndexService(_Credits(refusals=10**9), chunk_size=10).rebuild()


def test_recording_the_version_is_tried_again_while_busy(monkeypatch):
    monkeypatch.setattr(busy_wait, "BACKGROUND_INTERVAL_SECONDS", 0.001)

    class _BusyMark(_Credits):
        mark_refusals = 2

        def mark_built(self, version, stamp) -> None:
            if self.mark_refusals:
                self.mark_refusals -= 1
                raise sqlite3.OperationalError("database is locked")
            super().mark_built(version, stamp)

    credits = _BusyMark(refusals=0)
    CreditIndexService(credits, chunk_size=10).rebuild()
    assert credits.built is not None
