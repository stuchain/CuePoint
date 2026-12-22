"""CLI result CSVs store text that starts like a formula as text (K2)."""

from __future__ import annotations

from cuepoint.models.result import TrackResult
from cuepoint.services.output_writer import (
    append_rows_to_main_csv,
    load_processed_track_keys,
    read_csv_skip_comments,
    write_csv_files,
    write_review_candidates_csv,
    write_review_queries_csv,
)

EVIL = '=HYPERLINK("http://x","y")'


def _result(index: int) -> TrackResult:
    return TrackResult(
        playlist_index=index,
        title=EVIL,
        artist="@artist",
        matched=False,
        candidates_data=[{"candidate_title": EVIL, "final_score": "-12.5"}],
        queries_data=[{"search_query_text": "+query", "candidate_count": 0}],
    )


def _cells(path: str) -> list:
    _, rows = read_csv_skip_comments(path)
    return [value for row in rows for value in row.values()]


def test_every_result_csv_neutralises_formulas(tmp_path):
    files = write_csv_files([_result(1)], "out", str(tmp_path))
    append_rows_to_main_csv([_result(2)], files["main"])
    paths = [files[key] for key in ("main", "candidates", "queries", "review")]
    paths.append(write_review_candidates_csv([_result(1)], {1}, "x", str(tmp_path)))
    paths.append(write_review_queries_csv([_result(1)], {1}, "x", str(tmp_path)))
    for path in paths:
        cells = _cells(path)
        assert not [c for c in cells if c.startswith(("=", "@", "+"))], path
    assert f"'{EVIL}" in _cells(files["main"])
    # A negative number is not a formula and stays a number.
    assert "-12.5" in _cells(files["candidates"])


def test_incremental_keys_read_the_original_text_back(tmp_path):
    files = write_csv_files([_result(1)], "out", str(tmp_path))
    assert load_processed_track_keys(files["main"]) == {(1, EVIL, "@artist")}
