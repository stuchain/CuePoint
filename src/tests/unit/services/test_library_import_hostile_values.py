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
