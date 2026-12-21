"""A test's ``LoggingService`` must not change logging for the tests after it.

``LoggingService`` turns the ``cuepoint`` logger's propagation off for the whole
process. Before ``conftest.py`` restored that logger after every test, a test
that asserted a ``cuepoint.*`` warning with ``caplog`` failed whenever one of
the 55 tests constructing a ``LoggingService`` ran before it: the full suite
failed ``test_audio_decode``'s loudness warning test, which passed alone.

The two tests run in file order: the first leaves the logger as a
``LoggingService`` does, the second needs it as it was.
"""

from __future__ import annotations

import logging

import pytest

from cuepoint.services.logging_service import LoggingService

pytestmark = pytest.mark.unit


def test_a_logging_service_turns_the_cuepoint_loggers_propagation_off():
    LoggingService(enable_file_logging=False, enable_console_logging=False)
    assert logging.getLogger("cuepoint").propagate is False


def test_the_next_test_still_hears_cuepoint_warnings(caplog):
    with caplog.at_level("WARNING", logger="cuepoint.data.audio_decode"):
        logging.getLogger("cuepoint.data.audio_decode").warning("heard")
    assert [r.message for r in caplog.records] == ["heard"]


def test_a_default_logging_service_writes_to_the_shared_logs_dir(tmp_path, monkeypatch):
    """A default ``LoggingService`` writes to ``AppPaths.logs_dir()`` (S5), which ``conftest.py``
    redirects, so a test that builds one never touches a developer's real ``cuepoint.log``
    (it once wrote ``~/.cuepoint/logs`` and ignored ``CUEPOINT_HOME``)."""
    from cuepoint.utils.paths import AppPaths

    logs = tmp_path / "Logs"
    monkeypatch.setattr(AppPaths, "logs_dir", staticmethod(lambda: logs))
    service = LoggingService(enable_console_logging=False, logger_name="cuepoint.iso")
    try:
        assert service.get_log_path() == logs / "cuepoint.log"
    finally:
        for handler in list(service.logger.handlers):
            handler.close()
            service.logger.removeHandler(handler)
