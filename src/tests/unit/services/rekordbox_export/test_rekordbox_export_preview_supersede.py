#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Regression for PYTHON-1P: export previews piled up until memory ran out.

The export dialog asks for a preview 150 ms after every tick, and drops the
answer to an older question. Each preview read the whole Rekordbox XML, and
nothing stopped one nobody would read: a user ticking through playlists left
dozens running at once, each holding its own copy of the file, until the engine
raised ``MemoryError``. Now one preview runs at a time, and a newer one stops
the one before it.
"""

from __future__ import annotations

import threading
import time
from typing import Any, List

import pytest

from cuepoint.data.rekordbox_export import ExportCancelled
from cuepoint.services import rekordbox_export_service as module
from cuepoint.services.rekordbox_export_service import PreviewSuperseded

pytestmark = pytest.mark.unit

WAIT = 5.0


class _Gate:
    """A stand-in for the file read: holds the first preview until it is told to stop."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.calls = 0
        self.running = 0
        self.most_at_once = 0
        self.first_started = threading.Event()
        self.lock = threading.Lock()

    def __call__(self, *args: Any, should_cancel: Any = None, **kwargs: Any) -> Any:
        with self.lock:
            self.calls += 1
            first = self.calls == 1
            self.running += 1
            self.most_at_once = max(self.most_at_once, self.running)
        try:
            if first:
                self.first_started.set()
                deadline = time.monotonic() + WAIT
                while not (should_cancel is not None and should_cancel()):
                    if time.monotonic() > deadline:
                        raise AssertionError("the older preview was never stopped")
                    time.sleep(0.01)
                raise ExportCancelled("tracks")
            return self.real(*args, should_cancel=should_cancel, **kwargs)
        finally:
            with self.lock:
                self.running -= 1


def test_a_newer_preview_stops_the_older_and_answers(service, monkeypatch):
    gate = _Gate(module.plan_collection_xml)
    monkeypatch.setattr(module, "plan_collection_xml", gate)

    outcome: List[BaseException] = []

    def older() -> None:
        try:
            service.preview()
        except BaseException as exc:  # noqa: BLE001 — the test reads what it was
            outcome.append(exc)

    thread = threading.Thread(target=older)
    thread.start()
    assert gate.first_started.wait(WAIT)

    answer = service.preview()
    thread.join(WAIT)

    assert not thread.is_alive()
    assert answer.track_count >= 0
    assert len(outcome) == 1 and isinstance(outcome[0], PreviewSuperseded)
    # One copy of the file at a time: the newer read waited for the older to stop.
    assert gate.most_at_once == 1


def test_a_preview_alone_is_not_stopped(service):
    assert service.preview().track_count >= 0
    assert service.preview().track_count >= 0
