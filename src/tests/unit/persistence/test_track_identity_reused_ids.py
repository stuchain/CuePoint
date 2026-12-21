"""a Rekordbox renumbering (the DEC-002 case) moves a row to a
different file when the new TrackIDs overlap the old ones.

DEC-002 says the path fallback exists for "Rekordbox database rebuild/repair
changing TrackIDs". A rebuild hands out ids from the same small sequence, so a
renumbered track very often gets an id another track used to hold. resolve_identity
consults TrackID first and never checks the path of the row it hits, so:

* two tracks that swap ids swap rows: every rating, tag, edit, match, note and
  Collection membership attached to row 1 now describes the other file;
* a track whose new id is the old id of a track that left Rekordbox takes that
  departed track's row, and its own row is "unclaimed" and DELETED with all of
  the user's work on it.
"""

from __future__ import annotations

import pytest

from cuepoint.models.library_track import LibraryTrack, is_placeholder_track_id
from cuepoint.persistence.track_repository import TrackRepository
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.migration_runner import MigrationRunner


@pytest.fixture
def repo(tmp_path):
    db = DatabaseService(db_path=tmp_path / "cuepoint.db")
    MigrationRunner(db).migrate()
    yield TrackRepository(db)
    db.close_all()


def t(rb_id, path, title):
    return LibraryTrack(
        rekordbox_track_id=rb_id, title=title, artist="A", file_path=path
    )


def row_for_path(repo, path):
    for r in repo._db.connect().execute("SELECT id, file_path FROM tracks"):
        if r["file_path"] == path:
            return r["id"]
    return None


def test_two_tracks_swapping_trackids_keep_their_rows(repo):
    repo.upsert_many_from_rekordbox(
        [t("1", "/m/a.mp3", "Alpha"), t("2", "/m/b.mp3", "Beta")]
    )
    row_a = row_for_path(repo, "/m/a.mp3")
    row_b = row_for_path(repo, "/m/b.mp3")

    # Rekordbox rebuilt its database: same two files, ids handed out the other way.
    repo.upsert_many_from_rekordbox(
        [t("2", "/m/a.mp3", "Alpha"), t("1", "/m/b.mp3", "Beta")]
    )

    assert row_for_path(repo, "/m/a.mp3") == row_a
    assert row_for_path(repo, "/m/b.mp3") == row_b


def test_renumbered_track_taking_a_removed_tracks_id_keeps_its_own_row(repo):
    repo.upsert_many_from_rekordbox(
        [t("1", "/m/a.mp3", "Alpha"), t("2", "/m/c.mp3", "Gone")]
    )
    row_a = row_for_path(repo, "/m/a.mp3")

    # C left Rekordbox; the rebuild gave Alpha the id 2.
    result = repo.upsert_many_from_rekordbox([t("2", "/m/a.mp3", "Alpha")])

    assert row_for_path(repo, "/m/a.mp3") == row_a
    assert row_a not in result.unclaimed_track_ids


@pytest.mark.parametrize("moved_first", [True, False])
def test_a_moved_track_keeps_its_row_whatever_the_file_order(repo, moved_first):
    repo.upsert_many_from_rekordbox([t("1", "/a.mp3", "Moved")])
    row_moved = row_for_path(repo, "/a.mp3")

    moved = t("1", "/b.mp3", "Moved")
    new = t("3", "/a.mp3", "Brand new")
    repo.upsert_many_from_rekordbox([moved, new] if moved_first else [new, moved])

    assert row_for_path(repo, "/b.mp3") == row_moved
    assert row_for_path(repo, "/a.mp3") != row_moved


def untagged(rb_id, path):
    return LibraryTrack(rekordbox_track_id=rb_id, title="", artist="", file_path=path)


def test_untagged_tracks_swapping_trackids_keep_their_files(repo):
    """With no title/artist/duration to tell them apart, the file decides."""
    repo.upsert_many_from_rekordbox([untagged("1", "/a.mp3"), untagged("2", "/b.mp3")])
    row_a = row_for_path(repo, "/a.mp3")
    row_b = row_for_path(repo, "/b.mp3")

    repo.upsert_many_from_rekordbox([untagged("2", "/a.mp3"), untagged("1", "/b.mp3")])

    assert row_for_path(repo, "/a.mp3") == row_a
    assert row_for_path(repo, "/b.mp3") == row_b


def test_untagged_moved_track_still_keeps_its_row(repo):
    repo.upsert_many_from_rekordbox([untagged("1", "/a.mp3")])
    row_moved = row_for_path(repo, "/a.mp3")

    repo.upsert_many_from_rekordbox([untagged("3", "/a.mp3"), untagged("1", "/b.mp3")])

    assert row_for_path(repo, "/b.mp3") == row_moved


def test_a_row_that_loses_its_trackid_never_shows_the_placeholder(repo):
    """Import (nothing deleted): the old row of 7 is left without any TrackID."""
    repo.upsert_many_from_rekordbox(
        [t("7", "/old.mp3", "Old"), t("12", "/new.mp3", "New")]
    )
    old_row = row_for_path(repo, "/old.mp3")

    repo.upsert_many_from_rekordbox([t("7", "/new.mp3", "New")])

    stored = repo.get(old_row)
    assert stored is not None
    assert is_placeholder_track_id(stored.rekordbox_track_id)
    # The API never shows it as a Rekordbox id.
    from cuepoint.engine.library_api import track_to_dict

    assert track_to_dict(stored)["rekordbox_track_id"] == ""
    assert (
        track_to_dict(repo.get(row_for_path(repo, "/new.mp3")))["rekordbox_track_id"]
        == "7"
    )


def test_refresh_diff_reports_a_swap_as_two_relinks(tmp_path, repo):
    from cuepoint.persistence.library_source_repository import LibrarySourceRepository
    from cuepoint.persistence.playlist_repository import PlaylistRepository
    from cuepoint.services.library_import_service import LibraryImportService

    def xml_for(pairs):
        tracks = "".join(
            f'<TRACK TrackID="{i}" Name="" Artist="" Location="file://localhost{p}"/>'
            for i, p in pairs
        )
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">'
            f'<COLLECTION Entries="{len(pairs)}">{tracks}</COLLECTION>'
            '<PLAYLISTS><NODE Name="ROOT" Type="0" Count="0"></NODE></PLAYLISTS>'
            "</DJ_PLAYLISTS>\n"
        )

    db = repo._db
    service = LibraryImportService(
        repo, PlaylistRepository(db), LibrarySourceRepository(db), db
    )
    xml = tmp_path / "collection.xml"
    xml.write_text(
        xml_for([("1", "/m/a.mp3"), ("2", "/m/b.mp3"), ("3", "/m/gone.mp3")]),
        encoding="utf-8",
    )
    service.import_rekordbox_xml(str(xml))
    row_a = row_for_path(repo, "/m/a.mp3")
    row_b = row_for_path(repo, "/m/b.mp3")
    row_gone = row_for_path(repo, "/m/gone.mp3")

    # The swap, and one track that left Rekordbox.
    xml.write_text(xml_for([("2", "/m/a.mp3"), ("1", "/m/b.mp3")]), encoding="utf-8")
    diff = service.compute_refresh_diff(str(xml), force=True)

    assert diff.relinked.count == 2
    assert diff.changed.count == 0
    assert diff.removed.count == 1
    assert diff.removed_track_ids == [row_gone]

    # The apply deletes exactly the ids the preview named.
    summary = service.apply_refresh(diff, confirm_references=True)
    assert summary.tracks_deleted == 1
    assert row_for_path(repo, "/m/gone.mp3") is None
    assert row_for_path(repo, "/m/a.mp3") == row_a
    assert row_for_path(repo, "/m/b.mp3") == row_b
