"""Y1: an unquoted audio path in a log line must not reach an error report via a step."""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

import pytest

pytest.importorskip("sentry_sdk")

import sentry_sdk  # noqa: E402

from cuepoint.services.tag_write_service import TagWriteService  # noqa: E402
from cuepoint.engine.reporting_api import REPORTING_ENV, set_reporting_enabled  # noqa: E402
from cuepoint.reporting import engine_reporting  # noqa: E402
from cuepoint.reporting.gated_transport import GatedHttpTransport  # noqa: E402
from cuepoint.reporting.scrub import ScrubContext  # noqa: E402

FAKE_DSN = "https://public@example.invalid/1"
SECRET_ARTIST = "Quartz Hollow"
SECRET_TITLE = "Midnight Zebra Anthem"


class _Recorder(GatedHttpTransport):
    events: list[dict[str, Any]] = []
    lock = threading.Lock()

    def _send_request(self, body, headers, endpoint_type, envelope=None):  # type: ignore[no-untyped-def]
        for item in envelope.items if envelope is not None else []:
            if item.type == "event":
                with self.lock:
                    self.events.append(item.payload.json)


@pytest.fixture
def reporting(monkeypatch, tmp_path):
    monkeypatch.delenv(REPORTING_ENV, raising=False)
    set_reporting_enabled(True)
    _Recorder.events = []
    logger = logging.getLogger("cuepoint")
    saved = (logger.level, logger.propagate, list(logger.handlers))
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.handlers.clear()
    assert engine_reporting.setup_engine_reporting(
        {engine_reporting.DSN_ENV: FAKE_DSN}, transport=_Recorder
    )
    engine_reporting._scrub_context = ScrubContext(
        home=str(tmp_path), user_name="annabel"
    )
    try:
        yield _Recorder
    finally:
        engine_reporting.teardown_engine_reporting()
        set_reporting_enabled(False)
        logger.setLevel(saved[0])
        logger.propagate = saved[1]
        logger.handlers[:] = saved[2]


def test_unreadable_file_in_save_preview_does_not_send_the_track_title(
    reporting, tmp_path
):
    # A track on an external drive whose folder and file names have spaces, as most do.
    folder = tmp_path / "DJ USB" / "Techno"
    folder.mkdir(parents=True)
    track = folder / f"{SECRET_ARTIST} - {SECRET_TITLE}.flac"
    track.write_bytes(b"not really a flac")

    # Save to files' preview reads every planned file; a damaged one is logged at INFO
    # (tag_write_service.py:1971 "[tags] %s: %s", path unquoted) and skipped.
    service = TagWriteService(*([object()] * 7), workers=1)
    assert service._read_quietly(str(track)) is None

    engine_reporting.report_unexpected(RuntimeError("a later, unrelated error"))
    sentry_sdk.flush(timeout=5)

    assert reporting.events, "the later error was reported"
    sent = json.dumps(reporting.events, ensure_ascii=False)
    assert SECRET_TITLE not in sent, (
        "the track title left the machine in a breadcrumb: "
        + next(
            c["message"]
            for c in reporting.events[-1]["breadcrumbs"]["values"]
            if SECRET_TITLE in (c.get("message") or "")
        )
    )
