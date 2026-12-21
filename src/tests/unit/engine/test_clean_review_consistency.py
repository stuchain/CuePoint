"""B2 and B4: the Playlists row, the Review and the batch buttons agree on what is To check."""

from __future__ import annotations

from cuepoint.engine import clean_api
from tests.unit.engine.test_engine_clean_api import (  # noqa: F401  (fixtures)
    add_tracks,
    attempt,
    candidate,
    library_db,
    resolve,
    track,
)


def _playlist_with(track_ids):
    db = resolve("IDatabaseService")
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO rekordbox_playlists (parent_id, name, kind, depth, position,"
            " rekordbox_path) VALUES (NULL, 'Warmup', 'playlist', 0, 0, 'ROOT/Warmup')"
        )
        pid = int(cur.lastrowid)
        for pos, tid in enumerate(track_ids):
            conn.execute(
                "INSERT INTO rekordbox_playlist_tracks (playlist_id, track_id, position)"
                " VALUES (?, ?, ?)",
                (pid, tid, pos),
            )
    return pid


def test_an_unticked_proposal_counts_the_same_in_the_list_and_the_review(library_db):  # noqa: F811
    [tid] = add_tracks(track("Proposal"))
    attempt(tid, candidate(1, score=80.0))  # needs_review: "To check"
    pid = _playlist_with([tid])

    # The person unticks it in the Review (ticked=false -> a user rejection).
    status, _ = clean_api.set_match_ticks({"ticked": False, "track_ids": [tid]}, None)
    assert status == 200

    review = clean_api.match_review({"playlist_id": [str(pid)]})
    listed = clean_api.clean_playlists({}, None)
    row = next(p for p in listed["playlists"] if p["id"] == pid)

    assert review["counts"]["to_check"] == 0
    assert row["waiting"] == review["counts"]["to_check"]
