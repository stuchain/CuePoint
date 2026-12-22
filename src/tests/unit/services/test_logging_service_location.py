"""S5: the engine logs where the log viewer, "Clear logs" and the support bundle look."""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

import pytest

from cuepoint.engine.logs_api import get_cuepoint_log_text
from cuepoint.services.logging_service import LoggingService
from cuepoint.utils.paths import AppPaths, cuepoint_home
from cuepoint.utils.privacy import DataDeletionManager


@pytest.fixture
def engine_log(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CUEPOINT_HOME", raising=False)
    logs = tmp_path / "AppLogs"
    monkeypatch.setattr(AppPaths, "logs_dir", staticmethod(lambda: logs))
    logger = logging.getLogger("cuepoint")
    before = list(logger.handlers)
    LoggingService(enable_console_logging=False)
    added = [h for h in logger.handlers if h not in before]
    try:
        yield logs, added
    finally:
        for h in added:
            logger.removeHandler(h)
            h.close()


def _flush(added):
    for h in added:
        h.flush()


def test_engine_log_is_written_to_the_shared_logs_dir(engine_log):
    logs, added = engine_log
    logging.getLogger("cuepoint.engine.server").warning("MARKER-ONE")
    _flush(added)
    assert "MARKER-ONE" in (logs / "cuepoint.log").read_text("utf-8")


def test_viewer_shows_engine_lines_and_the_level_filter_matches(engine_log):
    _, added = engine_log
    logging.getLogger("cuepoint.engine.server").warning("MARKER-TWO")
    logging.getLogger("cuepoint.engine.server").info("MARKER-INFO")
    _flush(added)
    payload = get_cuepoint_log_text(level="WARNING")
    assert "MARKER-TWO" in payload["cuepoint_log"]
    assert "MARKER-INFO" not in payload["cuepoint_log"]


def test_clear_logs_removes_the_engine_log(engine_log):
    logs, added = engine_log
    logging.getLogger("cuepoint.engine.server").warning("MARKER-THREE")
    _flush(added)
    path = logs / "cuepoint.log"
    assert "MARKER-THREE" in path.read_text("utf-8")
    DataDeletionManager.clear_logs()
    assert not (path.exists() and "MARKER-THREE" in path.read_text("utf-8"))
    # The engine keeps running: its next line lands in a fresh log, not a deleted file.
    logging.getLogger("cuepoint.engine.server").warning("MARKER-AFTER")
    _flush(added)
    text = path.read_text("utf-8")
    assert "MARKER-AFTER" in text and "MARKER-THREE" not in text


def test_clear_logs_closes_the_open_handler_stream_first(engine_log, monkeypatch):
    """Windows cannot delete a file the engine holds open: the stream must be closed first."""
    logs, added = engine_log
    logging.getLogger("cuepoint.engine.server").warning("MARKER-WIN")
    _flush(added)
    open_at_unlink: list[bool] = []
    real_unlink = Path.unlink

    def strict_unlink(self, *a, **k):
        if self.name == "cuepoint.log":
            open_at_unlink.extend(h.stream is not None for h in added)
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", strict_unlink)
    DataDeletionManager.clear_logs()
    assert open_at_unlink and not any(open_at_unlink)


def test_old_log_folder_is_deleted_once(engine_log, tmp_path):
    # engine_log already started a service; start another with an old folder present.
    old = cuepoint_home() / "logs"
    old.mkdir(parents=True)
    (old / "cuepoint.log").write_text("old track /Users/x/a b.flac\n", "utf-8")
    (old / "cuepoint.log.1").write_text("older\n", "utf-8")
    logger = logging.getLogger("cuepoint")
    before = list(logger.handlers)
    try:
        LoggingService(enable_console_logging=False)
        assert not old.exists()
    finally:
        for h in [h for h in logger.handlers if h not in before]:
            logger.removeHandler(h)
            h.close()


def test_old_log_folder_keeps_files_that_are_not_ours(engine_log):
    old = cuepoint_home() / "logs"
    old.mkdir(parents=True)
    (old / "cuepoint.log").write_text("x\n", "utf-8")
    (old / "notes.txt").write_text("keep\n", "utf-8")
    logger = logging.getLogger("cuepoint")
    before = list(logger.handlers)
    try:
        LoggingService(enable_console_logging=False)
        assert not (old / "cuepoint.log").exists()
        assert (old / "notes.txt").exists()
    finally:
        for h in [h for h in logger.handlers if h not in before]:
            logger.removeHandler(h)
            h.close()


def test_explicit_log_dir_does_not_touch_the_old_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    # Windows reads the home from USERPROFILE; without it the runner's real ~/.cuepoint is used.
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("CUEPOINT_HOME", raising=False)
    old = cuepoint_home() / "logs"
    old.mkdir(parents=True)
    (old / "cuepoint.log").write_text("x\n", "utf-8")
    logger = logging.getLogger("cuepoint")
    before = list(logger.handlers)
    try:
        LoggingService(log_dir=Path(tmp_path / "custom"), enable_console_logging=False)
        assert (old / "cuepoint.log").exists()
    finally:
        for h in [h for h in logger.handlers if h not in before]:
            logger.removeHandler(h)
            h.close()
