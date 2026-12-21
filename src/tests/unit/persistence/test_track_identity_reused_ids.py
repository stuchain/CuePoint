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

from cuepoint.models.library_track import LibraryTrack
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
