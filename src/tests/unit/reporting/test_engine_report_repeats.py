"""A request that keeps failing is reported once, not once per retry (Y2)."""

from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from typing import Any

import pytest

pytest.importorskip("sentry_sdk")

import sentry_sdk  # noqa: E402

from cuepoint.engine import waveform_jobs  # noqa: E402
from cuepoint.engine.jobs import JobStore  # noqa: E402
from cuepoint.engine.reporting_api import REPORTING_ENV, set_reporting_enabled  # noqa: E402
from cuepoint.engine.server import EngineConfig, start_engine_thread  # noqa: E402
from cuepoint.reporting import engine_reporting  # noqa: E402
from cuepoint.reporting.gated_transport import GatedHttpTransport  # noqa: E402
from cuepoint.reporting.scrub import ScrubContext  # noqa: E402

FAKE_DSN = "https://public@example.invalid/1"
TOKEN = "bh-token"
POLLS = 30  # one minute of the renderer's 2 s analysis poll


class _Recorder(GatedHttpTransport):
    events: list[dict[str, Any]] = []
    lock = threading.Lock()

    def _send_request(self, body, headers, endpoint_type, envelope=None):  # type: ignore[no-untyped-def]
        for item in envelope.items if envelope is not None else []:
            if item.type == "event":
                with self.lock:
                    self.events.append(item.payload.json)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.delenv(REPORTING_ENV, raising=False)
    _Recorder.events = []
    assert engine_reporting.setup_engine_reporting(
        {engine_reporting.DSN_ENV: FAKE_DSN}, transport=_Recorder
    )
    engine_reporting._scrub_context = ScrubContext(
        home="/Users/annabel", user_name="annabel"
    )
    port = _free_port()
    server, _thread = start_engine_thread(
        EngineConfig(host="127.0.0.1", port=port, token=TOKEN), store=JobStore()
    )
    set_reporting_enabled(True)
    try:
        yield port
    finally:
        server.shutdown()
        server.server_close()
        engine_reporting.teardown_engine_reporting()
        set_reporting_enabled(False)


def _get(port: int, path: str) -> int:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers={"Authorization": f"Bearer {TOKEN}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        err.read()
        return err.code


def test_a_poll_that_keeps_failing_is_reported_once_not_once_per_poll(
    engine, monkeypatch
):
    def locked(_store: Any) -> Any:
        # A fresh exception per request, as a real failing call raises.
        raise RuntimeError("analysis broke")

    monkeypatch.setattr(waveform_jobs, "analysis_status", locked)
    statuses = {_get(engine, "/api/v1/waveforms/analysis") for _ in range(POLLS)}
    sentry_sdk.flush(timeout=5)
    assert statuses == {500}
    sent = len(_Recorder.events)
    assert sent <= 1, (
        f"{POLLS} polls of the same failure sent {sent} Sentry events "
        f"(first: {json.dumps(_Recorder.events[0].get('exception', {}))[:160]})"
    )


def test_a_different_error_on_the_same_route_is_still_reported(engine, monkeypatch):
    calls = {"n": 0}

    def broken(_store: Any) -> Any:
        calls["n"] += 1
        raise RuntimeError(f"broke in a new way {calls['n'] % 2}")

    monkeypatch.setattr(waveform_jobs, "analysis_status", broken)
    for _ in range(6):
        _get(engine, "/api/v1/waveforms/analysis")
    sentry_sdk.flush(timeout=5)
    assert len(_Recorder.events) == 2


def _raise_here(message: str) -> RuntimeError:
    try:
        raise RuntimeError(message)
    except RuntimeError as exc:
        return exc


def _raise_there(message: str) -> RuntimeError:
    try:
        raise RuntimeError(message)
    except RuntimeError as exc:
        return exc


def test_the_same_failure_in_two_job_types_is_reported_for_each(engine):
    for job_type in ("waveforms", "file_check", "waveforms"):
        engine_reporting.report_unexpected(_raise_here("boom"), job_type=job_type)
    sentry_sdk.flush(timeout=5)
    assert len(_Recorder.events) == 2


def test_the_same_message_from_two_places_is_reported_for_each(engine):
    for make in (_raise_here, _raise_there, _raise_here):
        engine_reporting.report_unexpected(make("boom"), route="/api/v1/x")
    sentry_sdk.flush(timeout=5)
    assert len(_Recorder.events) == 2
