"""B2 and B4: the Playlists row, the Review and the batch buttons agree on what is To check."""

from __future__ import annotations

from cuepoint.engine import clean_api
from tests.unit.engine.test_engine_clean_api import (  # noqa: F401  (fixtures)
    candidates_of,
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


def test_confirm_ticked_clears_a_disputed_tick(library_db):  # noqa: F811
    """B4: a ticked decision a newer search disagrees with is confirmed by the batch."""
    from cuepoint.engine.jobs import JobStore

    [tid] = add_tracks(track("Disputed"))
    first = attempt(tid, candidate(1, score=80.0))
    [cand_a] = candidates_of(first.id)
    resolve("IMatchStateService").accept(tid, cand_a.id)  # the person ticks A
    attempt(tid, candidate(2, score=90.0))  # a re-match proposes B: disputed

    review = clean_api.match_review({"ticked_ids": [str(tid)]})
    assert review["to_check_ids"] == [tid]

    status, _ = clean_api.decide(
        {"decision": "accept", "selection": {"track_ids": review["to_check_ids"]}},
        JobStore(),
    )
    assert status == 200

    after = clean_api.match_review({"ticked_ids": [str(tid)]})
    assert after["to_check_ids"] == []
    match = resolve("IMatchRepository").get_match(tid)
    assert match.candidate_id == cand_a.id and match.newer_attempt_id is None


def test_the_batch_leaves_an_undisputed_decision_and_an_untick_alone(library_db):  # noqa: F811
    states = resolve("IMatchStateService")
    [kept_id, unticked_id] = add_tracks(track("Kept"), track("Unticked"))
    kept = attempt(kept_id, candidate(1, score=80.0))
    states.accept(kept_id, candidates_of(kept.id)[0].id)
    first = attempt(unticked_id, candidate(2, score=80.0))
    states.accept(unticked_id, candidates_of(first.id)[0].id)
    attempt(unticked_id, candidate(3, score=90.0))
    states.reject(unticked_id)  # unticked while a newer search disagrees

    assert states.accept_proposed(kept_id) is False
    assert states.accept_proposed(unticked_id) is False
