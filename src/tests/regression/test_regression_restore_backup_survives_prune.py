"""Bughunt D: restoring a backup that the restore's own safety copy prunes.

``restore`` verifies the chosen backup, then takes a ``pre-restore`` safety copy
through ``create_backup``, which calls ``prune()``. When the chosen backup is
past the retention cap (``backup.keep`` was lowered, or copies were added to
the folder), the prune deletes it. ``sqlite3.connect(source)`` then *creates* an
empty database at that path, which passes ``quick_check``, and the empty file is
swapped in as the library.
"""

from __future__ import annotations

import os
import sqlite3

import pytest

from cuepoint.models.library_track import LibraryTrack
from cuepoint.persistence.track_repository import TrackRepository
from cuepoint.services.backup_service import BackupService
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.migration_runner import MigrationRunner


class _Config:
    def __init__(self, keep: int) -> None:
        self.values = {"backup.keep": keep}

    def get(self, key):
        return self.values.get(key)


@pytest.fixture
def db(tmp_path):
    service = DatabaseService(db_path=tmp_path / "cuepoint.db")
    MigrationRunner(service).migrate()
    yield service
    service.close_all()


def _add(db, tid):
    TrackRepository(db).add(
        LibraryTrack(
            rekordbox_track_id=tid, title=tid, artist="A", file_path=f"/m/{tid}.mp3"
        )
    )


def test_restoring_a_backup_past_the_cap_does_not_empty_the_library(db):
    config = _Config(keep=5)
    backups = BackupService(database_service=db, config_service=config)
    _add(db, "1")
    infos = [backups.create_backup() for _ in range(4)]
    # Make the mtime order unambiguous: infos[0] is the oldest.
    for age, info in enumerate(reversed(infos)):
        stamp = 1_700_000_000 + (len(infos) - age) * 100
        os.utime(info.path, (stamp, stamp))
    oldest = infos[0].path
    _add(db, "2")

    config.values["backup.keep"] = 2  # the user lowers the cap in config.yaml

    backups.restore(oldest)

    tracks = TrackRepository(db).list_all()
    assert [t.rekordbox_track_id for t in tracks] == ["1"], (
        "the library was replaced with something other than the chosen backup"
    )


def test_connect_creates_an_empty_db_that_passes_quick_check(tmp_path):
    # The mechanism: a missing path opens as a new, empty, "ok" database.
    path = tmp_path / "gone.db"
    connection = sqlite3.connect(str(path))
    assert connection.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    connection.close()


def test_restoring_a_missing_backup_never_creates_an_empty_library(db, tmp_path):
    from cuepoint.exceptions.cuepoint_exceptions import DatabaseError

    backups = BackupService(database_service=db, config_service=_Config(keep=5))
    _add(db, "1")
    with pytest.raises(DatabaseError):
        backups.restore(tmp_path / "gone.db")
    assert [t.rekordbox_track_id for t in TrackRepository(db).list_all()] == ["1"]
