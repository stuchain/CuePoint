#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Library service: the entry point to CuePoint's persistent library.

This is the layer engine handlers, the CLI and (later) the renderer call. They
do not reach for repositories directly — repositories own SQL, this owns the
operations, and keeping that seam means later work (activity logging, background
jobs, cache invalidation) has one obvious home rather than being sprinkled
through API handlers.

It is intentionally thin right now: reads and counts only. Rekordbox import and
differential refresh are the Library phase's job, and adding empty stubs for
them here would be exactly the "no fake implementation" this project rules out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from cuepoint.models.collection import KIND_COLLECTION, KIND_SET
from cuepoint.models.filter_rule import Facet, FacetRange, RuleSet, field_spec
from cuepoint.models.library_track import LibraryTrack, QueueTrack
from cuepoint.models.references import ReferenceSummary
from cuepoint.models.track_clean_state import TrackCleanState
from cuepoint.models.track_metadata import TrackMetadata
from cuepoint.services.key_resolver import CAMELOT_ORDER
from cuepoint.persistence.track_query import (
    BROWSE_LIMIT_DEFAULT,
    DEFAULT_SORT,
    BrowseQuery,
    clamp_ids_limit,
    clamp_limit,
    clamp_offset,
)
from cuepoint.services.interfaces import (
    IAuthoredDataRepository,
    ICollectionRepository,
    ILibraryService,
    ITrackMetadataRepository,
    ITrackRepository,
)


#: How many genres the Genre quick filter lists (FLW-4): the view's most common.
QUICK_GENRE_LIMIT = 30


@dataclass(frozen=True)
class QuickFacets:
    """What the Key, BPM and Genre quick filters offer for the current view (FLW-4).

    Attributes:
        keys: ``(Camelot code, tracks)`` for the keys the view's tracks have,
            in Camelot order (1A, 1B, 2A ... 12B).
        no_key: Tracks in the view with no key, which Beatport's match has not
            given one (DEC-201), and no file's own key shows (DEC-323).
        no_key_checked: Tracks in the view whose key is not checked on Beatport
            and not yours: ``no_key`` plus the ones that show only the file's.
        bpm: The view's tempo range and how many tracks have none.
        genres: The most common genres, most common first.
        genres_total: How many genres the view has, the "no genre" bucket
            counted as one when it exists.
        genres_truncated: True when ``genres`` is only the first of them.
        total: Tracks in the view, with every rule applied.
        total_seconds: The view's tracks' lengths added up, in seconds; a track
            with no length adds nothing.
        duration_missing: Tracks in the view with no length.
    """

    keys: tuple = ()
    no_key: int = 0
    no_key_checked: int = 0
    bpm: FacetRange = FacetRange(field="bpm")
    genres: tuple = ()
    genres_total: int = 0
    genres_truncated: bool = False
    total: int = 0
    total_seconds: float = 0.0
    duration_missing: int = 0

    def to_dict(self) -> Dict[str, object]:
        """Serialize for the API."""
        return {
            "keys": [{"value": code, "count": count} for code, count in self.keys],
            "no_key": self.no_key,
            "no_key_checked": self.no_key_checked,
            "bpm": {
                "min": self.bpm.minimum,
                "max": self.bpm.maximum,
                "missing": self.bpm.missing,
            },
            "genres": [
                {"value": value, "count": count} for value, count in self.genres
            ],
            "genres_total": self.genres_total,
            "genres_truncated": self.genres_truncated,
            "total": self.total,
            "total_seconds": int(round(self.total_seconds)),
            "duration_missing": self.duration_missing,
        }


@dataclass(frozen=True)
class LibraryStats:
    """A summary of what the library currently holds.

    Attributes:
        track_count: Number of tracks stored.
        is_empty: True when the library holds nothing yet, which is what
            first-launch flows key off — a database file exists as soon as
            anything opens it, so its presence says nothing about whether the
            user has actually imported a library.
    """

    track_count: int
    is_empty: bool


@dataclass(frozen=True)
class LibrarySearchResult:
    """One page of search results, plus how many matched in total.

    ``total`` is the full match count rather than the length of ``tracks``, so a
    caller can say "showing 20 of 340" without a second query — and so the
    renderer never has to guess whether more results exist.
    """

    query: str
    tracks: List[LibraryTrack]
    total: int
    limit: int
    offset: int
    #: CuePoint's own layer for the tracks in this window, keyed by track id
    #: (ORG-08, DEC-057). Absent for a track with nothing recorded, because the
    #: absence *is* the answer — one query per window, never one per row.
    metadata: Dict[int, TrackMetadata] = field(default_factory=dict)
    #: What each row says about Clean (CLEAN-11), read in one query per window.
    clean: Dict[int, TrackCleanState] = field(default_factory=dict)
    #: Where each row's overrides came from, per column (CLEAN-13).
    sources: Dict[int, Dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class LibraryBrowseResult:
    """One window of the library, and what was asked for to get it.

    The request is echoed back — scope, sort, direction — so a renderer can
    tell a late response from a current one by what it *answers* rather than by
    bookkeeping it has to keep in step (LIBUI-05). ``total`` is the full match
    count, so a table can size its scrollbar without reading every row.

    ``track_ids`` is populated instead of ``tracks`` when only ids were asked
    for; both are never populated at once, because a caller asking for ids does
    not want the rows and one that wants rows has them.
    """

    query: str
    tracks: List[LibraryTrack]
    total: int
    limit: int
    offset: int
    playlist_id: Optional[int] = None
    sort: str = DEFAULT_SORT
    direction: str = "asc"
    track_ids: Optional[List[int]] = None
    #: CuePoint's own scope, echoed back beside Rekordbox's for the same reason
    #: (ORG-08): a renderer tells a late response from a current one by what it
    #: answers rather than by bookkeeping it has to keep in step.
    collection_id: Optional[int] = None
    #: CuePoint's own layer for the rows in this window (ORG-08, DEC-057).
    metadata: Dict[int, TrackMetadata] = field(default_factory=dict)
    #: What each row in this window says about Clean (CLEAN-11).
    clean: Dict[int, TrackCleanState] = field(default_factory=dict)
    #: Where each row's overrides came from, per column (CLEAN-13).
    sources: Dict[int, Dict[str, str]] = field(default_factory=dict)
    #: Populated instead of ``tracks`` when queue entries were asked for
    #: (PLAYER-05). Never populated at the same time as the others.
    queue_tracks: Optional[List[QueueTrack]] = None


class LibraryService(ILibraryService):
    """Read access to the persistent library."""

    def __init__(
        self,
        track_repository: ITrackRepository,
        collection_repository: ICollectionRepository,
        metadata_repository: ITrackMetadataRepository,
        authored_repository: IAuthoredDataRepository,
    ) -> None:
        """Wire the library to the tracks it reads and what else knows about them.

        ``collection_repository`` has no default on purpose. It is only used by
        :meth:`references_for`, which is what stands between a refresh and
        deleting tracks a user has filed somewhere (DEC-011) — and a default
        would let a mis-wired service answer "nothing references these" and
        wave that deletion through. A missing argument is a loud failure at
        construction; a silent zero is data loss.

        ``metadata_repository`` has none for the same kind of reason. It is
        what puts CuePoint's rating and favorite on the rows a window returns
        (ORG-08, DEC-057), and a service without one would answer every window
        with "nobody has rated anything" — which is not an error a caller can
        see, only a library that looks emptier than it is.
        """
        self._tracks = track_repository
        self._collections = collection_repository
        self._metadata = metadata_repository
        # No default either, for ``collection_repository``'s reason: it is what
        # makes a refresh warn before deleting a track a user rated, tagged,
        # reviewed or edited (DEC-011, as amended in CLEAN-05).
        self._authored = authored_repository

    def _browse_query(
        self,
        query: str,
        playlist_id: Optional[int],
        collection_id: Optional[int],
        rules: Optional[RuleSet],
        sort: str,
        direction: str,
    ) -> BrowseQuery:
        """Build and validate the one query every read here is a projection of.

        In one place rather than five: rows, ids, queue entries and the two
        facet reads are the same question asked with different projections, and
        a scope added to four of the five is a filter bar that stops agreeing
        with the table it is filtering.
        """
        return BrowseQuery(
            query=query or "",
            playlist_id=playlist_id,
            collection_id=collection_id,
            sort=sort or DEFAULT_SORT,
            direction=direction or "asc",
            rules=rules or RuleSet(),
        ).validated()

    def _metadata_for(self, tracks: List[LibraryTrack]) -> Dict[int, TrackMetadata]:
        """Read CuePoint's layer for one window, in one query (ORG-02)."""
        return self._metadata.get_many(
            [track.id for track in tracks if track.id is not None]
        )

    def _clean_for(self, tracks: List[LibraryTrack]) -> Dict[int, TrackCleanState]:
        """Read what one window's rows say about Clean, in one query (CLEAN-11)."""
        ids = [track.id for track in tracks if track.id is not None]
        return self._tracks.clean_states(ids) if ids else {}

    def _sources_for(self, tracks: List[LibraryTrack]) -> Dict[int, Dict[str, str]]:
        """Read where one window's overrides came from (CLEAN-13)."""
        return self.override_sources(
            [track.id for track in tracks if track.id is not None]
        )

    def override_sources(self, track_ids: Iterable[int]) -> Dict[int, Dict[str, str]]:
        """Return where each track's current overrides came from (CLEAN-13).

        ``beatport`` for a value applied from a match, ``cuepoint`` for one a
        person typed, keyed by track and then by override column.
        """
        ids = list(track_ids)
        return self._metadata.override_sources(ids) if ids else {}

    def clean_states(self, track_ids: Iterable[int]) -> Dict[int, TrackCleanState]:
        """Return what each track's row says about Clean, keyed by id (CLEAN-11)."""
        ids = list(track_ids)
        return self._tracks.clean_states(ids) if ids else {}

    def get_track(self, track_id: int) -> Optional[LibraryTrack]:
        """Return a track by its library id, or None."""
        return self._tracks.get(track_id)

    def find_by_rekordbox_id(self, rekordbox_track_id: str) -> Optional[LibraryTrack]:
        """Return the track with this Rekordbox TrackID, or None."""
        return self._tracks.find_by_rekordbox_id(rekordbox_track_id)

    def list_tracks(
        self, limit: Optional[int] = None, offset: int = 0
    ) -> List[LibraryTrack]:
        """Return tracks ordered by artist then title.

        Callers rendering a list should pass ``limit``; an unbounded read of a
        large library materializes every row.
        """
        return self._tracks.list_all(limit=limit, offset=offset)

    # Bounds for a search page. The maximum is a real limit, not a formality:
    # 50,000 tracks is an explicit target, and an unbounded response would
    # materialize every matching row into JSON.
    SEARCH_LIMIT_DEFAULT = 50
    SEARCH_LIMIT_MAX = 200

    def search_tracks(
        self, query: str, limit: int = SEARCH_LIMIT_DEFAULT, offset: int = 0
    ) -> LibrarySearchResult:
        """Return tracks matching ``query``, with the unpaged total.

        A blank query returns nothing rather than the whole library: an empty
        search box should not be a request to read everything.

        ``limit`` and ``offset`` are clamped here rather than trusted, because
        this is reached from an HTTP handler and "the caller validated it" is
        not something a service should assume.
        """
        safe_limit = max(1, min(int(limit), self.SEARCH_LIMIT_MAX))
        safe_offset = max(0, int(offset))
        text = (query or "").strip()
        if not text:
            return LibrarySearchResult(
                query=text, tracks=[], total=0, limit=safe_limit, offset=safe_offset
            )
        found = self._tracks.search(text, limit=safe_limit, offset=safe_offset)
        return LibrarySearchResult(
            query=text,
            tracks=found,
            total=self._tracks.search_count(text),
            limit=safe_limit,
            offset=safe_offset,
            metadata=self._metadata_for(found),
            clean=self._clean_for(found),
            sources=self._sources_for(found),
        )

    def browse_tracks(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        sort: str = DEFAULT_SORT,
        direction: str = "asc",
        limit: int = BROWSE_LIMIT_DEFAULT,
        offset: int = 0,
        collection_id: Optional[int] = None,
    ) -> LibraryBrowseResult:
        """Return one window of the library, with the unpaged total (DEC-040).

        Unlike :meth:`search_tracks`, a blank query means *everything in
        scope*: a table with an empty search box shows the library, while an
        empty search box is not a request to read one. That difference is the
        only thing separating the two, and it lives here rather than in two
        query paths (DEC-023).

        Raises:
            BrowseQueryError: If the sort or direction is not one that exists.
            FilterRuleError: If a filter rule cannot be honoured as written.
        """
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, sort, direction
        )
        safe_limit = clamp_limit(limit)
        safe_offset = clamp_offset(offset)
        rows = self._tracks.browse(browse, limit=safe_limit, offset=safe_offset)
        return LibraryBrowseResult(
            query=browse.query,
            tracks=rows,
            total=self._tracks.browse_count(browse),
            limit=safe_limit,
            offset=safe_offset,
            playlist_id=browse.playlist_id,
            collection_id=browse.collection_id,
            sort=browse.sort,
            direction=browse.direction,
            metadata=self._metadata_for(rows),
            clean=self._clean_for(rows),
            sources=self._sources_for(rows),
        )

    def browse_track_ids(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        sort: str = DEFAULT_SORT,
        direction: str = "asc",
        limit: Optional[int] = None,
        offset: int = 0,
        collection_id: Optional[int] = None,
    ) -> LibraryBrowseResult:
        """Return the ids of one window, in the same order as the rows.

        What a selection that crosses unloaded rows is built from (DEC-045).
        The result carries ``track_ids`` and an empty ``tracks``.
        """
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, sort, direction
        )
        safe_limit = clamp_ids_limit(limit)
        safe_offset = clamp_offset(offset)
        return LibraryBrowseResult(
            query=browse.query,
            tracks=[],
            total=self._tracks.browse_count(browse),
            limit=safe_limit,
            offset=safe_offset,
            playlist_id=browse.playlist_id,
            collection_id=browse.collection_id,
            sort=browse.sort,
            direction=browse.direction,
            track_ids=self._tracks.browse_ids(
                browse, limit=safe_limit, offset=safe_offset
            ),
        )

    def browse_queue_tracks(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        sort: str = DEFAULT_SORT,
        direction: str = "asc",
        limit: Optional[int] = None,
        offset: int = 0,
        collection_id: Optional[int] = None,
    ) -> LibraryBrowseResult:
        """Return one window of the view as playable queue entries (PLAYER-05).

        What DEC-012's "the current view becomes the queue" is built from. The
        same predicate, scope and ordering as :meth:`browse_tracks` — so the
        queue is in the order the user is looking at — with the compact
        projection a queue entry needs.

        The result carries ``queue_tracks`` and an empty ``tracks``.
        """
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, sort, direction
        )
        safe_limit = clamp_ids_limit(limit)
        safe_offset = clamp_offset(offset)
        return LibraryBrowseResult(
            query=browse.query,
            tracks=[],
            total=self._tracks.browse_count(browse),
            limit=safe_limit,
            offset=safe_offset,
            playlist_id=browse.playlist_id,
            collection_id=browse.collection_id,
            sort=browse.sort,
            direction=browse.direction,
            queue_tracks=self._tracks.browse_queue(
                browse, limit=safe_limit, offset=safe_offset
            ),
        )

    def facet(
        self,
        field: str,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        limit: int = 0,
        collection_id: Optional[int] = None,
    ) -> Facet:
        """Return the values a field takes in the current view (DEC-043).

        Computed over the scope, the text query and every *other* filter, so
        choosing one genre leaves the rest choosable. The scope is both of
        them: a filter control inside a Collection has to offer the values that
        Collection holds, not the ones the library does.
        """
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, DEFAULT_SORT, "asc"
        )
        return self._tracks.facet_values(browse, field_spec(field).name, limit)

    def facet_range(
        self,
        field: str,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        collection_id: Optional[int] = None,
    ) -> FacetRange:
        """Return the span of a numeric field in the current view."""
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, DEFAULT_SORT, "asc"
        )
        return self._tracks.facet_range(browse, field_spec(field).name)

    def quick_facets(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        collection_id: Optional[int] = None,
        genre_limit: int = QUICK_GENRE_LIMIT,
    ) -> QuickFacets:
        """Return what the Key, BPM and Genre quick filters offer (FLW-4).

        The three existing facets, read for one view and put in the order a
        DJ reads them: keys round the Camelot wheel, with the tracks that have
        none counted on their own. Each is computed without its own field's
        rules, as every facet is, so a chosen key leaves the other keys
        choosable. The view's track total and total length are the exception:
        they describe exactly the tracks shown, every rule applied.
        """
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, DEFAULT_SORT, "asc"
        )
        key = self._tracks.facet_values(browse, "key", limit=len(CAMELOT_ORDER))
        bpm = self._tracks.facet_range(browse, "bpm")
        genre = self._tracks.facet_values(browse, "genre", limit=genre_limit)
        length = self._tracks.facet_sum(browse, "duration_seconds")
        rank = {code: index for index, code in enumerate(CAMELOT_ORDER)}
        keyed = sorted(
            ((value.value, value.count) for value in key.values if value.value),
            key=lambda item: rank.get(item[0], len(rank)),
        )
        no_key = sum(value.count for value in key.values if value.value is None)
        # The same scope as the key facet: tracks with no verified key are the
        # ones with no key at all plus the ones that show the file's alone.
        file_only = sum(self._tracks.key_file_counts(browse).values())
        return QuickFacets(
            keys=tuple(keyed),
            no_key=no_key,
            no_key_checked=no_key + file_only,
            bpm=bpm,
            genres=tuple(
                (value.value, value.count) for value in genre.values if value.value
            ),
            genres_total=genre.total_values,
            genres_truncated=genre.truncated,
            total=length.total,
            total_seconds=length.sum,
            duration_missing=length.missing,
        )

    def key_population(
        self, rules: Optional[RuleSet] = None
    ) -> Tuple[int, Tuple[Tuple[str, int], ...], int]:
        """Return how many tracks each key holds in a view (PAGES-16).

        The Keys page's counts: ``(total, keys, no_key)`` with the keys in
        Camelot order. One grouped read of the same effective key every key
        filter uses (PAGES-15), so a count is the number of rows the Library
        shows when filtered the same way.
        """
        browse = self._browse_query("", None, None, rules, DEFAULT_SORT, "asc")
        facet = self._tracks.facet_values(browse, "key", limit=len(CAMELOT_ORDER))
        rank = {code: index for index, code in enumerate(CAMELOT_ORDER)}
        keyed = tuple(
            sorted(
                ((value.value, value.count) for value in facet.values if value.value),
                key=lambda item: rank.get(item[0], len(rank)),
            )
        )
        no_key = sum(value.count for value in facet.values if value.value is None)
        return sum(count for _, count in keyed) + no_key, keyed, no_key

    def key_file_counts(self, rules: Optional[RuleSet] = None) -> Dict[str, int]:
        """Return per key how many of a view's tracks only have the file's key.

        DEC-323: the Keys page marks these "N?". The view is the one
        :meth:`key_population` counts, so each is part of that key's count.
        """
        browse = self._browse_query("", None, None, rules, DEFAULT_SORT, "asc")
        return self._tracks.key_file_counts(browse)

    def browse_count(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional[RuleSet] = None,
        collection_id: Optional[int] = None,
    ) -> int:
        """Return how many tracks the view holds, without reading a window.

        The ``total`` :meth:`browse_tracks` answers, from the same query, for a
        caller that shows a count beside rules rather than a table: an Artist
        or Label page's header (DISCOVER-07), which must say the number the
        table under it will.

        Raises:
            BrowseQueryError: If the query is not one that exists.
            FilterRuleError: If a filter rule cannot be honoured as written.
        """
        browse = self._browse_query(
            query, playlist_id, collection_id, rules, DEFAULT_SORT, "asc"
        )
        return self._tracks.browse_count(browse)

    def track_count(self) -> int:
        """Return the number of tracks in the library."""
        return self._tracks.count()

    def is_empty(self) -> bool:
        """Return True when no tracks have been imported yet."""
        return self._tracks.count() == 0

    def stats(self) -> LibraryStats:
        """Return a summary of the library."""
        count = self._tracks.count()
        return LibraryStats(track_count=count, is_empty=count == 0)

    def references_for(self, track_ids: Iterable[int]) -> ReferenceSummary:
        """Return what else is holding on to these tracks (DEC-011).

        Called before a refresh deletes anything, so the user can be told that
        "N tracks removed from Rekordbox are used in M Collections and Sets"
        rather than finding out afterwards — DEC-003's deletion takes the
        CuePoint-side data with it and cannot be undone.

        **ORG-04 replaced the body, and nothing else.** The signature, the
        return type and every caller are as LIBRARY-08 wrote them, which was the
        whole point of building the seam before there was anything to find.

        The counts are of *referencing things*, not of references: a Collection
        holding three of the doomed tracks is one Collection a user would find
        changed, and a track filed in two Collections twice over is one track
        that is referenced.

        **PREP-02 split the membership by kind.** Sets are counted as Sets and
        never as Collections, so a track in one of each is one track in each
        count and one referenced track.

        **CLEAN-05 grew the body again, and the summary, and nothing else.**
        DEC-011 as amended counts every removed track carrying work nothing can
        recompute: a CuePoint rating, favorite or note, a tag, a user's match
        decision, or an override. Attempts, automatic states and scan results
        are not counted, because matching or scanning again brings them back.

        There is no early return for an empty request, and no special case for
        "found nothing". Both were written and both were removed: a mutation
        run showed each could be deleted with every test still passing, because
        the repository already answers an empty ask without a query and an
        all-zero summary already equals :data:`NO_REFERENCES`. A guard that
        cannot fail is not a guard, it is a second place to be wrong.

        Args:
            track_ids: Library ids of the tracks about to be deleted. An empty
                iterable is valid and answers zero.

        Returns:
            A :class:`~cuepoint.models.references.ReferenceSummary`, carrying
            *which* Collections as well as how many (ORG-13). The repository
            has to find them to count them, and a page that can only say "2
            Collections" cannot tell the user which two were emptied.
        """
        # Consumed rather than ignored: a caller passing a generator must not
        # find it silently untouched.
        wanted = list(track_ids)
        collection_ids, collected = self._collections.references_for(
            wanted, KIND_COLLECTION
        )
        set_ids, planned = self._collections.references_for(wanted, KIND_SET)
        authored = self._authored.tracks_carrying(wanted)
        # A track carrying several kinds is one referenced track, and the order
        # stays the sorted one ORG-04 gave, so a Collection-only answer is the
        # same list it always was.
        referenced = sorted({*collected, *planned, *authored.track_ids})
        return ReferenceSummary(
            collection_count=len(collection_ids),
            set_count=len(set_ids),
            referenced_track_ids=tuple(referenced),
            collection_ids=tuple(collection_ids),
            collection_track_count=len(collected),
            rated_track_count=len(authored.rated),
            tagged_track_count=len(authored.tagged),
            reviewed_track_count=len(authored.reviewed),
            edited_track_count=len(authored.edited),
            set_track_count=len(planned),
            set_ids=tuple(set_ids),
        )
