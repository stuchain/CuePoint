"""Creating the same tag twice at the same moment returns one tag, not a 500 (I3).

A barrier forces both callers past the name check before either inserts.
"""

from __future__ import annotations

import threading

import pytest

from cuepoint.persistence.activity_repository import ActivityRepository
from cuepoint.persistence.tag_repository import TagRepository
from cuepoint.services.activity_service import ActivityService
from cuepoint.services.database_service import DatabaseService
from cuepoint.services.migration_runner import MigrationRunner
from cuepoint.services.tag_service import TagService


@pytest.fixture
def db(tmp_path):
    service = DatabaseService(db_path=tmp_path / "cuepoint.db")
    MigrationRunner(service).migrate()
    yield service
    service.close_all()


def test_concurrent_create_or_get_same_name_returns_one_tag(db, monkeypatch):
    repo = TagRepository(db)
    service = TagService(repo, ActivityService(ActivityRepository(db), db), db)

    both_asked = threading.Barrier(2, timeout=5)
    real_find = repo.find_by_name
    waited: set[int] = set()

    def find_then_wait(name):
        found = real_find(name)
        if threading.get_ident() not in waited:
            waited.add(threading.get_ident())
            try:
                both_asked.wait()
            except threading.BrokenBarrierError:
                pass
        return found

    monkeypatch.setattr(repo, "find_by_name", find_then_wait)

    results, errors = [], []

    def create(name):
        try:
            results.append(service.create_or_get(name))
        except Exception as exc:  # noqa: BLE001 - what the route would turn into a 500
            errors.append(exc)

    threads = [
        threading.Thread(target=create, args=("Peak-time",)),
        threading.Thread(target=create, args=("peak-time",)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)

    assert errors == [], f"a concurrent create failed: {errors!r}"
    assert len({tag.id for tag in results}) == 1
