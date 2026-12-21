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

import pytest


from cuepoint.core import matcher
from cuepoint.models.track import Track
from cuepoint.models.beatport_candidate import BeatportCandidate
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


# --------------------------------------------------------------- C1 subset


def test_c1_son_of_sun_does_not_auto_accept_sun():
    """GUARD 1 names this case; the ratio is exactly 0.5 and the reject is < 0.5."""
    result = _run("Son of Sun", "Kevin Knapp", [("Sun", "Kevin Knapp")])
    assert result.matched, "demoted to review, not rejected"
    assert not _auto_accepted(result), result.match_score


def test_c1_subset_candidate_scores_below_the_exact_title():
    result = _run(
        "Son of Sun",
        "Kevin Knapp",
        [("Son of Sun", "Kevin Knapp"), ("Sun", "Kevin Knapp")],
    )
    by_title = {c.title: c for c in result.candidates}
    assert by_title["Sun"].score < by_title["Son of Sun"].score
    assert result.beatport_title == "Son of Sun"
    assert _auto_accepted(result)


def test_c1_review_cap_stays_below_the_auto_accept_line():
    assert matcher.NEEDS_REVIEW_SCORE_CAP < AUTO_ACCEPT_SCORE
    assert matcher.NEEDS_REVIEW_SCORE_CAP >= 85  # still "medium" confidence


def test_c1_mix_and_credit_notes_do_not_count_as_missing_words():
    for cand in (
        "Son of Sun (Original Mix)",
        "Son of Sun (Extended Mix)",
        "Son of Sun (feat. Someone)",
        "Son of Sun - Dubfire Remix",
    ):
        result = _run("Son of Sun", "Kevin Knapp", [(cand, "Kevin Knapp")])
        assert _auto_accepted(result), cand


# ------------------------------------------------------ C2 longer / other part


@pytest.mark.parametrize(
    "title,artist,wrong",
    [
        ("One", "Swedish House Mafia", "One More Time"),
        ("Go", "Moby", "Let Go"),
        ("Moments", "Kasbo", "Moments 2"),
    ],
)
def test_c2_longer_title_is_not_auto_accepted(title, artist, wrong):
    result = _run(title, artist, [(wrong, artist)])
    assert result.matched, "demoted to review, not rejected"
    assert not _auto_accepted(result), (
        f"{wrong!r} auto-accepted for {title!r} at {result.match_score}"
    )


@pytest.mark.parametrize(
    "title,wrong",
    [
        ("Moments Part II", "Moments Part I"),
        ("Moments Pt. 2", "Moments Pt. 1"),
        ("Moments Part 3", "Moments Part II"),
    ],
)
def test_c2_other_part_is_not_auto_accepted(title, wrong):
    result = _run(title, "Kasbo", [(wrong, "Kasbo")])
    assert not _auto_accepted(result), (
        f"{wrong!r} auto-accepted for {title!r} at {result.match_score}"
    )


def test_c2_same_part_written_two_ways_is_still_accepted():
    result = _run("Moments Part II", "Kasbo", [("Moments Part 2", "Kasbo")])
    assert _auto_accepted(result)


def test_c2_the_right_longer_title_wins_when_both_are_there():
    result = _run(
        "One",
        "Swedish House Mafia",
        [("One More Time", "Swedish House Mafia"), ("One", "Swedish House Mafia")],
    )
    assert result.beatport_title == "One"
    assert _auto_accepted(result)


@pytest.mark.parametrize(
    "cand",
    [
        "One (Original Mix)",
        "One (Extended Mix)",
        "One (feat. Someone)",
        "One (Radio Edit)",
        "One - Dubfire Remix",
        "One [Remastered]",
        "The One",
    ],
)
def test_c2_mix_credit_and_article_notes_do_not_send_correct_titles_to_review(cand):
    result = _run("One", "Swedish House Mafia", [(cand, "Swedish House Mafia")])
    assert _auto_accepted(result), cand


# ---------------------------------------------------------- C4 remix intent


def test_c4_someone_elses_remix_is_not_auto_accepted():
    result = _run(
        "Strobe (Michael Woods Remix)",
        "deadmau5",
        [("Strobe (Dubfire Remix)", "deadmau5, Dubfire")],
    )
    assert result.matched, "demoted to review, not rejected"
    assert not _auto_accepted(result), (
        f"{result.beatport_title!r} auto-accepted at {result.match_score}"
    )


def test_c4_original_is_not_auto_accepted_for_a_named_remix():
    result = _run(
        "Strobe (Michael Woods Remix)",
        "deadmau5",
        [("Strobe (Original Mix)", "deadmau5")],
    )
    assert result.matched
    assert not _auto_accepted(result), (
        f"{result.beatport_title!r} auto-accepted at {result.match_score}"
    )


@pytest.mark.parametrize(
    "cand",
    [
        "Strobe (Michael Woods Remix)",
        "Strobe (Michael Woods Extended Remix)",
        "Strobe (Michael Woods Extended Mix)",
    ],
)
def test_c4_the_named_remix_is_still_auto_accepted(cand):
    result = _run(
        "Strobe (Michael Woods Remix)",
        "deadmau5",
        [("Strobe (Original Mix)", "deadmau5"), (cand, "deadmau5, Michael Woods")],
    )
    assert result.beatport_title == cand
    assert _auto_accepted(result)


def test_c4_the_right_remix_beats_the_other_remixers():
    result = _run(
        "Strobe (Michael Woods Remix)",
        "deadmau5",
        [
            ("Strobe (Dubfire Remix)", "deadmau5, Dubfire"),
            ("Strobe (Michael Woods Remix)", "deadmau5, Michael Woods"),
        ],
    )
    assert result.beatport_title == "Strobe (Michael Woods Remix)"
    assert _auto_accepted(result)


def test_c4_a_remix_request_with_no_named_remixer_takes_any_remix():
    result = _run(
        "Strobe (Remix)", "deadmau5", [("Strobe (Dubfire Remix)", "deadmau5, Dubfire")]
    )
    assert _auto_accepted(result)


# ------------------------------------------------------------ C3 dub / VIP


@pytest.mark.parametrize("version", ["Dub", "Dub Mix", "VIP"])
def test_c3_dub_or_vip_request_prefers_the_dub_or_vip(version):
    result = _run(
        f"Cola ({version})",
        "CamelPhat, Elderbrook",
        [
            ("Cola (Original Mix)", "CamelPhat, Elderbrook"),
            (f"Cola ({version})", "CamelPhat, Elderbrook"),
        ],
    )
    assert result.beatport_title == f"Cola ({version})", (
        f"asked for {version}, got {result.beatport_title!r} at {result.match_score}"
    )


def test_c3_radio_edit_request_prefers_the_radio_edit():
    result = _run(
        "Cola (Radio Edit)",
        "CamelPhat",
        [("Cola (Extended Mix)", "CamelPhat"), ("Cola (Radio Edit)", "CamelPhat")],
    )
    assert result.beatport_title == "Cola (Radio Edit)", result.beatport_title


def test_c3_a_plain_request_still_prefers_the_original_over_a_dub():
    result = _run(
        "Cola",
        "CamelPhat",
        [("Cola (Dub)", "CamelPhat"), ("Cola (Original Mix)", "CamelPhat")],
    )
    assert result.beatport_title == "Cola (Original Mix)"


# ---------------------------------------------------------- C5 wrong artist


@pytest.mark.parametrize(
    "title,artist,other",
    [
        ("Breathe", "Marco V", "Marco Carola"),
        ("Sunrise", "Lane 8", "Lane 9"),
    ],
)
def test_c5_same_title_other_artist_sharing_one_word_is_not_auto_accepted(
    title, artist, other
):
    result = _run(title, artist, [(title, other)])
    assert result.matched, "demoted to review, not rejected"
    assert not _auto_accepted(result), (
        f"{title!r} by {other!r} auto-accepted for {artist!r} at {result.match_score}"
    )


def test_c5_the_right_artist_wins_when_both_are_there():
    result = _run(
        "Breathe",
        "Marco V",
        [("Breathe", "Marco Carola"), ("Breathe", "Marco V")],
    )
    assert result.beatport_artists == "Marco V"
    assert _auto_accepted(result)


@pytest.mark.parametrize(
    "artist,cand_artists",
    [
        ("Lane 8", "Lane 8, Ben Böhmer"),
        ("CamelPhat & Elderbrook", "CamelPhat, Elderbrook"),
        ("DJ Koze", "DJ KOZE"),
    ],
)
def test_c5_whole_artist_in_common_is_still_auto_accepted(artist, cand_artists):
    result = _run("Sunrise", artist, [("Sunrise", cand_artists)])
    assert _auto_accepted(result), result.match_score


# ------------------------------------------------------------ C6 non-Latin


@pytest.mark.parametrize(
    "title,artist",
    [("Кино", "Мумий Тролль"), ("Ψυχή", "Μαρίνα"), ("夜に駆ける", "YOASOBI")],
)
def test_c6_exact_non_latin_title_can_match(title, artist):
    result = _run(title, artist, [(title, artist)])
    assert result.matched, "exact Beatport candidate rejected: " + ", ".join(
        f"{c.reject_reason} t={c.title_sim}" for c in result.candidates
    )
    assert _auto_accepted(result), result.match_score


def test_c6_latin_title_with_a_cyrillic_artist_matches():
    result = _run("Moscow", "Мумий Тролль", [("Moscow", "Мумий Тролль")])
    assert _auto_accepted(result), result.match_score


def test_c6_non_latin_titles_make_a_search():
    from cuepoint.core.text_processing import sanitize_title_for_search

    assert sanitize_title_for_search("Кино (Original Mix)") == "Кино"
    assert sanitize_title_for_search("夜に駆ける") == "夜に駆ける"
    assert sanitize_title_for_search("Ψυχή ★") == "Ψυχή"


def test_c6_a_different_non_latin_title_is_not_a_match():
    result = _run("Кино", "Мумий Тролль", [("Звезда", "Мумий Тролль")])
    assert not _auto_accepted(result)


def test_c6_normalize_keeps_letters_of_every_script_and_stays_idempotent():
    from cuepoint.core.text_processing import normalize_text

    assert normalize_text("Кино") == "кино"
    assert normalize_text("Йод") == "йод"  # the breve is part of the letter
    assert normalize_text("Café") == "cafe"  # Latin accents still fold
    assert normalize_text("Røyksopp") == "royksopp"
    for text in ("Кино (feat. X)", "夜に駆ける", "Ψυχή", "Straße", "Café del Mar"):
        once = normalize_text(text)
        assert normalize_text(once) == once


# ------------------------------------------------ review fix-ups (C1/C2/C4/C6)


def _winner(result) -> str:
    return result.beatport_title


@pytest.mark.parametrize(
    "title,right,wrong",
    [
        ("Moments (Part II)", "Moments (Part II)", "Moments"),
        ("Opus (Live)", "Opus (Live)", "Opus (Original Mix)"),
        ("Dawn (Intro)", "Dawn (Intro)", "Dawn (Original Mix)"),
        ("Echoes (Reprise)", "Echoes (Reprise)", "Echoes (Original Mix)"),
        ("Moments (Pt. 2)", "Moments (Part 2)", "Moments (Original Mix)"),
    ],
)
def test_c2_bracketed_title_words_are_kept_for_the_review(title, right, wrong):
    result = _run(
        title, "Kevin Knapp", [(wrong, "Kevin Knapp"), (right, "Kevin Knapp")]
    )
    assert _winner(result) == right
    assert _auto_accepted(result), result.match_score


def test_c2_part_two_beats_part_one_and_plain():
    result = _run(
        "Moments (Part II)",
        "Kevin Knapp",
        [("Moments (Part I)", "Kevin Knapp"), ("Moments (Part II)", "Kevin Knapp")],
    )
    assert _winner(result) == "Moments (Part II)"
    assert _auto_accepted(result)


def test_c2_without_the_right_one_the_wrong_part_is_not_auto_accepted():
    result = _run(
        "Moments (Part II)",
        "Kevin Knapp",
        [("Moments", "Kevin Knapp"), ("Moments (Part I)", "Kevin Knapp")],
    )
    assert not _auto_accepted(result)


def test_c1_ft_credit_is_not_part_of_the_title():
    result = _run(
        "Cola ft. Elderbrook",
        "CamelPhat",
        [("Cola", "CamelPhat, Elderbrook")],
    )
    assert _auto_accepted(result), result.candidates[0].reject_reason


def test_c1_ft_credit_with_a_decoy_keeps_the_right_track():
    result = _run(
        "Cola ft. Elderbrook",
        "CamelPhat",
        [("Cola Song", "CamelPhat"), ("Cola", "CamelPhat, Elderbrook")],
    )
    assert _winner(result) == "Cola"
    assert _auto_accepted(result)


def test_c4_a_remixer_sharing_one_word_is_not_the_wanted_remixer():
    result = _run(
        "Strobe (Michael Woods Remix)",
        "deadmau5",
        [("Strobe (Michael Bibi Remix)", "deadmau5, Michael Bibi")],
    )
    assert result.matched
    assert not _auto_accepted(result)


def test_c4_john_summit_is_not_john_digweed():
    result = _run(
        "Deep End (John Summit Remix)",
        "Fred again..",
        [("Deep End (John Digweed Remix)", "Fred again.., John Digweed")],
    )
    assert result.matched
    assert not _auto_accepted(result)


def test_c4_own_remix_is_not_proved_by_the_main_artist_credit():
    result = _run(
        "Strobe (deadmau5 Remix)",
        "deadmau5",
        [("Strobe (Dubfire Remix)", "deadmau5, Dubfire")],
    )
    assert not _auto_accepted(result)


def test_c4_own_vip_remix_does_not_accept_the_original():
    result = _run(
        "Ghosts n Stuff (deadmau5 VIP Remix)",
        "deadmau5",
        [("Ghosts n Stuff (Original Mix)", "deadmau5, Rob Swire")],
    )
    assert not _auto_accepted(result)


def test_c4_own_remix_named_in_the_title_is_still_accepted():
    result = _run(
        "Strobe (deadmau5 Remix)",
        "deadmau5",
        [
            ("Strobe (Dubfire Remix)", "deadmau5, Dubfire"),
            ("Strobe (deadmau5 Remix)", "deadmau5"),
        ],
    )
    assert _winner(result) == "Strobe (deadmau5 Remix)"
    assert _auto_accepted(result)


def test_c6_accented_latin_title_is_searched_and_matched_with_its_accents():
    from cuepoint.core.text_processing import sanitize_title_for_search

    assert sanitize_title_for_search("Café del Mar") == "Café del Mar"
    result = _run("Café del Mar", "Energy 52", [("Café del Mar", "Energy 52")])
    assert _auto_accepted(result), result.match_score


def test_review_hold_is_flagged_for_review_in_cli_and_exports():
    from cuepoint.cli.cli_processor import CLIProcessor
    from cuepoint.services.output_writer import _get_review_indices

    result = _run("Son of Sun", "Kevin Knapp", [("Sun", "Kevin Knapp")])
    assert result.best_match.reject_reason.startswith("review_")
    assert _get_review_indices([result]) == {result.playlist_index}
    assert CLIProcessor._get_review_indices(None, [result]) == {result.playlist_index}  # type: ignore[arg-type]


def test_held_candidate_does_not_lose_to_a_worse_unheld_one():
    from cuepoint.core.matcher import _outranks

    held = BeatportCandidate(
        url="a",
        title="Opus Two",
        artists="X",
        key=None,
        release_year=None,
        bpm=None,
        label=None,
        genre=None,
        release_name=None,
        release_date=None,
        score=94.0,
        title_sim=100.0,
        artist_sim=100.0,
        query_index=0,
        query_text="q",
        candidate_index=0,
        base_score=0.0,
        bonus_year=0,
        bonus_key=0,
        guard_ok=True,
        reject_reason="review_title_extra_words",
        elapsed_ms=0.0,
        is_winner=False,
    )
    clean = BeatportCandidate(
        **{
            **held.__dict__,
            "url": "b",
            "score": 110.0,
            "reject_reason": "",
            "candidate_index": 1,
        }
    )
    # The held one scored 130 before its cap, the clean one 110.
    assert _outranks(held, clean, 130.0, 110.0)
    assert not _outranks(clean, held, 110.0, 130.0)
    # On an exact tie the one not held wins, wherever it was listed.
    assert _outranks(clean, held, 130.0, 130.0)
    assert not _outranks(held, clean, 130.0, 130.0)
