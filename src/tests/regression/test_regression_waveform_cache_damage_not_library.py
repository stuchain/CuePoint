"""Bughunt (RECOVERY, Y3): a corrupt waveforms.db (a rebuildable cache) marks the LIBRARY damaged.

Every route error goes through ``library_state.status_for`` first (server.py:489, 506, 519). It
calls ``library_errors.note_failure``, which walks the exception's ``__cause__``/``__context__``
chain and, on any sqlite "malformed"/"not a database" error, tells the damage listener
(``library_state.mark_damaged``). It does not ask WHICH database: the waveform store raises
``WaveformStoreError(...) from <sqlite malformed>`` (waveform_store.py:639-644 ``_failed``), so a
damaged cache file turns the library state to ``damaged`` and the app shows its "your library could
not be read, restore a backup" screen, although the library is fine and the store already condemns
itself to be rebuilt at the next launch (ADR-010). A restore cannot help (it does not touch
waveforms.db), and "Try again" (recompute) goes back to ok until the next waveform request.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from cuepoint.engine import library_state
from cuepoint.persistence.waveform_store import WaveformStore, WaveformStoreError
from cuepoint.services import library_errors


def _corrupt_table_root(db: Path, table: str) -> None:
    connection = sqlite3.connect(str(db))
    try:
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        roots = [
            row[0]
            for row in connection.execute(
                "SELECT rootpage FROM sqlite_master WHERE tbl_name=? AND rootpage > 1",
                (table,),
            )
        ]
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    with db.open("r+b") as handle:
        for root in roots:
            handle.seek((root - 1) * page_size)
            handle.write(b"\xff" * page_size)


@pytest.fixture
def library_ok(monkeypatch):
    library_state.reset()
    # The way back is looked up on a thread that resolves the real services; not needed here.
    monkeypatch.setattr(library_state, "_fill_way_back", lambda *a, **k: None)
    monkeypatch.setattr(library_state, "_report", lambda *a, **k: None)
    with library_state._lock:
        library_state._state = library_state._base()
    library_errors.set_damage_listener(library_state.mark_damaged)
    try:
        yield
    finally:
        library_state.reset()


def test_a_corrupt_waveform_cache_does_not_mark_the_library_damaged(
    library_ok, tmp_path
):
    path = tmp_path / "waveforms.db"
    store = WaveformStore(path)
    assert store.count() == 0  # created, in this schema
    store.close_all()
    # The file is damaged while the engine runs (the store was opened and checked at its start).
    _corrupt_table_root(path, "waveforms")

    with pytest.raises(WaveformStoreError) as caught:
        store.count()
    store.close_all()
    assert caught.value.error_code == "WAVEFORM_STORE_CORRUPT"

    # What the engine's request path does with any route's error first.
    answer = library_state.status_for(caught.value)

    assert library_state.current_state_name() == library_state.OK, (
        f"a damaged waveform cache turned the library state to "
        f"{library_state.current_state_name()!r}; the request was answered {answer!r}"
    )


def _raised_from(outer, cause):
    try:
        try:
            raise cause
        except Exception as inner:
            raise outer from inner
    except Exception as caught:
        return caught


def test_a_library_corruption_behind_a_waveform_error_is_still_corruption():
    import sqlite3

    library_damage = sqlite3.DatabaseError("database disk image is malformed")
    cache_error = sqlite3.OperationalError("unable to open waveforms.db")
    cache_error.__cause__ = library_damage
    store_error = _raised_from(
        WaveformStoreError(message="cache", error_code="WAVEFORM_STORE_IO"),
        cache_error,
    )

    assert library_errors.is_corrupt(store_error) is True


def test_a_waveform_error_and_its_own_sqlite_cause_are_not_corruption():
    import sqlite3

    own_cause = sqlite3.DatabaseError("database disk image is malformed")
    store_error = _raised_from(
        WaveformStoreError(message="cache", error_code="WAVEFORM_STORE_CORRUPT"),
        own_cause,
    )

    assert library_errors.is_corrupt(store_error) is False
