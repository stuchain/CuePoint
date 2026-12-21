#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Matching and scoring logic for Beatport candidates

This module contains the core matching algorithm that:
1. Executes search queries to find candidate tracks
2. Fetches and parses candidate track data from Beatport
3. Scores each candidate using fuzzy string matching
4. Applies guards to reject false positives
5. Implements early exit for performance optimization

Key components:
- best_beatport_match(): Main matching function that orchestrates the entire process
- consider(): Scores and evaluates individual candidates
- Guards: Prevent subset matches, weak matches, wrong mix types
- Bonuses: Key matches, year matches, mix type matches, special phrases
- Early exit: Stops searching when excellent match is found
"""

import contextvars
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from concurrent.futures import as_completed
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

from cuepoint.core.mix_parser import (
    _any_phrase_token_set_in_title,
    _infer_special_mix_intent,
    _mix_bonus,
    _mix_ok_for_early_exit,
    _parse_mix_flags,
)
from cuepoint.core.query_generator import _artist_tokens
from cuepoint.core.text_processing import (
    _artist_token_overlap,
    normalize_text,
    sanitize_title_for_search,
    score_components,
    split_artists,
    strip_ft_clause,
    title_core_tokens,
)
from cuepoint.data.beatport import (
    get_last_cache_hit,
    page_artwork_url,
    page_preview_url,
    parse_track_page,
    track_urls,
)
from cuepoint.models.beatport_candidate import BeatportCandidate
from cuepoint.models.config import NEAR_KEYS, SETTINGS
from cuepoint.utils.performance import performance_collector
from cuepoint.utils.utils import tlog, vlog

#: Settings one track's search uses in place of the global ones (C9). A context
#: variable, not a change to ``SETTINGS``: tracks are matched in parallel.
_overrides: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "cuepoint_matcher_settings", default=None
)


class _SettingsView:
    """``SETTINGS`` as this search sees it: its own overrides first."""

    def get(self, key: str, default: Any = None) -> Any:
        override = _overrides.get()
        if override is not None and key in override:
            return override[key]
        return SETTINGS.get(key, default)

    def __getitem__(self, key: str) -> Any:
        override = _overrides.get()
        if override is not None and key in override:
            return override[key]
        return SETTINGS[key]


_settings = _SettingsView()


def _norm_key(k: Optional[str]) -> Optional[str]:
    """
    Normalize musical key string to consistent format

    Converts variations like "E Major", "e maj", "E-Major" to "emajor"
    Used for key matching comparisons.

    Args:
        k: Key string (e.g., "E Major", "A# Minor")

    Returns:
        Normalized key string or None if invalid
    """
    if not k:
        return None
    k = k.strip().lower()
    k = k.replace("maj", "major").replace("min", "minor").replace(" ", "")
    return k


def _significant_tokens(s: str) -> List[str]:
    """
    Extract meaningful tokens from text, filtering out stopwords

    Used for subset match prevention. Only counts tokens that are:
    - At least 3 characters long
    - Not common stopwords (the, a, and, of, etc.)
    - Not mix-related terms (mix, remix, extended, etc.)

    Example:
        "Son of Sun" → ["son", "sun"]  (not ["son", "of", "sun"])
        "The Night" → ["night"]        (filters "the")

    Args:
        s: Input text string

    Returns:
        List of significant normalized tokens
    """
    # Stopwords to filter out (common words that don't add meaning)
    STOP = {
        "the",
        "a",
        "an",
        "and",
        "of",
        "to",
        "for",
        "in",
        "on",
        "with",
        "vs",
        "x",
        "feat",
        "ft",
        "featuring",
        "mix",
        "edit",
        "remix",
        "version",
        "club",
        "radio",
        "original",
        "extended",
        "vip",
        "dub",
        "rework",
        "refire",
        "re-fire",
    }
    toks = [t for t in re.split(r"\s+", normalize_text(strip_ft_clause(s))) if t]
    return [t for t in toks if len(t) >= 3 and t not in STOP]


def _year_bonus(input_year: Optional[int], cand_year: Optional[int]) -> int:
    """
    Calculate bonus score for year matching

    Bonuses:
    - +2: Exact year match
    - +1: Year within 1 year (e.g., 2023 vs 2024)
    - +0: No match or missing data

    Args:
        input_year: Year from Rekordbox (currently not used, always None)
        cand_year: Year from Beatport candidate

    Returns:
        Bonus points (0, 1, or 2)
    """
    if not input_year or not cand_year:
        return 0
    if cand_year == input_year:
        return 2
    if abs(cand_year - input_year) == 1:
        return 1
    return 0


def _key_bonus(input_key: Optional[str], cand_key: Optional[str]) -> int:
    """
    Calculate bonus score for musical key matching

    Bonuses:
    - +2: Exact key match (e.g., "E Major" = "E Major")
    - +1: Near-equivalent key match (e.g., "C#" = "Db", "F#" = "Gb")
    - +0: No match or missing data

    Uses NEAR_KEYS mapping for equivalent keys (C# = Db, etc.)

    Args:
        input_key: Key from Rekordbox (currently not used, always None)
        cand_key: Key from Beatport candidate

    Returns:
        Bonus points (0, 1, or 2)
    """
    a, b = _norm_key(input_key), _norm_key(cand_key)
    if not a or not b:
        return 0
    if a == b:
        return 2
    if a in NEAR_KEYS and b in NEAR_KEYS[a]:
        return 1
    return 0


def _camelot_key(key: Optional[str]) -> str:
    """
    Convert musical key to Camelot wheel notation

    Camelot wheel is a DJ mixing system where keys are numbered 1-12 with A/B designation.
    This makes it easier to find compatible keys for mixing.

    Examples:
        "E Major" → "12B"
        "E Minor" → "9A"
        "C Major" → "8B"
        "A Minor" → "8A"

    Args:
        key: Musical key string in any notation: "E Major", "A# Minor",
            "Am", "F#m" or a Camelot code such as "8A"

    Returns:
        Camelot notation (e.g., "12B", "9A") or empty string if invalid
    """
    if not key or not key.strip():
        return ""
    from cuepoint.services.override_values import (
        NOTATION_CAMELOT,
        format_key,
        parse_key,
    )

    parsed = parse_key(key.replace("♭", "b").replace("♯", "#"))
    if parsed is None:
        return ""
    return format_key(parsed[0], parsed[1], NOTATION_CAMELOT)


@dataclass
class MatchRow:
    """Match result row for playlist processing.

    Represents a single row in a playlist with its index and data.

    Attributes:
        playlist_index: Zero-based index of this row in the playlist.
        row: Dictionary containing row data (column names to values).
    """

    playlist_index: int
    row: Dict[str, str]


def _confidence_label(score: float) -> str:
    """
    Convert numeric match score to human-readable confidence label

    Confidence levels:
    - "high": Score >= 95 (excellent match, very confident)
    - "medium": Score >= 85 (good match, moderately confident)
    - "low": Score < 85 (questionable match, low confidence)

    Args:
        score: Final match score (0-200+)

    Returns:
        Confidence label string
    """
    return "high" if score >= 95 else "medium" if score >= 85 else "low"


#: A candidate that needs a person to look at it is held under this score, one
#: point below the state rule's auto-accept line (``match_state.AUTO_ACCEPT_SCORE``,
#: 95; a test keeps the two apart). It stays a candidate and can still win, so
#: the track lands in review instead of being rejected or silently accepted.
NEEDS_REVIEW_SCORE_CAP = 94.0

#: ``reject_reason`` prefix of a candidate held for review (guard_ok stays True).
REVIEW_REASON_PREFIX = "review_"


_ROMAN = {
    "ii": 2,
    "iii": 3,
    "iv": 4,
    "vi": 6,
    "vii": 7,
    "viii": 8,
    "ix": 9,
    "xi": 11,
    "xii": 12,
    "xiii": 13,
    "xiv": 14,
    "xv": 15,
    "xx": 20,
}
#: A lone "I", "V" or "X" is a numeral only after one of these ("Part I").
_NUMBER_LEADS = frozenset({"part", "pt", "vol", "volume", "chapter", "ep", "episode"})
_ROMAN_SINGLE = {"i": 1, "v": 5, "x": 10}


def _title_numbers(tokens: List[str]) -> List[int]:
    """The part and volume numbers in a title, digits or roman ("Part II" is 2)."""
    out: List[int] = []
    for pos, tok in enumerate(tokens):
        if tok.isdigit():
            out.append(int(tok))
        elif tok in _ROMAN:
            out.append(_ROMAN[tok])
        elif tok in _ROMAN_SINGLE and pos > 0 and tokens[pos - 1] in _NUMBER_LEADS:
            out.append(_ROMAN_SINGLE[tok])
    return sorted(out)


def _title_review_reason(input_title: str, cand_title: str) -> str:
    """Why the candidate's title may be a different track than the input's.

    Title similarity is a set ratio, so it scores 100 when one title's words are
    all inside the other's ("Sun" in "Son of Sun", "One" in "One More Time").
    Compare the words that name
    the track, without mix and credit notes (:func:`title_core_tokens`).

    Returns:
        A ``review_*`` reason, or ``""`` when the titles name the same words.
    """
    our_list = title_core_tokens(input_title)
    their_list = title_core_tokens(cand_title)
    ours, theirs = set(our_list), set(their_list)
    if not ours or not theirs:
        return ""
    if theirs < ours:  # "Sun" for "Son of Sun" (C1)
        return REVIEW_REASON_PREFIX + "title_missing_words"
    if ours < theirs:  # "One" for "One More Time" (C2)
        return REVIEW_REASON_PREFIX + "title_extra_words"
    if _title_numbers(our_list) != _title_numbers(their_list):  # "Part II" vs "Part I"
        return REVIEW_REASON_PREFIX + "title_number_differs"
    return ""


def _name_tokens(name: str) -> Set[str]:
    """The normalized words of one name."""
    return {t for t in re.split(r"\s+", normalize_text(name or "")) if t}


def _remix_review_reason(
    input_mix: Optional[Dict[str, object]],
    cand_mix: Dict[str, object],
    cand_artists: str,
    input_artists: str = "",
) -> str:
    """Why the candidate may be another mix than the named remix (C4).

    A remix by someone else, or the original, is a different recording with its
    own key and BPM, so it must not be accepted without a person looking. The
    remixer counts as found only by the whole name: every word of it in the
    candidate's title, or one of the candidate's artists carrying all of them
    ("Michael Woods" is not "Michael Bibi"). When the remixer is also one of
    the input's own artists ("deadmau5" remixing a deadmau5 track), the
    candidate's artists prove nothing, since the original is by them too, so
    only the title can name them. A remixer the parser could not read
    ("M. Woods") sends the track to review as well, never to a rejection.

    Returns:
        A ``review_*`` reason, or ``""`` when no remixer is named or it is found.
    """
    if not input_mix or not input_mix.get("is_remix"):
        return ""
    wanted = set(input_mix.get("remixer_tokens") or ())  # type: ignore[call-overload]
    if not wanted:
        return ""
    named = set(cand_mix.get("remixer_tokens") or ())  # type: ignore[call-overload]
    if wanted <= named:
        return ""
    own_remix = any(
        wanted <= _name_tokens(a) for a in split_artists(input_artists or "")
    )
    if not own_remix and any(
        wanted <= _name_tokens(a) for a in split_artists(cand_artists or "")
    ):
        return ""
    if named or cand_mix.get("is_remix"):
        return REVIEW_REASON_PREFIX + "other_remixer"
    return REVIEW_REASON_PREFIX + "wanted_remix_got_other_mix"


def _artist_review_reason(
    input_artists: str, cand_artists: str, a_sim: int, remixer_credited: bool
) -> str:
    """Why the candidate's artist may be a different act than the input's (C5).

    One shared word ("Marco V" and "Marco Carola", "Lane 8" and "Lane 9") is
    enough for a similarity of 83 and for the word-overlap guard, so the same
    title by another act scored like the right one. Auto-accept needs a whole
    artist in common (after splitting "A, B & C"), or a similarity of 90 or more,
    or the input artist credited as the remixer in the candidate's title. A
    collaboration ("Lane 8, Ben Böhmer") still passes on "lane 8".

    Returns:
        A ``review_*`` reason, or ``""``.
    """
    wanted = set(split_artists(input_artists or ""))
    if not wanted:
        return ""
    if remixer_credited or a_sim >= 90:
        return ""
    if wanted & set(split_artists(cand_artists or "")):
        return ""
    return REVIEW_REASON_PREFIX + "artist_partial"


def _outranks(
    cand: BeatportCandidate,
    best: BeatportCandidate,
    cand_raw: Optional[float] = None,
    best_raw: Optional[float] = None,
) -> bool:
    """Whether ``cand`` beats the current best (C7).

    ``cand_raw`` and ``best_raw`` are the scores before a review hold capped
    them; the winner is chosen on those, so a held candidate never loses to a
    worse one that was not held. They default to the stored scores.

    Candidates are scored in the order their pages finish loading, which is
    timing, not Beatport's ranking. A higher score always wins; an exact tie
    goes to the one not held for review, then the higher title similarity, then the earlier query, then the
    earlier position in that query's results, so the same input always picks
    the same track.
    """
    c_score = cand.score if cand_raw is None else cand_raw
    b_score = best.score if best_raw is None else best_raw
    if c_score != b_score:
        return c_score > b_score
    # An exact tie goes to the one not held for review.
    c_held = (cand.reject_reason or "").startswith(REVIEW_REASON_PREFIX)
    b_held = (best.reject_reason or "").startswith(REVIEW_REASON_PREFIX)
    if c_held != b_held:
        return b_held
    return (cand.title_sim, -cand.query_index, -cand.candidate_index) > (
        best.title_sim,
        -best.query_index,
        -best.candidate_index,
    )


def _classify_query_type(query: str, query_index: int) -> str:
    """Classify query type for metrics tracking.

    Categorizes queries into types for performance analysis:
    - "priority": First query (highest priority)
    - "remix": Contains remix/mix keywords
    - "exact_phrase": Contains quoted phrase
    - "n_gram": Standard N-gram query

    Args:
        query: Query string to classify.
        query_index: Zero-based index of query in sequence.

    Returns:
        Query type string: "priority", "remix", "exact_phrase", or "n_gram".

    Example:
        >>> _classify_query_type("Never Sleep Again", 0)
        'priority'
        >>> _classify_query_type("CamelPhat Remix", 5)
        'remix'
    """
    if query_index == 0:
        return "priority"
    elif "remix" in query.lower() or "mix" in query.lower():
        return "remix"
    elif '"' in query:
        return "exact_phrase"
    else:
        return "n_gram"


def best_beatport_match(
    idx: int,
    track_title: str,
    track_artists_for_scoring: str,
    title_only_mode: bool,
    queries: List[str],
    input_year: Optional[int] = None,
    input_key: Optional[str] = None,
    input_mix: Optional[Dict[str, object]] = None,
    input_generic_phrases: Optional[List[str]] = None,
    original_title: Optional[str] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> Tuple[
    Optional[BeatportCandidate],
    List[BeatportCandidate],
    List[Tuple[int, str, int, int]],
    int,
]:
    """Find the best Beatport match for a track (see ``_best_beatport_match``).

    ``settings`` are used for this search only, over the global ``SETTINGS``,
    which are never changed (C9).
    """
    token = _overrides.set(dict(settings) if settings else None)
    try:
        return _best_beatport_match(
            idx=idx,
            track_title=track_title,
            track_artists_for_scoring=track_artists_for_scoring,
            title_only_mode=title_only_mode,
            queries=queries,
            input_year=input_year,
            input_key=input_key,
            input_mix=input_mix,
            input_generic_phrases=input_generic_phrases,
            original_title=original_title,
        )
    finally:
        _overrides.reset(token)


def _best_beatport_match(
    idx: int,
    track_title: str,
    track_artists_for_scoring: str,
    title_only_mode: bool,
    queries: List[str],
    input_year: Optional[int] = None,
    input_key: Optional[str] = None,
    input_mix: Optional[Dict[str, object]] = None,
    input_generic_phrases: Optional[List[str]] = None,
    original_title: Optional[str] = None,
) -> Tuple[
    Optional[BeatportCandidate],
    List[BeatportCandidate],
    List[Tuple[int, str, int, int]],
    int,
]:
    """
    Find best Beatport match for a track by executing queries and scoring candidates.

    This is the core matching function that:
    1. Executes each query in sequence (with time budget)
    2. Fetches candidate track URLs from search results
    3. Parses candidate track data from Beatport (parallel fetching)
    4. Scores each candidate using fuzzy matching + bonuses
    5. Applies guards to reject false positives
    6. Implements early exit when excellent match found

    Args:
        idx: Track index (for logging)
        track_title: Clean track title (already sanitized)
        track_artists_for_scoring: Artist string for scoring
        title_only_mode: True if no artists available (title-only search)
        queries: List of search queries to execute
        input_year: Optional year from Rekordbox (currently unused)
        input_key: Optional key from Rekordbox (currently unused)
        input_mix: Mix type flags (is_remix, is_extended, etc.)
        input_generic_phrases: Special parenthetical phrases (e.g., "Ivory Re-fire")
        original_title: The title as written, with its brackets. ``track_title`` is
            cleaned for search and has lost "(Part II)" or "(Live)"; the review of
            same-title candidates compares this one. Defaults to ``track_title``.

    Returns:
        Tuple of:
        - best_candidate: Best matching candidate (or None if no match)
        - all_candidates: All candidates evaluated (for logging)
        - queries_audit: List of (query_index, query_text, candidate_count, elapsed_ms)
        - last_query_index: Last query index processed
    """
    # Start track metrics
    track_id = f"track_{idx}"
    track_metrics = performance_collector.record_track_start(track_id, track_title)
    track_start_time = time.perf_counter()

    start = time.perf_counter()  # Start timer for time budget tracking
    best: Optional[BeatportCandidate] = None  # Best match found so far
    best_uncapped = 0.0  # its score before any review cap
    candidates_log: List[BeatportCandidate] = []  # All candidates evaluated
    queries_audit: List[Tuple[int, str, int, int]] = []  # Query execution log
    last_q_processed = 0  # Last query index processed

    # Caching to avoid re-parsing the same tracks
    # parsed_cache: URL -> (title, artists, key, year, bpm, label,
    #                       genres, release_name, release_date)
    parsed_cache: Dict[
        str,
        Tuple[
            str,
            str,
            Optional[str],
            Optional[int],
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[str],
        ],
    ] = {}

    # parsed_cache_by_id: Track ID -> same tuple (for deduplication by track ID)
    parsed_cache_by_id: Dict[
        str,
        Tuple[
            str,
            str,
            Optional[str],
            Optional[int],
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[str],
        ],
    ] = {}

    visited_urls: set[str] = set()  # URLs we've already fetched
    visited_track_ids: set[str] = (
        set()
    )  # Track IDs we've already parsed (avoid re-parsing)

    # track_title should already be cleaned (no [F], [3], etc.) but ensure it's clean
    base_title_clean = sanitize_title_for_search(track_title).strip().lower()
    artist_word_set = set()
    for tok in _artist_tokens(track_artists_for_scoring or ""):
        for w in re.split(r"\s+", normalize_text(tok)):
            if len(w) >= 2:
                artist_word_set.add(w)

    def _is_full_title_plus_one_artist_query(q: str) -> bool:
        """Check if query is full title + one artist.

        Args:
            q: Query string to check.

        Returns:
            True if query matches pattern of full title plus one artist.
        """
        if not base_title_clean:
            return False
        ql = (q or "").lower().strip()
        phrases = ["original mix", "extended mix"]
        for p in input_generic_phrases or []:
            pp = normalize_text(p)
            if pp:
                phrases.append(pp)
        prefixes = [base_title_clean]
        prefixes.extend([f"{base_title_clean} ({ph})" for ph in dict.fromkeys(phrases)])

        def _match_with_prefix(prefix: str) -> bool:
            candidates = [prefix, f'"{prefix}"', f"'{prefix}'"]
            for bt in candidates:
                if ql.startswith(bt + " "):
                    tail = ql[len(bt) :].strip()
                    m = re.match(r"^([\w'+.&-]{2,})\b", tail)
                    if m:
                        w = normalize_text(m.group(1))
                        return w in artist_word_set
            return False

        for pref in prefixes:
            if _match_with_prefix(pref):
                return True
        return False

    def _pick_max_results_for_query(q: str) -> int:
        """Determine adaptive max_results based on query shape.

        Args:
            q: Query string.

        Returns:
            Maximum number of results to fetch for this query type.
        """
        if not _settings.get("ADAPTIVE_MAX_RESULTS", True):
            return int(_settings.get("MAX_SEARCH_RESULTS", 50))
        ql = (q or "").lower()
        has_phrase = "(" in ql and ")" in ql
        has_mix = any(
            x in ql
            for x in [
                " remix",
                "extended mix",
                "original mix",
                "dub mix",
                " re-fire",
                " refire",
                " rework",
            ]
        )
        family_full_plus_one = _is_full_title_plus_one_artist_query(q)
        scarcity = len(visited_urls) < 6

        if "original mix" in ql:
            return int(_settings.get("MR_MED", 40))
        if has_mix or has_phrase or family_full_plus_one:
            return (
                int(_settings.get("MR_HIGH", 100))
                if scarcity
                else int(_settings.get("MR_MED", 40))
            )
        return int(_settings.get("MR_LOW", 10))

    effective_input_mix = dict(input_mix or {})
    if input_generic_phrases:
        effective_input_mix["prefer_plain"] = False

    special_intent = _infer_special_mix_intent(input_generic_phrases or [])
    seen_generic_match = False
    best_is_family_shape = False

    def title_mentions_input_remix(cand_title: str, input_artists: str) -> bool:
        """Check if candidate title mentions input artist as remixer.

        Args:
            cand_title: Candidate track title.
            input_artists: Input artist string.

        Returns:
            True if candidate title contains input artist followed by "remix".
        """
        ct = normalize_text(cand_title)
        toks = _artist_tokens(input_artists)
        for tok in toks:
            tok_n = normalize_text(tok)
            if not tok_n:
                continue
            if re.search(rf"\b{re.escape(tok_n)}\b\s+remix\b", ct, flags=re.I):
                return True
        return False

    def consider(
        u: str,
        title: Optional[str],
        artists: Optional[str],
        key: Optional[str],
        year: Optional[int],
        bpm: Optional[str],
        label: Optional[str],
        genres: Optional[str],
        rel_name: Optional[str],
        rel_date: Optional[str],
        qidx: int,
        qtext: str,
        cidx: int,
        elapsed_ms: int,
    ) -> None:
        """
        Evaluate and score a single candidate track.

        This function:
        1. Calculates title and artist similarity scores
        2. Applies guards to reject false positives
        3. Calculates bonuses (key, year, mix type, special phrases)
        4. Applies penalties (subset matches, mix mismatches)
        5. Updates best match if this candidate is better

        Args:
            u: Beatport track URL.
            title: Candidate track title.
            artists: Candidate track artists.
            key: Musical key.
            year: Release year.
            bpm: BPM string.
            label: Record label.
            genres: Genres string.
            rel_name: Release name.
            rel_date: Release date.
            qidx: Query index that found this candidate.
            qtext: Query text that found this candidate.
            cidx: Candidate index (position in query results).
            elapsed_ms: Time spent parsing this candidate (milliseconds).
        """
        nonlocal best, best_uncapped, seen_generic_match, best_is_family_shape
        ok = True  # Whether candidate passes guards (not rejected)
        reject_reason = ""  # Reason for rejection (if rejected)
        review_reasons: List[str] = []  # Reasons to hold the match for review

        # Calculate base similarity scores using RapidFuzz
        # t_sim: Title similarity (0-100)
        # a_sim: Artist similarity (0-100)
        # comp: Combined base score (weighted: TITLE_WEIGHT * t_sim + ARTIST_WEIGHT * a_sim)
        t_sim, a_sim, comp = score_components(
            track_title, track_artists_for_scoring, title, artists or ""
        )

        # ========================================================================
        # GUARD 1: Subset Match Prevention
        # ========================================================================
        # CRITICAL: Prevent "Sun" from matching "Son of Sun" with 100% similarity
        # RapidFuzz's token_set_ratio can give 100% match when one string is a subset
        # We use significant tokens (excluding stopwords) to accurately compare word counts

        if title and track_title:
            # Extract meaningful tokens (>=3 chars, not stopwords)
            input_sig = set([t.lower() for t in _significant_tokens(track_title)])
            cand_sig = set([t.lower() for t in _significant_tokens(title)])

            # If candidate has significantly fewer tokens, it's likely a subset
            if len(cand_sig) > 0 and len(input_sig) > len(cand_sig):
                token_ratio = len(cand_sig) / len(input_sig)

                # Reject if candidate has < 50% of input tokens AND high similarity
                if token_ratio < 0.5 and t_sim >= 85:
                    ok = False
                    reject_reason = "guard_title_subset_match"
                # Exactly half ("Sun" for "Son of Sun") or under two thirds with a
                # very high similarity: not rejected (it may be valid), but never
                # auto-accepted either; the track goes to review (C1).
                elif (token_ratio <= 0.5 and t_sim >= 85) or (
                    token_ratio < 0.67 and t_sim >= 90
                ):
                    review_reasons.append(REVIEW_REASON_PREFIX + "title_subset")
                    t_sim = max(70, t_sim - 15)

        # Same check on the words that name the track, without mix notes.
        title_reason = _title_review_reason(original_title or track_title, title or "")
        if title_reason:
            review_reasons.append(title_reason)

        # ========================================================================
        # GUARD 2: Title Token Coverage
        # ========================================================================
        # Reject if candidate shares < 30% of significant tokens with input
        # AND both title and artist similarity are low
        # This prevents matches where titles are completely different

        in_sig = _significant_tokens(track_title)
        cand_sig = _significant_tokens(title or "")

        if len(in_sig) >= 2:  # Only apply if input has 2+ significant tokens
            shared = set(in_sig) & set(cand_sig)  # Common tokens
            coverage = len(shared) / max(
                1, len(in_sig)
            )  # Percentage of input tokens matched

            # Reject if low coverage AND both similarities are low
            if coverage < 0.3 and t_sim < 85 and a_sim < 90:
                ok = False
                reject_reason = "guard_title_token_coverage"

        # ========================================================================
        # BONUSES: Additional score adjustments
        # ========================================================================

        # Year bonus: +2 for exact match, +1 for ±1 year
        yb = _year_bonus(input_year, year)

        # Key bonus: +2 for exact match, +1 for equivalent key (C# = Db)
        kb = _key_bonus(input_key, key)

        # Mix type bonus: Positive for correct mix type, negative for wrong type
        # e.g., +12 for the right remixer, -6 for another remixer, -12 for the original
        cand_mix = _parse_mix_flags(title or "")
        mix_bonus, _mix_reason = _mix_bonus(effective_input_mix, cand_mix)

        # Another remixer's remix, or the original, for a named remix (C4).
        remix_reason = _remix_review_reason(
            input_mix, cand_mix, artists or "", track_artists_for_scoring
        )
        if remix_reason:
            review_reasons.append(remix_reason)

        # Special bonuses for refire/rework matches
        special_bonus = 0
        if special_intent.get("want_refire"):
            if cand_mix.get("is_refire"):
                special_bonus += 12  # Bonus for matching "Re-fire" variant
        if special_intent.get("want_rework"):
            if cand_mix.get("is_rework"):
                special_bonus += 8  # Bonus for matching "Rework" variant

        # Generic phrase bonus: +24 if special phrase matches (e.g., "Ivory Re-fire")
        # Penalty: -14 if searching for special phrase but only found plain/original
        gen_bonus = 0
        matched_generic = False
        if input_generic_phrases:
            try:
                matched_generic = _any_phrase_token_set_in_title(
                    input_generic_phrases, title or ""
                )
                if matched_generic:
                    gen_bonus += _settings.get("GENERIC_PHRASE_MATCH_BONUS", 24)
                else:
                    # Penalty when searching for special phrase but only found generic mix
                    if cand_mix.get("is_original") or cand_mix.get("is_extended"):
                        gen_bonus -= _settings.get("GENERIC_PHRASE_PLAIN_PENALTY", 14)
            except Exception:
                pass

        # Calculate final score: base score + all bonuses
        final = comp + yb + kb + mix_bonus + gen_bonus + special_bonus

        # ========================================================================
        # SPECIAL BOOSTS: Handle edge cases with intelligent scoring adjustments
        # ========================================================================

        # Boost for remix queries with high artist similarity but low title similarity
        # Remix titles often have different formatting (feat. additions, extended remix, etc.)
        # Example: Searching "Never Sleep Again Keinemusik Remix"
        #          Finding "Never Sleep Again (feat. X) Keinemusik Extended Remix"
        #          Title similarity might be low due to extra text, but remixer matches perfectly

        if a_sim >= 95:  # Very high artist similarity (95%+)
            if input_mix and input_mix.get("is_remix") and cand_mix.get("is_remix"):
                # Remix to remix with perfect artist match - huge boost
                final += 25
            elif input_mix and input_mix.get("is_remix"):
                # Looking for remix, found something with perfect artist match
                final += 15
            elif input_mix and input_mix.get("is_remix"):
                # Don't boost non-remix matches for remix queries unless
                # title similarity is reasonable
                pass
            elif t_sim >= 10:  # At least some title similarity
                # Perfect artist match - boost even non-remixes (but only if not a remix query)
                final += 20

        # CRITICAL FIX: For exact artist matches (100%), heavily penalize wrong artist matches
        # This ensures "The Night is Blue" by Tim Green is preferred over Elenos Jeneral
        if track_artists_for_scoring and artists:
            # Check if we have an exact artist match vs a partial match
            from cuepoint.core.text_processing import split_artists

            input_artist_tokens = set(
                [t.lower() for t in split_artists(track_artists_for_scoring)]
            )
            cand_artist_tokens = set([t.lower() for t in split_artists(artists)])

            # If input has specific artist and candidate doesn't match well, penalize
            if len(input_artist_tokens) > 0:
                overlap_count = len(input_artist_tokens & cand_artist_tokens)
                total_input = len(input_artist_tokens)

                # If we have specific artist but candidate doesn't match most of them
                if overlap_count < total_input * 0.5 and a_sim < 50:
                    # Significant penalty for wrong artist when we have specific input artist
                    final -= 30
                # If candidate has exact artist match, boost it
                elif overlap_count == total_input and a_sim >= 95 and t_sim >= 50:
                    # Bonus for perfect artist + reasonable title match
                    final += 15
                # Special case: If title is exact match but artist is wrong, still penalize
                # This prevents "The Night is Blue" by Elenos Jeneral from beating Tim Green
                # BUT: Only if artist similarity is very low (< 30), and reduce penalty
                # to avoid rejecting valid matches
                elif t_sim >= 95 and overlap_count == 0 and a_sim < 30:
                    # Exact title but completely wrong artist with very low
                    # similarity - moderate penalty
                    final -= 15

        if input_mix and input_mix.get("is_remix") and a_sim >= 80 and t_sim < 50:
            # If artist similarity is very high, boost the score even with low title similarity
            # This helps catch remixes that are the same track but with different title formatting
            if cand_mix.get("is_remix"):
                # Additional boost for remix-to-remix matches with high artist sim
                final += 15  # Significant boost
            elif t_sim >= 10:  # At least some title similarity
                final += 10  # Moderate boost

        # Note: mix_bonus only penalizes a specific remixer mismatch by -6 (or -12 for an
        # original), and the remix-to-remix boosts above outweigh that, so the score alone
        # cannot keep the wrong remix out of auto-accept. _remix_review_reason sends it to
        # review instead of a strict guard, so valid matches are not blocked when no remixes exist.

        # ========================================================================
        # GUARD 3: Title-Only Mode Validation
        # ========================================================================
        # If no artists provided, require very high title similarity (88%+)
        # Without artist information, we must be more strict to avoid false positives

        if title_only_mode:
            if not (t_sim >= 88):
                ok = False
                reject_reason = "title_only_too_low"
        else:
            # ========================================================================
            # GUARD 4: Artist Validation
            # ========================================================================
            # Check if candidate has any artist token overlap with input artists
            # OR if candidate title mentions input artist as remixer
            # Reject if no overlap AND artist similarity is very low (< 20%)

            overlap = _artist_token_overlap(track_artists_for_scoring, artists or "")
            remix_implies_overlap = title_mentions_input_remix(
                title, track_artists_for_scoring
            )

            artist_reason = _artist_review_reason(
                track_artists_for_scoring,
                artists or "",
                a_sim,
                remix_implies_overlap,
            )
            if artist_reason:
                review_reasons.append(artist_reason)

            if not (overlap or remix_implies_overlap):
                if a_sim < 20:  # Very low artist similarity with no token overlap
                    ok = False
                    reject_reason = "guard_artist_sim_no_overlap"

            # ========================================================================
            # GUARD 5: Title Similarity Floor
            # ========================================================================
            # Require minimum title similarity based on context
            # More lenient for remixes (different title formatting)
            # More lenient when artist similarity is high

            is_remix_query = input_mix and input_mix.get("is_remix")
            title_floor = 60  # Default minimum title similarity

            if is_remix_query:
                # Remixes often have different title formatting (feat. additions, extended, etc.)
                # Example: "Tighter (CamelPhat Remix)" vs
                # "Tighter (feat. Jalja) CamelPhat Extended Remix"
                # Title similarity might be lower due to extra text, but remixer matches
                title_floor = 45  # Lower threshold for remixes
                if (overlap or remix_implies_overlap) and a_sim >= 50:
                    title_floor = 40  # Even lower if artist matches reasonably
                elif a_sim >= 70:
                    title_floor = 35  # Lower still for good artist match
                elif a_sim >= 85:
                    title_floor = (
                        30  # Very lenient for excellent artist match on remixes
                    )
            elif (overlap or remix_implies_overlap) and a_sim >= 50:
                # Non-remix but artist matches reasonably well
                title_floor = 55
            elif a_sim >= 70:
                # Good artist match allows lower title similarity
                title_floor = 50
            elif a_sim >= 85:
                # Excellent artist match allows even lower title similarity
                title_floor = 45

            # Reject if title similarity below floor
            if t_sim < title_floor:
                ok = False
                reject_reason = reject_reason or "guard_title_sim_floor"

        # A candidate held for review keeps its place among the candidates but can
        # not reach the auto-accept line, whatever the bonuses added up to.
        uncapped_final = final
        if ok and review_reasons:
            final = min(final, NEEDS_REVIEW_SCORE_CAP)
            reject_reason = reject_reason or review_reasons[0]

        cand = BeatportCandidate(
            url=u,
            title=title or "",
            artists=artists or "",
            key=key,
            release_year=year,
            bpm=bpm,
            label=label,
            genre=genres,  # Note: new model uses "genre" instead of "genres"
            release_name=rel_name,
            release_date=rel_date,
            score=final,
            title_sim=t_sim,
            artist_sim=a_sim,
            query_index=qidx,
            query_text=qtext,
            candidate_index=cidx,
            base_score=comp,
            bonus_year=yb,
            bonus_key=kb,
            guard_ok=ok,
            reject_reason=reject_reason,
            elapsed_ms=elapsed_ms,
            is_winner=False,
            # CLEAN-09: the page's artwork, carried to the stored candidate.
            # Nothing above reads it; the score is already decided.
            artwork_url=page_artwork_url(u),
            preview_url=page_preview_url(u),
        )
        candidates_log.append(cand)

        if ok and (
            best is None or _outranks(cand, best, uncapped_final, best_uncapped)
        ):
            best = cand
            best_uncapped = uncapped_final
            best_is_family_shape = _is_full_title_plus_one_artist_query(qtext)

        if input_generic_phrases and matched_generic:
            seen_generic_match = True

        if _settings["TRACE"]:
            tlog(idx, f"[scored] {u} score={final:.1f} ok={ok}")

    # ========================================================================
    # MAIN QUERY EXECUTION LOOP
    # ========================================================================
    # Execute each query in sequence, fetch candidates, score them, check for early exit

    for i, q in enumerate(queries, 1):
        last_q_processed = i

        # Check query cap (hard limit on number of queries)
        cap = _settings.get("MAX_QUERIES_PER_TRACK")
        if cap and i > int(cap):
            vlog(idx, f"[cap] stopping at {cap} queries")
            break

        # Check time budget (max time to spend on this track)
        budget = _settings.get("PER_TRACK_TIME_BUDGET_SEC")
        elapsed = time.perf_counter() - start
        # Always allow at least the first 5 priority queries to complete
        # Priority queries are the most important (full title + artist)
        min_priority_queries = 5
        if (
            not _settings.get("RUN_ALL_QUERIES")
            and budget
            and elapsed > budget
            and i > min_priority_queries
        ):
            vlog(idx, "[timeout] per-track budget exceeded")
            break

        remix_like_intent = bool(
            (input_mix and input_mix.get("is_remix")) or (input_generic_phrases)
        )
        if remix_like_intent:
            min_q_for_exit = _settings.get("EARLY_EXIT_MIN_QUERIES_REMIX", 6)
        elif input_mix and input_mix.get("is_original"):
            min_q_for_exit = _settings.get("EARLY_EXIT_MIN_QUERIES_ORIGINAL", 8)
        else:
            min_q_for_exit = _settings.get("EARLY_EXIT_MIN_QUERIES", 12)

        # Execute query to find candidate URLs
        query_start_time = time.perf_counter()

        # Determine query type for metrics
        query_type = _classify_query_type(q, i)

        # Adaptive max results: more results for specific queries, fewer for generic
        mr = _pick_max_results_for_query(q)
        mr = min(mr, 25)  # Cap max candidates per query at 25

        # Fetch candidate URLs using unified search (DuckDuckGo or direct Beatport)
        # track_urls() automatically chooses the best search method based on query type
        urls_all = track_urls(idx, q, max_results=mr)

        # Check cache hit status (from the last HTTP request made by track_urls)
        # Note: This tracks the last request, which may not represent all requests in track_urls
        # but gives a reasonable approximation for performance metrics
        cache_hit = get_last_cache_hit()

        query_execution_time = time.perf_counter() - query_start_time
        q_elapsed = int(query_execution_time * 1000)

        cap = _settings.get("PER_QUERY_CANDIDATE_CAP")
        cap_i = (
            int(cap)
            if (isinstance(cap, (int, str)) and str(cap).isdigit())
            else (cap if isinstance(cap, int) else None)
        )
        urls = (
            urls_all[:cap_i]
            if (cap_i and cap_i > 0 and len(urls_all) > cap_i)
            else urls_all
        )

        queries_audit.append((i, q, len(urls_all), q_elapsed))

        # Record query metrics
        performance_collector.record_query(
            track_metrics=track_metrics,
            query_text=q,
            execution_time=query_execution_time,
            candidates_found=len(urls),
            cache_hit=cache_hit,
            query_type=query_type,
        )

        # Candidate count logging:
        # - Keep the concise summary always (existing behavior).
        # - When VERBOSE/TRACE is enabled, also print the actual query text so it's
        #   clear why some query variants return 0 candidates.
        print(
            f"[{idx}]   q{i} -> {len(urls)} candidates (raw={len(urls_all)}, MR={mr})",
            flush=True,
        )
        if _settings.get("TRACE") or _settings.get("VERBOSE"):
            try:
                # Shorten for readability in console; full query is stored in queries_audit/queries_data.
                q_disp = q if len(q) <= 200 else (q[:197] + "...")
                print(f"[{idx}]     query: {q_disp}", flush=True)
            except Exception:
                # Never let diagnostics break processing
                pass

        # If we ended up with 0 candidates but had raw results, it usually means
        # downstream filtering/deduplication/capping removed them. Print a hint in TRACE mode.
        if _settings.get("TRACE") and len(urls) == 0 and len(urls_all) > 0:
            try:
                print(
                    f"[{idx}]     note: raw results existed but 0 remained after cap/filter/dedupe",
                    flush=True,
                )
            except Exception:
                pass

        cand_index_map = {u: j for j, u in enumerate(urls, start=1)}

        # ========================================================================
        # DEDUPLICATION: Filter out already-visited URLs and track IDs
        # ========================================================================
        # Avoid re-fetching/re-parsing the same tracks across multiple queries
        # Beatport URLs format: https://www.beatport.com/track/{slug}/{track_id}

        def extract_track_id_from_url(url: str) -> Optional[str]:
            """Extract Beatport track ID from URL.

            Args:
                url: Beatport track URL.

            Returns:
                Track ID string if found, None otherwise.
            """
            match = re.search(r"/track/[^/]+/(\d+)", url)
            return match.group(1) if match else None

        to_fetch = []  # URLs that need to be fetched
        skipped_by_id = []  # URLs skipped because we've already parsed this track ID

        for u in urls:
            # Skip if we've already fetched this exact URL
            if u in visited_urls:
                continue

            # Extract track ID and check if we've already parsed this track
            track_id = extract_track_id_from_url(u)
            if track_id and track_id in visited_track_ids:
                # Already parsed this track ID - we'll use cached data instead
                if track_id in parsed_cache_by_id:
                    skipped_by_id.append((u, track_id))
                continue  # Skip re-parsing (use cache later)

            # New URL that we haven't seen - add to fetch list
            to_fetch.append(u)

        # Mark URLs as visited and track IDs as parsed
        for u in to_fetch:
            visited_urls.add(u)
            track_id = extract_track_id_from_url(u)
            if track_id:
                visited_track_ids.add(track_id)

        # ========================================================================
        # PARALLEL CANDIDATE FETCHING
        # ========================================================================
        # Fetch and parse candidate tracks in parallel for speed

        def fetch(
            u: str,
        ) -> Tuple[
            str,
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[int],
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[str],
            Optional[str],
            int,
        ]:
            """Fetch and parse a single candidate track.

            Uses caching to avoid re-parsing the same URL.
            Also caches by track ID to handle URLs with different slugs but same ID.

            Args:
                u: Beatport track URL to fetch.

            Returns:
                Tuple of (url, title, artists, key, year, bpm, label, genres,
                         release_name, release_date, elapsed_ms).
            """
            # Check URL cache first
            if u in parsed_cache:
                title, artists, key, year, bpm, label, genres, rel_name, rel_date = (
                    parsed_cache[u]
                )
                return (
                    u,
                    title,
                    artists,
                    key,
                    year,
                    bpm,
                    label,
                    genres,
                    rel_name,
                    rel_date,
                    0,
                )

            # Parse the Beatport track page
            t0 = time.perf_counter()
            title, artists, key, year, bpm, label, genres, rel_name, rel_date = (
                parse_track_page(u)
            )

            # Cache by URL
            parsed_cache[u] = (
                title,
                artists,
                key,
                year,
                bpm,
                label,
                genres,
                rel_name,
                rel_date,
            )

            # Also cache by track ID (same track can appear with different URL slugs)
            track_id = extract_track_id_from_url(u)
            if track_id:
                parsed_cache_by_id[track_id] = (
                    title,
                    artists,
                    key,
                    year,
                    bpm,
                    label,
                    genres,
                    rel_name,
                    rel_date,
                )

            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return (
                u,
                title,
                artists,
                key,
                year,
                bpm,
                label,
                genres,
                rel_name,
                rel_date,
                elapsed_ms,
            )

        with ThreadPoolExecutor(max_workers=_settings["CANDIDATE_WORKERS"]) as ex:
            try:
                # Each fetch runs in a copy of this thread's context, so a page
                # that cannot be fetched is recorded against this track
                # (data.search_health), not lost on a pool thread.
                futures = [
                    ex.submit(contextvars.copy_context().run, fetch, u)
                    for u in to_fetch
                ]
            except RuntimeError:
                # Interpreter shutting down (e.g. "cannot schedule new futures after interpreter shutdown")
                return (None, [], queries_audit, last_q_processed)

            if _settings.get("RUN_ALL_QUERIES"):
                for fut in as_completed(futures) if futures else []:
                    try:
                        (
                            u,
                            title,
                            artists,
                            key,
                            year,
                            bpm,
                            label,
                            genres,
                            rel_name,
                            rel_date,
                            ems,
                        ) = fut.result()
                    except Exception as e:
                        vlog(idx, f"[fetch-error] {u}: {e}")
                        continue
                    if not title:
                        consider(
                            u,
                            "",
                            "",
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            None,
                            i,
                            q,
                            cand_index_map.get(u, 0),
                            ems,
                        )
                        candidates_log[-1].reject_reason = "no_title"
                        candidates_log[-1].guard_ok = False
                        continue
                    consider(
                        u,
                        title,
                        artists,
                        key,
                        year,
                        bpm,
                        label,
                        genres,
                        rel_name,
                        rel_date,
                        i,
                        q,
                        cand_index_map.get(u, 0),
                        ems,
                    )

                # Handle URLs that were skipped because we've already parsed their track ID
                # Use cached data from parsed_cache_by_id
                for u, track_id in skipped_by_id:
                    if track_id in parsed_cache_by_id:
                        (
                            title,
                            artists,
                            key,
                            year,
                            bpm,
                            label,
                            genres,
                            rel_name,
                            rel_date,
                        ) = parsed_cache_by_id[track_id]
                        # Mark URL as visited to avoid re-considering
                        visited_urls.add(u)
                        # Consider this candidate using cached data (no re-parsing needed)
                        consider(
                            u,
                            title,
                            artists,
                            key,
                            year,
                            bpm,
                            label,
                            genres,
                            rel_name,
                            rel_date,
                            i,
                            q,
                            cand_index_map.get(u, 0),
                            0,
                        )
            else:
                join_timeout = max(6, 3 * len(to_fetch))
                try:
                    for fut in (
                        as_completed(futures, timeout=join_timeout) if futures else []
                    ):
                        try:
                            (
                                u,
                                title,
                                artists,
                                key,
                                year,
                                bpm,
                                label,
                                genres,
                                rel_name,
                                rel_date,
                                ems,
                            ) = fut.result()
                        except Exception as e:
                            vlog(idx, f"[fetch-error] {u}: {e}")
                            continue
                        if not title:
                            consider(
                                u,
                                "",
                                "",
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                None,
                                i,
                                q,
                                cand_index_map.get(u, 0),
                                ems,
                            )
                            candidates_log[-1].reject_reason = "no_title"
                            candidates_log[-1].guard_ok = False
                            continue
                        consider(
                            u,
                            title,
                            artists,
                            key,
                            year,
                            bpm,
                            label,
                            genres,
                            rel_name,
                            rel_date,
                            i,
                            q,
                            cand_index_map.get(u, 0),
                            ems,
                        )

                    # Handle URLs that were skipped because we've already parsed their track ID
                    # Use cached data from parsed_cache_by_id
                    for u, track_id in skipped_by_id:
                        if track_id in parsed_cache_by_id:
                            (
                                title,
                                artists,
                                key,
                                year,
                                bpm,
                                label,
                                genres,
                                rel_name,
                                rel_date,
                            ) = parsed_cache_by_id[track_id]
                            # Mark URL as visited to avoid re-considering
                            visited_urls.add(u)
                            # Consider this candidate using cached data (no re-parsing needed)
                            consider(
                                u,
                                title,
                                artists,
                                key,
                                year,
                                bpm,
                                label,
                                genres,
                                rel_name,
                                rel_date,
                                i,
                                q,
                                cand_index_map.get(u, 0),
                                0,
                            )
                except FuturesTimeoutError:
                    vlog(idx, "[warn] candidate fetch join timed out")
                    for fut in futures:
                        if fut.done():
                            try:
                                (
                                    u,
                                    title,
                                    artists,
                                    key,
                                    year,
                                    bpm,
                                    label,
                                    genres,
                                    rel_name,
                                    rel_date,
                                    ems,
                                ) = fut.result()
                            except Exception:
                                continue
                            if not title:
                                consider(
                                    u,
                                    "",
                                    "",
                                    None,
                                    None,
                                    None,
                                    None,
                                    None,
                                    None,
                                    None,
                                    i,
                                    q,
                                    cand_index_map.get(u, 0),
                                    ems,
                                )
                                candidates_log[-1].reject_reason = "no_title"
                                candidates_log[-1].guard_ok = False
                                continue
                            consider(
                                u,
                                title,
                                artists,
                                key,
                                year,
                                bpm,
                                label,
                                genres,
                                rel_name,
                                rel_date,
                                i,
                                q,
                                cand_index_map.get(u, 0),
                                ems,
                            )

        # ========================================================================
        # EARLY EXIT CHECK
        # ========================================================================
        # Stop searching if we found an excellent match (saves time)
        # Only applies if RUN_ALL_QUERIES is False and we have a guard-passing candidate

        if (not _settings.get("RUN_ALL_QUERIES")) and best and best.guard_ok:
            # Check if special phrase requirement is met
            generic_ok = True
            if input_generic_phrases:
                generic_ok = _any_phrase_token_set_in_title(
                    input_generic_phrases, best.title or ""
                )

            # Check if score meets early exit threshold
            if (
                _settings.get("EARLY_EXIT_SCORE")
                and best.score >= _settings["EARLY_EXIT_SCORE"]
                # A candidate held for review is not "excellent": keep looking.
                and not (best.reject_reason or "").startswith(REVIEW_REASON_PREFIX)
            ):
                # Ensure minimum queries have been executed (avoid premature exit)
                if i >= int(min_q_for_exit or 0):
                    # Check mix type compatibility (unless disabled)
                    mix_ok = (
                        not _settings.get("EARLY_EXIT_REQUIRE_MIX_OK", True)
                    ) or _mix_ok_for_early_exit(
                        effective_input_mix, _parse_mix_flags(best.title), best.artists
                    )

                    # Early exit if all conditions met
                    if mix_ok and generic_ok:
                        print(
                            f"[{idx}]   early-exit on q{i}: best score {best.score:.1f}",
                            flush=True,
                        )
                        track_metrics.early_exit = True
                        track_metrics.early_exit_query_index = i
                        break

    # Pages finish in timing order; keep the log in the order Beatport ranked
    # them (query, then position) so ranks of tied candidates are stable too.
    candidates_log.sort(key=lambda c: (c.query_index, c.candidate_index))

    if best:
        for c in candidates_log:
            if c.url == best.url:
                c.is_winner = True
                break

    # Complete track metrics
    track_end_time = time.perf_counter()
    total_time = track_end_time - track_start_time

    performance_collector.record_track_complete(
        track_metrics=track_metrics,
        total_time=total_time,
        match_found=(best is not None),
        match_score=best.score if best else 0.0,
        early_exit=track_metrics.early_exit,
        early_exit_query_index=track_metrics.early_exit_query_index,
        candidates_evaluated=len(candidates_log),
    )

    return best, candidates_log, queries_audit, last_q_processed
