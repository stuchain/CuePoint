"""Regression: silently wrong matches the state rule auto-accepts (C1-C7).

Each test runs the real ``ProcessorService.process_track`` -> ``MatcherService``
-> ``best_beatport_match`` path with Beatport mocked (``track_urls`` and
``parse_track_page``), then asks the question the state rule asks
(``match_state.automatic_state``): would the winner be auto-accepted
(score >= AUTO_ACCEPT_SCORE with guards passed)? An auto-accept supplies the
track's key, which Save to files and the Rekordbox export write.
"""

from __future__ import annotations

import time
from typing import Dict, Optional, Sequence, Tuple
from unittest.mock import Mock, patch


from cuepoint.core import matcher
from cuepoint.models.track import Track
from cuepoint.services.match_state import AUTO_ACCEPT_SCORE
from cuepoint.services.matcher_service import MatcherService
from cuepoint.services.processor_service import ProcessorService

Cand = Tuple[str, str]  # (title, artists)


def _service() -> ProcessorService:
    config = Mock()
    config.get.side_effect = lambda key, default=None: default
    return ProcessorService(
        beatport_service=Mock(),
        matcher_service=MatcherService(),
        logging_service=Mock(),
        config_service=config,
    )


def _run(
    title: str,
    artist: str,
    cands: Sequence[Cand],
    delays: Optional[Dict[int, float]] = None,
):
    urls = [f"https://www.beatport.com/track/t/{9000 + i}" for i in range(len(cands))]
    pages = {
        u: (t, a, "A Minor", None, "124", None, None, None, None)
        for u, (t, a) in zip(urls, cands)
    }
    delays = delays or {}

    def parse(u: str):
        i = urls.index(u)
        if i in delays:
            time.sleep(delays[i])
        return pages[u]

    with (
        patch.object(matcher, "track_urls", lambda idx, q, max_results=50: list(urls)),
        patch.object(matcher, "parse_track_page", parse),
        patch("builtins.print"),
    ):
        return _service().process_track(1, Track(title=title, artist=artist))


def _auto_accepted(result) -> bool:
    best = result.best_match
    return bool(
        result.matched
        and best is not None
        and best.guard_ok
        and best.score >= AUTO_ACCEPT_SCORE
    )


# ------------------------------------------------------- C7 nondeterminism


def test_c7_tie_winner_does_not_depend_on_fetch_timing():
    """Two Beatport tracks with the same title and artists tie. The winner used
    to be the first to finish fetching, so it depended on network timing."""
    cands = [("Cola (Original Mix)", "CamelPhat, Elderbrook")] * 2
    first = _run("Cola", "CamelPhat, Elderbrook", cands, delays={0: 0.3})
    second = _run("Cola", "CamelPhat, Elderbrook", cands, delays={1: 0.3})
    assert first.beatport_url == second.beatport_url
    assert first.beatport_url.endswith("/9000"), "the earlier-ranked candidate wins"


def _cand(score, title_sim, query_index, candidate_index):
    from cuepoint.models.beatport_candidate import BeatportCandidate

    return BeatportCandidate(
        url=f"u{query_index}-{candidate_index}",
        title="t",
        artists="a",
        label=None,
        release_date=None,
        bpm=None,
        key=None,
        genre=None,
        score=score,
        title_sim=title_sim,
        artist_sim=100,
        query_index=query_index,
        query_text="q",
        candidate_index=candidate_index,
        base_score=score,
        bonus_year=0,
        bonus_key=0,
        guard_ok=True,
        reject_reason="",
        elapsed_ms=0,
        is_winner=False,
    )


def test_c7_exact_tie_goes_to_better_title_then_earlier_query_then_position():
    best = _cand(100.0, 90, 2, 5)
    assert matcher._outranks(_cand(100.0, 95, 3, 9), best)  # better title
    assert not matcher._outranks(_cand(100.0, 80, 1, 1), best)  # worse title
    assert matcher._outranks(_cand(100.0, 90, 1, 9), best)  # earlier query
    assert matcher._outranks(_cand(100.0, 90, 2, 4), best)  # earlier position
    assert not matcher._outranks(_cand(100.0, 90, 2, 5), best)  # identical: keep
    assert matcher._outranks(_cand(100.5, 10, 9, 9), best)  # a real score wins
