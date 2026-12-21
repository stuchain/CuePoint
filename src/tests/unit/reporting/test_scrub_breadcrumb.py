"""``scrub_breadcrumb``: one breadcrumb through the event rules (REPORT-03)."""

from __future__ import annotations

import copy

from cuepoint.reporting.scrub import ScrubContext, scrub_breadcrumb, scrub_event

CTX = ScrubContext(home="/Users/anna", user_name="anna", tokens=("tok-abcdef",))


def test_message_and_data_are_scrubbed() -> None:
    crumb = {
        "category": "log",
        "level": "info",
        "message": "opened '/Users/anna/Music/House/a.flac' for anna",
        "data": {"track_title": "Secret Song", "count": 3},
    }
    before = copy.deepcopy(crumb)
    out = scrub_breadcrumb(crumb, CTX)
    assert crumb == before, "the input was changed"
    assert out is not None
    assert "anna" not in out["message"]
    assert "/Users" not in out["message"]
    assert out["data"]["track_title"] != "Secret Song"
    assert out["data"]["count"] == 3
    assert out["category"] == "log"


def test_dropped_categories_return_none() -> None:
    for category in ("ui.click", "ui.input", "console"):
        assert scrub_breadcrumb({"category": category, "message": "Track"}, CTX) is None


def test_same_result_as_the_event_rule() -> None:
    crumb = {
        "category": "http",
        "message": "GET /api/v1/jobs/{id} 200 token=tok-abcdef",
        "data": {"route": "/api/v1/jobs/{id}", "status": 200},
    }
    via_event = scrub_event({"breadcrumbs": [crumb]}, CTX)["breadcrumbs"][0]
    assert scrub_breadcrumb(crumb, CTX) == via_event
    assert "tok-abcdef" not in str(scrub_breadcrumb(crumb, CTX))


def test_log_record_values_go_through_the_per_value_rule() -> None:
    """Y1: an unquoted path with spaces in a log line must not keep the artist and title."""
    import logging

    path = "/Volumes/DJ USB/Techno/Quartz Hollow - Midnight Zebra Anthem.flac"
    record = logging.LogRecord(
        "cuepoint",
        logging.INFO,
        __file__,
        1,
        "[tags] %s: %s",
        (path, "unreadable"),
        None,
    )
    crumb = {"category": "cuepoint", "level": "info", "message": record.getMessage()}
    out = scrub_breadcrumb(crumb, CTX, record)
    assert out is not None
    assert "Midnight Zebra" not in out["message"]
    assert "Quartz Hollow" not in out["message"]
    assert out["message"].startswith("[tags] ")


def test_log_record_that_cannot_be_rebuilt_keeps_only_the_template() -> None:
    import logging

    record = logging.LogRecord(
        "cuepoint", logging.INFO, __file__, 1, "x %-10s", ("/a b/c d.flac",), None
    )
    crumb = {"category": "cuepoint", "message": record.getMessage()}
    out = scrub_breadcrumb(crumb, CTX, record)
    assert out is not None
    assert "d.flac" not in out["message"] and "c d" not in out["message"]


def _crumb_for(template: str, args: tuple):
    import logging

    record = logging.LogRecord(
        "cuepoint", logging.INFO, __file__, 1, template, args, None
    )
    crumb = {"category": "cuepoint", "message": record.getMessage()}
    return scrub_breadcrumb(crumb, CTX, record)


def test_a_path_object_argument_keeps_the_step_instead_of_dropping_to_the_template() -> (
    None
):
    from pathlib import PurePosixPath

    out = _crumb_for(
        "[tags] reading %s now",
        (PurePosixPath("/Volumes/DJ USB/Quartz Hollow - Midnight Zebra.flac"),),
    )
    assert out is not None
    assert "Midnight Zebra" not in out["message"]
    assert out["message"].startswith("[tags] reading /")
    assert out["message"].endswith(" now")


def test_an_exception_argument_keeps_the_step_and_shows_only_its_class() -> None:
    out = _crumb_for("import failed: %s (retry)", (KeyError("Midnight Zebra"),))
    assert out is not None
    assert "Midnight Zebra" not in out["message"]
    assert "import failed: " in out["message"] and "(retry)" in out["message"]
