"""A saved "In playlist" rule names a Rekordbox playlist by its row
id, and every import/refresh gives every playlist a new id.

``PlaylistRepository.replace_tree`` deletes the whole mirror and re-inserts it
(``id INTEGER PRIMARY KEY AUTOINCREMENT``, m0006), so the ids never come back.
A Smart Collection (or a saved filter / Statistics scope) built on
"In playlist: Warmup" is then refused as broken by ``check_rule_references``:
"names playlist 2, which no longer exists" — after a refresh that changed
nothing at all.
"""

from __future__ import annotations


import pytest

from cuepoint.models.filter_rule import FilterRule, RuleSet
from cuepoint.persistence.library_source_repository import LibrarySourceRepository
from cuepoint.persistence.playlist_repository import PlaylistRepository
from cuepoint.persistence.rule_references import check_rule_references
from cuepoint.persistence.track_repository import TrackRepository
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.library_import_service import LibraryImportService
from cuepoint.services.migration_runner import MigrationRunner

XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">\n'
    '<COLLECTION Entries="1">'
    '<TRACK TrackID="1" Name="T" Artist="A" Location="file://localhost/m/1.mp3"/>'
    "</COLLECTION>\n"
    '<PLAYLISTS><NODE Name="ROOT" Type="0" Count="1">'
    '<NODE Name="Warmup" Type="1" KeyType="0" Entries="1"><TRACK Key="1"/></NODE>'
    "</NODE></PLAYLISTS>\n</DJ_PLAYLISTS>\n"
)


@pytest.fixture
def library(tmp_path):
    db = DatabaseService(db_path=tmp_path / "cuepoint.db")
    MigrationRunner(db).migrate()
    playlists = PlaylistRepository(db)
    service = LibraryImportService(
        TrackRepository(db), playlists, LibrarySourceRepository(db), db
    )
    yield db, playlists, service
    db.close_all()


def test_an_in_playlist_rule_survives_an_unchanged_refresh(tmp_path, library):
    db, playlists, service = library
    xml = tmp_path / "collection.xml"
    xml.write_text(XML, encoding="utf-8")
    service.import_rekordbox_xml(str(xml))

    warmup = playlists.find_by_path("ROOT/Warmup") or next(
        p for p in playlists.list_all() if p.name == "Warmup"
    )
    rules = RuleSet(
        rules=(
            FilterRule(
                field="in_playlist",
                operator="any_of",
                value=[{"kind": "playlist", "id": warmup.id}],
            ),
        )
    )
    check_rule_references(db.connect(), rules)  # valid when saved

    service.import_rekordbox_xml(str(xml))  # the same file again (a refresh)

    check_rule_references(db.connect(), rules)


def test_a_folder_replacing_a_playlist_does_not_inherit_its_number(tmp_path, library):
    db, playlists, service = library
    xml = tmp_path / "collection.xml"
    xml.write_text(XML, encoding="utf-8")
    service.import_rekordbox_xml(str(xml))
    warmup = next(p for p in playlists.list_all() if p.name == "Warmup")

    # The same name is now a folder, not a playlist.
    xml.write_text(
        XML.replace(
            '<NODE Name="Warmup" Type="1" KeyType="0" Entries="1"><TRACK Key="1"/></NODE>',
            '<NODE Name="Warmup" Type="0" Count="0"></NODE>',
        ),
        encoding="utf-8",
    )
    service.import_rekordbox_xml(str(xml))

    folder = next(p for p in playlists.list_all() if p.name == "Warmup")
    assert folder.id != warmup.id
