"""U2: a playlist tree nested more than 1000 folders deep can be imported again."""

from __future__ import annotations

from pathlib import Path

import pytest

from cuepoint.persistence.library_source_repository import LibrarySourceRepository
from cuepoint.persistence.playlist_repository import PlaylistRepository
from cuepoint.persistence.track_repository import TrackRepository
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.library_import_service import LibraryImportService
from cuepoint.services.migration_runner import MigrationRunner

DEPTH = 1100


def _export(tmp_path: Path) -> str:
    opens = "".join(f'<NODE Name="F{i}" Type="0" Count="1">' for i in range(DEPTH))
    closes = "</NODE>" * DEPTH
    path = tmp_path / "collection.xml"
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">\n'
        '<COLLECTION Entries="1">'
        '<TRACK TrackID="1" Name="T" Artist="A" Location="file://localhost/m/1.mp3"/>'
        "</COLLECTION>\n"
        f'<PLAYLISTS><NODE Name="ROOT" Type="0" Count="1">{opens}'
        '<NODE Name="P" Type="1" KeyType="0" Entries="1"><TRACK Key="1"/></NODE>'
        f"{closes}</NODE></PLAYLISTS>\n</DJ_PLAYLISTS>\n",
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


def test_a_deep_tree_can_be_imported_a_second_time(tmp_path, service):
    xml = _export(tmp_path)
    service.import_rekordbox_xml(xml)  # first import: table empty, fine
    service.import_rekordbox_xml(xml)  # re-import: DELETE cascades 1100 levels
