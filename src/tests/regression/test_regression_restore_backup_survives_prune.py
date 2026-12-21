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
from pathlib import PurePosixPath, PureWindowsPath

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


def test_restoring_a_backup_that_vanishes_after_the_check_never_creates_a_library(
    db, tmp_path, monkeypatch
):
    from cuepoint.exceptions.cuepoint_exceptions import DatabaseError

    backups = BackupService(database_service=db, config_service=_Config(keep=5))
    _add(db, "1")
    chosen = backups.create_backup().path
    real_verify = backups.verify_backup
    checked = []

    def verify_then_lose_the_file(path):
        real_verify(path)
        if not checked:
            checked.append(path)
            os.remove(path)  # pruned, or removed by hand, right after the check

    monkeypatch.setattr(backups, "verify_backup", verify_then_lose_the_file)

    with pytest.raises(DatabaseError):
        backups.restore(chosen)

    assert not chosen.exists(), "the missing backup was re-created as an empty file"
    assert [t.rekordbox_track_id for t in TrackRepository(db).list_all()] == ["1"]


def test_restoring_a_wal_backup_leaves_no_sidecars_beside_it(db, tmp_path):
    backups = BackupService(database_service=db, config_service=_Config(keep=5))
    _add(db, "1")
    chosen = backups.create_backup().path
    connection = sqlite3.connect(str(chosen))
    connection.execute("PRAGMA journal_mode=WAL")
    connection.close()
    for suffix in ("-wal", "-shm"):
        assert not os.path.exists(str(chosen) + suffix)

    backups.restore(chosen)

    assert not os.path.exists(str(chosen) + "-wal")
    assert not os.path.exists(str(chosen) + "-shm")
    assert [t.rekordbox_track_id for t in TrackRepository(db).list_all()] == ["1"]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (
            PureWindowsPath("C:\\Users\\dj\\b.db"),
            "file:C:\\Users\\dj\\b.db?mode=ro",
        ),
        (
            PureWindowsPath("\\\\server\\share\\b.db"),
            "file:\\\\server\\share\\b.db?mode=ro",
        ),
        (
            PureWindowsPath("\\\\?\\C:\\very\\long\\b.db"),
            "file:\\\\%3F\\C:\\very\\long\\b.db?mode=ro",
        ),
        (PurePosixPath("/my music/b.db"), "file:/my%20music/b.db?mode=ro"),
        (PurePosixPath("/m/a#1?.db"), "file:/m/a%231%3F.db?mode=ro"),
    ],
)
def test_the_read_only_uri_has_no_authority_and_escapes_what_ends_a_path(
    path, expected
):
    from cuepoint.services.backup_service import _read_only_uri

    assert _read_only_uri(path) == expected
