"""X2: every processing failure the CLI reports exits non-zero, with its own message."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from cuepoint.cli.cli_processor import CLIProcessor
from cuepoint.compat.gui_types import ErrorType, ProcessingError
from cuepoint.services import processor_service


def _processor() -> CLIProcessor:
    return CLIProcessor.__new__(CLIProcessor)


def test_cli_and_processor_service_share_one_processing_error():
    from cuepoint.cli import cli_processor

    assert cli_processor.ProcessingError is processor_service.ProcessingError


@pytest.mark.parametrize(
    "error_type",
    [
        ErrorType.FILE_NOT_FOUND,
        ErrorType.PLAYLIST_NOT_FOUND,
        ErrorType.XML_PARSE_ERROR,
        ErrorType.PROCESSING_ERROR,
    ],
)
def test_processing_error_exits_one(error_type, capsys):
    cli = _processor()
    cli.logging_service = MagicMock()
    with pytest.raises(SystemExit) as stop:
        cli._handle_processing_error(
            ProcessingError(error_type, "boom"), "nope.xml", "P"
        )
    assert stop.value.code == 1
    assert "XML Parsing Error" not in capsys.readouterr().err


def test_unexpected_error_exits_one():
    cli = _processor()
    cli.logging_service = MagicMock()
    with pytest.raises(SystemExit) as stop:
        cli._handle_processing_error(RuntimeError("x"), "a.xml", "P")
    assert stop.value.code == 1
