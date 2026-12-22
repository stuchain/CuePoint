"""D4: one odd number or a repeated TrackID does not fail a whole import."""

from __future__ import annotations

from pathlib import Path

import pytest

from cuepoint.persistence.library_source_repository import LibrarySourceRepository
from cuepoint.persistence.playlist_repository import PlaylistRepository
from cuepoint.persistence.track_repository import TrackRepository
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.library_import_service import LibraryImportService
from cuepoint.services.migration_runner import MigrationRunner


def _export(tmp_path: Path, rows: str, count: int) -> str:
    path = tmp_path / "collection.xml"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">\n'
        f'<COLLECTION Entries="{count}">\n{rows}\n</COLLECTION>\n'
        '<PLAYLISTS><NODE Name="ROOT" Type="0" Count="0"/></PLAYLISTS>\n'
        "</DJ_PLAYLISTS>\n",
        encoding="utf-8",
    )
    return str(path)


@pytest.fixture
def service(tmp_path):
    db = DatabaseService(db_path=tmp_path / "cuepoint.db")
    MigrationRunner(db).migrate()
    yield LibraryImportService(
        TrackRepository(db), PlaylistRepository(db), LibrarySourceRepository(db), db
    )
    db.close_all()


GOOD = '<TRACK TrackID="1" Name="Good" Artist="A" Location="file://localhost/m/1.mp3"/>'


@pytest.mark.parametrize(
    "attr",
    [
        'PlayCount="1e999"',  # int(float("inf")) -> OverflowError, not caught
        'BitRate="99999999999999999999"',  # too large for SQLite INTEGER
    ],
)
def test_one_odd_numeric_attribute_does_not_fail_the_import(tmp_path, service, attr):
    bad = f'<TRACK TrackID="2" Name="Bad" Artist="B" {attr} Location="file://localhost/m/2.mp3"/>'
    xml = _export(tmp_path, GOOD + "\n" + bad, 2)
    summary = service.import_rekordbox_xml(xml)
    assert summary.tracks_inserted == 2


def test_repeated_track_id_does_not_fail_the_import(tmp_path, service):
    dup = '<TRACK TrackID="1" Name="Copy" Artist="A" Location="file://localhost/m/1b.mp3"/>'
    xml = _export(tmp_path, GOOD + "\n" + dup, 2)
    summary = service.import_rekordbox_xml(xml)
    assert summary.track_count == 1


def _with_cue(path: str, start: str) -> str:
    return (
        f'<TRACK TrackID="1" Name="At {start}" Artist="A" '
        f'Location="file://localhost{path}">'
        f'<POSITION_MARK Name="c" Type="0" Start="{start}" Num="0"/></TRACK>'
    )


def test_a_repeated_track_id_gives_the_kept_file_its_own_cues(tmp_path, service):
    xml = _export(
        tmp_path,
        _with_cue("/m/first.mp3", "1.000") + "\n" + _with_cue("/m/copy.mp3", "9.000"),
        2,
    )

    summary = service.import_rekordbox_xml(xml)

    assert summary.track_count == 1
    rows = (
        service._db.connect()
        .execute(
            "SELECT t.file_path, c.start_ms FROM track_cues c "
            "JOIN tracks t ON t.id = c.track_id"
        )
        .fetchall()
    )
    assert [(Path(r[0]).name, r[1]) for r in rows] == [("first.mp3", 1000)]


def test_a_repeated_track_id_is_not_previewed_as_an_added_track(tmp_path, service):
    first = _with_cue("/m/first.mp3", "1.000")
    service.import_rekordbox_xml(_export(tmp_path, first, 1))
    xml = _export(tmp_path, first + "\n" + _with_cue("/m/copy.mp3", "9.000"), 2)

    diff = service.compute_refresh_diff(xml)

    assert diff.added.count == 0
    assert diff.marks_changed == 0
