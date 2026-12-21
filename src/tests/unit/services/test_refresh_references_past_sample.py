"""a refresh that removes more than 500 tracks can become impossible
to apply.

The preview asks DEC-011's reference question only about the removed tracks in
its *sample* (``_references_for_removed`` -> ``diff.removed.items``, capped at
DEFAULT_DETAIL_LIMIT = 500). The apply asks about *every* unclaimed track
(``_check_references(tracks.unclaimed_track_ids, ...)``). When the only
referenced track (filed in a Collection/Set, rated, tagged, decided) is past the
first 500 removed, the preview shows no warning and no "tick to confirm" box
(RefreshPreviewDialog ``needsReferenceConfirmation`` is false, so it sends
confirm_references=false), and the apply fails with
LIBRARY_REFRESH_NEEDS_CONFIRMATION. Previewing again yields the same sample, so
the refresh can never be applied from the app.
"""

from __future__ import annotations


import pytest

from cuepoint.exceptions.cuepoint_exceptions import ValidationError
from cuepoint.services import database_service as database_service_module
from cuepoint.utils.di_container import get_container, reset_container


@pytest.fixture
def library_db(tmp_path, monkeypatch):
    """A sandboxed library database with services bootstrapped over it."""
    from cuepoint.services.bootstrap import bootstrap_services

    monkeypatch.setattr(
        database_service_module,
        "default_database_path",
        lambda: tmp_path / "cuepoint.db",
    )
    reset_container()
    bootstrap_services()
    yield
    reset_container()


def resolve(name: str):
    from cuepoint.services import interfaces

    return get_container().resolve(getattr(interfaces, name))


N = 502  # more than DEFAULT_DETAIL_LIMIT removed


def _xml(ids):
    tracks = "".join(
        f'<TRACK TrackID="{i}" Name="T{i}" Artist="A" '
        f'Location="file://localhost/m/{i}.mp3"/>'
        for i in ids
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">'
        f'<COLLECTION Entries="{len(ids)}">{tracks}</COLLECTION>'
        '<PLAYLISTS><NODE Name="ROOT" Type="0" Count="0"></NODE></PLAYLISTS>'
        "</DJ_PLAYLISTS>\n"
    )


def test_preview_warns_about_references_the_apply_will_demand(tmp_path, library_db):
    service = resolve("ILibraryImportService")
    xml = tmp_path / "collection.xml"
    xml.write_text(_xml(range(1, N + 2)), encoding="utf-8")  # N+1 tracks
    service.import_rekordbox_xml(str(xml))

    # The person files the LAST track in a Collection.
    tracks = resolve("ITrackRepository")
    last = tracks.find_by_rekordbox_id(str(N + 1))
    collections = resolve("ICollectionService")
    crate = collections.create_collection("Keepers")
    collections.add_tracks(int(crate.id), [int(last.id)])

    # In Rekordbox they delete everything but track 1 (a big folder clean-up).
    xml.write_text(_xml([1]), encoding="utf-8")
    diff = service.compute_refresh_diff(str(xml), force=True)
    assert diff.removed.count == N

    try:
        service.apply_refresh(diff, confirm_references=False)
        applied_without_confirmation = True
    except ValidationError as exc:
        assert exc.error_code == "LIBRARY_REFRESH_NEEDS_CONFIRMATION"
        applied_without_confirmation = False

    # The preview must show the reference (so the dialog offers the tick box);
    # otherwise the apply would be refused for lack of a confirmation the
    # person was never able to give.
    assert diff.references.has_references or applied_without_confirmation
