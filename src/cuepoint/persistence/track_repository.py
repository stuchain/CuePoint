#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Track repository: all SQL for the library ``tracks`` table.

Backed by :class:`~cuepoint.services.database_service.DatabaseService` and
storing :class:`~cuepoint.models.library_track.LibraryTrack` rows, including the
DEC-002 identity lookups a Rekordbox refresh depends on.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from cuepoint.core.text_processing import search_fold
from cuepoint.models.library_track import (
    IdentityMatch,
    LibraryTrack,
    QueueTrack,
    normalize_path,
    plan_identities,
    resolve_identity,
    utc_now_iso,
)
from cuepoint.models.filter_rule import (
    KEY_BEATPORT_SQL,
    KEY_LATEST_SOURCE_SQL,
    MATCH_ALIAS,
    MATCH_CANDIDATE_ALIAS,
    METADATA_ALIAS,
    TYPE_TAG,
    Facet,
    FacetRange,
    FacetSum,
    FacetValue,
    field_spec,
)
from cuepoint.models.rekordbox_export_values import ExportTrackValues
from cuepoint.models.track_clean_state import TrackCleanState
from cuepoint.persistence.id_chunks import CHUNK_SIZE, chunked, unique_ids
from cuepoint.persistence.rule_references import check_rule_references
from cuepoint.persistence.track_credit_repository import (
    CreditSource,
    label_key_of,
    write_credits,
)
from cuepoint.persistence.track_query import (
    BrowseQuery,
    build_clean_states,
    build_count,
    build_review_before,
    build_review_rows,
    build_facet_range,
    build_facet_sum,
    build_facet_value_count,
    build_facet_values,
    build_key_file_counts,
    build_select,
    build_select_ids,
    build_select_queue,
    build_tag_facet_totals,
    build_tag_facet_values,
    clamp_facet_limit,
    JOINS,
    SEARCH_JOINS,
    joins_sql,
    search_clause,
)
from cuepoint.services.interfaces import IDatabaseService, ITrackRepository

# Rows per executemany during a bulk import. Large enough that the statement
# overhead disappears, small enough that one statement's parameters stay a
# few megabytes rather than a few hundred at fifty thousand tracks.
_UPSERT_BATCH_SIZE = 1000

#: Ids at or below which ``ids_by_rekordbox_id`` looks each one up by the unique
#: index; above it one scan of the table is cheaper.
_LOOKUP_BELOW = 5000


def _folded_or_none(text: Optional[str]) -> Optional[str]:
    """The search key of an optional field: NULL stays NULL (HARDEN-06)."""
    return None if text is None else search_fold(text)


_logger = logging.getLogger(__name__)

# Column order used for inserts and updates. "id" is excluded: SQLite assigns it.
_COLUMNS = (
    "rekordbox_track_id",
    "file_path",
    "normalized_path",
    "title",
    "artist",
    "remixer",
    "album",
    "label",
    # Derived from `label` by the name rule (DISCOVER-03, migration 0022) and
    # written in the same statement, so the two can never disagree.
    "label_key",
    # Folded copies of the four searched and sorted text fields (HARDEN-06,
    # DEC-185, migration 0033), written in the same statement as the text.
    "title_search_key",
    "artist_search_key",
    "album_search_key",
    "label_search_key",
    "genre",
    "key",
    "bpm",
    "year",
    "duration_seconds",
    "rating",
    "play_count",
    "colour",
    "date_added",
    "comment",
    "bitrate",
    "created_at",
    "updated_at",
)

_INSERT_SQL = (
    f"INSERT INTO tracks ({', '.join(_COLUMNS)}) "
    f"VALUES ({', '.join('?' for _ in _COLUMNS)})"
)

_PLAY_COUNT_SQL = (
    "INSERT INTO play_counts (track_id, read_id, play_count) VALUES (?, ?, ?)"
)

_UPDATE_SQL = (
    "UPDATE tracks SET "
    + ", ".join(f"{column} = ?" for column in _COLUMNS)
    + " WHERE id = ?"
)

_SELECT = "SELECT * FROM tracks"

# Both layers of the six exportable fields, for every track, in one statement
# (EXPORT-04, DEC-079). Neither layer is resolved here: the COALESCE the browse
# query uses is a mirror of ``effective_value``, and a third spelling inside the
# one read that produces a file a user loads into Rekordbox is a third thing to
# keep in step. ``ExportTrackValues`` resolves it in Python instead.
#
# Ordered by id so a paged read and a streamed one see the same sequence, and
# so a failure part way through is a prefix rather than an arbitrary subset.
_EXPORT_VALUES_SQL = (
    "SELECT tracks.id AS id,"
    " tracks.rekordbox_track_id AS rekordbox_track_id,"
    " tracks.key AS key,"
    " tracks.bpm AS bpm,"
    " tracks.genre AS genre,"
    " tracks.label AS label,"
    " tracks.year AS year,"
    " tracks.rating AS rating,"
    " meta.key AS override_key,"
    " meta.bpm AS override_bpm,"
    " meta.genre AS override_genre,"
    " meta.label AS override_label,"
    " meta.year AS override_year,"
    " meta.rating AS cuepoint_rating,"
    # The key is not DEC-079's two layers (DEC-201): Rekordbox's own `key` above
    # is never exported as the track's key, so the row carries the pieces the
    # resolver needs instead (``services/key_resolver.py``).
    f" CASE WHEN meta.key IS NULL THEN NULL ELSE {KEY_LATEST_SOURCE_SQL} END"
    " AS override_key_source,"
    f" {KEY_BEATPORT_SQL} AS beatport_key"
    " FROM tracks"
    f"{JOINS[METADATA_ALIAS]}{JOINS[MATCH_ALIAS]}{JOINS[MATCH_CANDIDATE_ALIAS]}"
    " ORDER BY tracks.id"
)

# Rows the export read materializes at a time. A whole-library export reads
# every track, and 50,000 rows of fourteen columns is a list nobody needs in
# memory at once when the caller consumes them one by one.
EXPORT_VALUES_BATCH_SIZE = 2000


def _credit_changed(
    before: Tuple[Optional[str], Optional[str]],
    after: Tuple[Optional[str], Optional[str]],
) -> bool:
    """True when a track's artist or remixer credit is different text.

    ``None`` and ``""`` are the same empty credit — Rekordbox writes both — so
    moving between them rewrites nothing.
    """
    return tuple(value or "" for value in before) != tuple(
        value or "" for value in after
    )


def _search_joins() -> str:
    """The joins a text search reads through (CLEAN-05, FLW-5): the effective
    label, and the key's. In dependency order, which is not the alphabet's."""
    return joins_sql(SEARCH_JOINS)


@dataclass(frozen=True)
class RelinkedTrack:
    """A track whose Rekordbox TrackID changed but whose file did not (DEC-002).

    Attributes:
        rekordbox_track_id: The TrackID the export now uses.
        previous_rekordbox_track_id: The TrackID the library held before.
        file_path: The path both agree on, which is what matched them.
    """

    rekordbox_track_id: str
    previous_rekordbox_track_id: str
    file_path: str

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for the API. A public shape; extend rather than rename.

        Here rather than in the diff because a refresh preview carries these in
        a ``Category`` alongside track and playlist summaries, and that class
        serializes whatever it holds by asking it. Without this, a diff for a
        collection Rekordbox had renumbered could be computed and then not sent
        — which is what happened, and is why LIBRARY-12's end-to-end run exists.
        """
        return {
            "rekordbox_track_id": self.rekordbox_track_id,
            "previous_rekordbox_track_id": self.previous_rekordbox_track_id,
            "file_path": self.file_path,
        }


@dataclass(frozen=True)
class BulkUpsertResult:
    """What one bulk upsert changed.

    Attributes:
        inserted: Tracks the library had not seen before.
        updated: Tracks matched to an existing row and refreshed.
        relinked: Every track matched by path because Rekordbox had renumbered
            it. Listed rather than counted because DEC-002 requires re-links to
            be reported: a user whose library was rebuilt should be able to see
            which tracks kept their tags and why.
        unclaimed_track_ids: Library rows no incoming track matched — the tracks
            that are no longer in the export. An import ignores them, because an
            import only ever adds and updates. A refresh deletes them (DEC-003),
            and taking them from the same pass that did the matching is what
            keeps the two from ever disagreeing about which rows those are.
        play_counts_stored: ``play_counts`` rows written for the read this
            upsert was given (STATS-01); zero when it was given none.
        inserted_track_ids: The library ids the inserted tracks were given,
            sorted (M517): what lets a refresh say which tracks are new.
    """

    inserted: int = 0
    updated: int = 0
    relinked: Tuple[RelinkedTrack, ...] = ()
    unclaimed_track_ids: Tuple[int, ...] = ()
    play_counts_stored: int = 0
    inserted_track_ids: Tuple[int, ...] = ()

    @property
    def total(self) -> int:
        """Tracks written, inserted and updated together."""
        return self.inserted + self.updated

    @property
    def relinked_count(self) -> int:
        """How many tracks were matched by path after a renumbering."""
        return len(self.relinked)

    @property
    def unclaimed_count(self) -> int:
        """How many library rows the export no longer contains."""
        return len(self.unclaimed_track_ids)


class TrackRepository(ITrackRepository):
    """Reads and writes library tracks."""

    def __init__(self, database_service: IDatabaseService) -> None:
        self._db = database_service

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _values(track: LibraryTrack) -> tuple:
        data = track.to_dict()
        data["label_key"] = label_key_of(track.label)
        data["title_search_key"] = search_fold(track.title)
        data["artist_search_key"] = search_fold(track.artist)
        data["album_search_key"] = _folded_or_none(track.album)
        data["label_search_key"] = _folded_or_none(track.label)
        return tuple(data[column] for column in _COLUMNS)

    @staticmethod
    def _read_back_inserted(
        conn: Any, tracks: List[LibraryTrack]
    ) -> List[Tuple[int, LibraryTrack]]:
        """Each track just inserted, with its new id.

        ``executemany`` reports no id per row, so the ids are read back by
        ``rekordbox_track_id``, which is unique (migration 0002). The one
        read-back both the credits and the play history (STATS-01) are written
        from, so a track costs no query of its own.
        """
        by_rekordbox_id = {track.rekordbox_track_id: track for track in tracks}
        wanted = list(by_rekordbox_id)
        found: List[Tuple[int, LibraryTrack]] = []
        for start in range(0, len(wanted), CHUNK_SIZE):
            chunk = wanted[start : start + CHUNK_SIZE]
            placeholders = ", ".join("?" for _ in chunk)
            for row in conn.execute(
                "SELECT id, rekordbox_track_id FROM tracks"
                f" WHERE rekordbox_track_id IN ({placeholders})",
                tuple(chunk),
            ):
                found.append(
                    (int(row["id"]), by_rekordbox_id[row["rekordbox_track_id"]])
                )
        return found

    @staticmethod
    def _credits_of_inserted(
        conn: Any, tracks: List[LibraryTrack]
    ) -> List[CreditSource]:
        """The credit sources of tracks just inserted, with their new ids."""
        return [
            (track_id, track.artist, track.remixer)
            for track_id, track in TrackRepository._read_back_inserted(conn, tracks)
        ]

    # ------------------------------------------------------------------ write

    def add(self, track: LibraryTrack) -> LibraryTrack:
        """Insert a track and return it with its assigned ``id``.

        Raises:
            sqlite3.IntegrityError: If a track with the same
                ``rekordbox_track_id`` already exists.
        """
        with self._db.transaction(join_existing=True) as conn:
            cursor = conn.execute(_INSERT_SQL, self._values(track))
            track.id = int(cursor.lastrowid or 0)
            write_credits(conn, [(track.id, track.artist, track.remixer)])
        return track

    def add_many(self, tracks: Iterable[LibraryTrack]) -> int:
        """Insert many tracks in one transaction.

        A Rekordbox import inserts thousands of rows; one transaction for the
        batch rather than one per row is the difference between seconds and
        minutes, and it means a failed import leaves nothing behind.

        Returns:
            Number of tracks inserted.
        """
        incoming = list(tracks)
        rows = [self._values(track) for track in incoming]
        if not rows:
            return 0
        with self._db.transaction(join_existing=True) as conn:
            conn.executemany(_INSERT_SQL, rows)
            write_credits(conn, self._credits_of_inserted(conn, incoming))
        return len(rows)

    def update(self, track: LibraryTrack) -> LibraryTrack:
        """Persist changes to an existing track, refreshing ``updated_at``.

        Raises:
            ValueError: If the track has no ``id`` (never persisted).
        """
        if track.id is None:
            raise ValueError("Cannot update a track that has no id")
        track.touch()
        with self._db.transaction(join_existing=True) as conn:
            before = conn.execute(
                "SELECT artist, remixer FROM tracks WHERE id = ?", (track.id,)
            ).fetchone()
            conn.execute(_UPDATE_SQL, (*self._values(track), track.id))
            # Only when a credit changed: an edit to the BPM is not a reason to
            # rewrite who made the track (DISCOVER-03).
            if before is not None and _credit_changed(
                (before["artist"], before["remixer"]), (track.artist, track.remixer)
            ):
                write_credits(conn, [(track.id, track.artist, track.remixer)])
        return track

    def delete(self, track_id: int) -> bool:
        """Delete a track by id. Returns True if a row was removed."""
        with self._db.transaction(join_existing=True) as conn:
            cursor = conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
            return cursor.rowcount > 0

    def delete_many(self, track_ids: Iterable[int]) -> int:
        """Delete tracks by library id, in one transaction.

        The form a refresh needs: ``upsert_many_from_rekordbox`` reports the
        rows it did not claim as ids, and those are exactly the tracks the
        export no longer contains (DEC-003).

        Deleting cascades — playlist membership goes with the track (LIBRARY-03),
        its field history goes with it (FOUNDATION-08), and from Phase 6 so does
        anything else that references it. That is why LIBRARY-08's seam must be
        consulted first, and why this method is on the watched list in
        ``tests/unit/services/test_reference_check_seam.py``.

        Returns:
            Number of tracks deleted.
        """
        ids = [int(value) for value in track_ids]
        if not ids:
            return 0
        deleted = 0
        with self._db.transaction(join_existing=True) as conn:
            for track_id in ids:
                cursor = conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
                deleted += cursor.rowcount
        return deleted

    def delete_by_rekordbox_ids(self, rekordbox_track_ids: Iterable[str]) -> int:
        """Delete tracks by Rekordbox TrackID (DEC-003 refresh removal).

        Returns:
            Number of tracks deleted.
        """
        ids = [
            str(value).strip() for value in rekordbox_track_ids if str(value).strip()
        ]
        if not ids:
            return 0
        deleted = 0
        with self._db.transaction(join_existing=True) as conn:
            for rekordbox_id in ids:
                cursor = conn.execute(
                    "DELETE FROM tracks WHERE rekordbox_track_id = ?", (rekordbox_id,)
                )
                deleted += cursor.rowcount
        return deleted

    # ------------------------------------------------------------------- read

    def get(self, track_id: int) -> Optional[LibraryTrack]:
        """Return a track by primary key, or None."""
        row = (
            self._db.connect()
            .execute(f"{_SELECT} WHERE id = ?", (track_id,))
            .fetchone()
        )
        return LibraryTrack.from_row(row) if row is not None else None

    def find_by_rekordbox_id(self, rekordbox_track_id: str) -> Optional[LibraryTrack]:
        """Return the track with this Rekordbox TrackID, or None."""
        identifier = str(rekordbox_track_id).strip()
        if not identifier:
            return None
        row = (
            self._db.connect()
            .execute(f"{_SELECT} WHERE rekordbox_track_id = ?", (identifier,))
            .fetchone()
        )
        return LibraryTrack.from_row(row) if row is not None else None

    def find_by_normalized_path(self, normalized: str) -> Optional[LibraryTrack]:
        """Return a track whose normalized path matches, or None.

        The path index is not unique, so more than one row can match after a
        file move. The lowest id wins, deterministically, rather than leaving
        the choice to SQLite's row order.
        """
        if not normalized:
            return None
        row = (
            self._db.connect()
            .execute(
                f"{_SELECT} WHERE normalized_path = ? ORDER BY id LIMIT 1",
                (normalized,),
            )
            .fetchone()
        )
        return LibraryTrack.from_row(row) if row is not None else None

    def track_ids_by_normalized_path(
        self, normalized: Sequence[str]
    ) -> Dict[str, List[int]]:
        """The ids of the tracks that hold each of these normalized paths.

        A path no track holds is left out. The path index answers it, a chunk
        at a time.
        """
        wanted = sorted({path for path in normalized if path})
        found: Dict[str, List[int]] = {}
        conn = self._db.connect()
        for start in range(0, len(wanted), CHUNK_SIZE):
            chunk = wanted[start : start + CHUNK_SIZE]
            marks = ", ".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT id, normalized_path FROM tracks"
                f" WHERE normalized_path IN ({marks}) ORDER BY id",
                tuple(chunk),
            )
            for row in rows:
                found.setdefault(str(row[1]), []).append(int(row[0]))
        return found

    def find_by_path(self, file_path: str) -> Optional[LibraryTrack]:
        """Return a track matching this path, normalizing it first."""
        return self.find_by_normalized_path(normalize_path(file_path))

    def resolve_identity(
        self, rekordbox_track_id: str, file_path: Optional[str]
    ) -> Optional[IdentityMatch]:
        """Find the library track an incoming Rekordbox track refers to.

        Applies DEC-002: TrackID first, normalized path as fallback, with
        re-links flagged. See
        :func:`cuepoint.models.library_track.resolve_identity`.
        """
        return resolve_identity(
            rekordbox_track_id,
            file_path,
            self.find_by_rekordbox_id,
            self.find_by_normalized_path,
        )

    def list_all(
        self, limit: Optional[int] = None, offset: int = 0
    ) -> List[LibraryTrack]:
        """Return tracks ordered by artist then title.

        ``limit`` is optional but callers displaying a library should pass one:
        a full read of a 50,000-track library materializes every row.
        """
        sql = (
            f"{_SELECT} ORDER BY artist_search_key, artist, title_search_key, title, id"
        )
        params: tuple = ()
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params = (int(limit), int(offset))
        rows = self._db.connect().execute(sql, params).fetchall()
        return [LibraryTrack.from_row(row) for row in rows]

    def search(
        self, query: str, limit: int = 50, offset: int = 0
    ) -> List[LibraryTrack]:
        """Return tracks matching ``query``, ordered by artist then title.

        Substring match across title, artist, album and label, ignoring case
        and accents (DEC-185): the query and the stored keys are both folded.
        Deliberately LIKE rather than FTS5: SHELL-04 needs one reviewable
        contract now, and Phase 4 can add ranking behind the same response.
        """
        pattern, sql, params = search_clause(query)
        if pattern is None:
            return []
        rows = (
            self._db.connect()
            .execute(
                # ``tracks.*`` rather than ``*``: the metadata table the label is
                # searched through has columns named key, bpm and genre too.
                f"SELECT tracks.* FROM tracks{_search_joins()} WHERE {sql} "
                "ORDER BY tracks.artist_search_key, tracks.artist,"
                " tracks.title_search_key, tracks.title, tracks.id "
                "LIMIT ? OFFSET ?",
                (*params, int(limit), int(offset)),
            )
            .fetchall()
        )
        return [LibraryTrack.from_row(row) for row in rows]

    def search_count(self, query: str) -> int:
        """Return how many tracks match ``query``, ignoring paging.

        Separate from :meth:`search` so a caller can say "showing 20 of 340"
        without reading 340 rows to find out.
        """
        pattern, sql, params = search_clause(query)
        if pattern is None:
            return 0
        row = (
            self._db.connect()
            .execute(
                f"SELECT count(*) AS n FROM tracks{_search_joins()} WHERE {sql}", params
            )
            .fetchone()
        )
        return int(row["n"]) if row is not None else 0

    def _checked(self, query: Optional[BrowseQuery]) -> BrowseQuery:
        """Validate a browse request, including what its rules name (ORG-05).

        Two refusals, and the second is the one that needs a database.
        :meth:`~cuepoint.persistence.track_query.BrowseQuery.validated` decides
        whether the clauses make sense; ``check_rule_references`` decides
        whether the tag and Collection ids they carry still name rows, and
        whether one of those rows is a Smart Collection a rule may not be built
        on (DEC-060).

        Every read that takes a query goes through here, because a check one
        entry point skips is a check that does not exist: the filter that would
        be refused in the table would come back as an empty facet list instead.
        """
        valid = (query or BrowseQuery()).validated()
        check_rule_references(self._db.connect(), valid.rules)
        return valid

    def browse(
        self,
        query: Optional[BrowseQuery] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[LibraryTrack]:
        """Return one window of the library, scoped, ordered and paged.

        The read behind the Library table (LIBUI-01, DEC-040). Unlike
        :meth:`search`, a blank text query means *everything in scope* rather
        than nothing: a table with an empty search box shows the library, while
        a search box with nothing typed in it is not a request to read one.

        ``limit`` and ``offset`` are clamped rather than trusted — this is
        reached from an HTTP handler — and the ordering always ends with the
        row id, so paging cannot repeat or skip a row where sort values tie.

        Args:
            query: What to show. Defaults to the whole library in the default
                order.
            limit: Rows to return, clamped to ``BROWSE_LIMIT_MAX``.
            offset: Rows to skip, clamped to zero or more.

        Raises:
            BrowseQueryError: If the sort or direction is not one that exists,
                or the sort needs a scope it was not given.
        """
        sql, params = build_select(self._checked(query), limit, offset)
        rows = self._db.connect().execute(sql, params).fetchall()
        return [LibraryTrack.from_row(row) for row in rows]

    def browse_ids(
        self,
        query: Optional[BrowseQuery] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[int]:
        """Return the ids :meth:`browse` would return, in the same order.

        The same predicate and ordering with a narrower projection, so a
        selection can name rows the table has not loaded (DEC-045) without a
        second query path that could disagree about which rows those are.
        """
        sql, params = build_select_ids(self._checked(query), limit, offset)
        rows = self._db.connect().execute(sql, params).fetchall()
        return [int(row["id"]) for row in rows]

    def browse_queue(
        self,
        query: Optional[BrowseQuery] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[QueueTrack]:
        """Return what :meth:`browse` would return, as playable queue entries.

        The same predicate and ordering with a queue-shaped projection, so the
        queue a double-click builds is in exactly the order the table shows
        (PLAYER-05, DEC-012) without a second query path that could disagree.
        """
        sql, params = build_select_queue(self._checked(query), limit, offset)
        rows = self._db.connect().execute(sql, params).fetchall()
        return [QueueTrack.from_row(row) for row in rows]

    def browse_count(self, query: Optional[BrowseQuery] = None) -> int:
        """Return how many tracks :meth:`browse` would return, ignoring paging.

        The number a table needs to say "showing 100 of 47,913" and to size its
        scrollbar, so it is asked once per query rather than inferred from a
        window. Built from the same predicate as the rows it counts, in
        ``track_query``, because a count of a different set of rows is worse
        than no count at all.

        Raises:
            BrowseQueryError: As :meth:`browse` does.
        """
        sql, params = build_count(self._checked(query))
        row = self._db.connect().execute(sql, params).fetchone()
        return int(row["n"]) if row is not None else 0

    def key_file_counts(self, query: Optional[BrowseQuery] = None) -> Dict[str, int]:
        """Return, per Camelot code, how many tracks show only the file's key.

        DEC-324: a track with no correction and no accepted match still shows
        the key Rekordbox read from its file; the Keys page marks those "?".
        """
        sql, params = build_key_file_counts(self._checked(query))
        rows = self._db.connect().execute(sql, params).fetchall()
        return {str(row["raw_value"]): int(row["n"]) for row in rows}

    def facet_values(
        self, query: Optional[BrowseQuery] = None, field: str = "genre", limit: int = 0
    ) -> Facet:
        """Return which values a field takes in the current view, with counts.

        What a filter list is built from (LIBUI-02, LIBUI-08). Computed over
        the playlist scope, the text query and every filter *except* this
        field's own, so choosing one genre still leaves the other genres
        choosable — see :func:`~cuepoint.persistence.track_query.facet_query`.

        The counts come from the library, not from the loaded window: a facet
        that counted only what is on screen would say "House (100)" for every
        library.

        Args:
            query: The current view. Defaults to the whole library.
            field: A facetable field name.
            limit: Values to return; ``0`` means the default page size. One
                more than the limit is read internally so ``truncated`` can be
                answered without a second query.

        Raises:
            FilterRuleError: If the field cannot be filtered.
            BrowseQueryError: Via :meth:`browse`'s validation.
        """
        spec = field_spec(field)
        browse_query = self._checked(query)
        page = clamp_facet_limit(limit or None)

        # A tag is not a column, so its values come from the link table rather
        # than from a GROUP BY on `tracks` — but everything after that is the
        # same, and shares the code below so the two cannot disagree about the
        # "no value" bucket or about what `truncated` means.
        if spec.type == TYPE_TAG:
            sql, params = build_tag_facet_values(browse_query, page)
            count_sql, count_params = build_tag_facet_totals(browse_query)
            labelled = True
        else:
            sql, params = build_facet_values(browse_query, spec.name, page)
            count_sql, count_params = build_facet_value_count(browse_query, spec.name)
            labelled = False

        rows = self._db.connect().execute(sql, params).fetchall()

        truncated = len(rows) > page
        named = tuple(
            FacetValue(
                value=str(row["raw_value"]),
                count=int(row["n"]),
                label=str(row["label"]) if labelled else None,
            )
            for row in rows[:page]
        )

        totals = self._db.connect().execute(count_sql, count_params).fetchone()
        distinct = int(totals["values_count"] or 0) if totals is not None else 0
        missing = int(totals["missing"] or 0) if totals is not None else 0

        # The "no value" bucket comes from the totals rather than the value
        # rows, so it is always offered when it exists — a limit cannot cut it
        # off, however many values are more common than it. It sits last
        # whatever its count, because it is not a value.
        gap = (FacetValue(value=None, count=missing),) if missing else ()

        return Facet(
            field=spec.name,
            values=named + gap,
            truncated=truncated,
            # The gap counts as one of the choices offered, so "showing 100 of
            # 240" stays true when one of them is "no genre".
            total_values=distinct + (1 if missing else 0),
        )

    def facet_range(
        self, query: Optional[BrowseQuery] = None, field: str = "bpm"
    ) -> FacetRange:
        """Return the span of a numeric field in the current view.

        Both ends and how many tracks have no value, which is what a range
        control needs to draw itself honestly rather than treating a missing
        BPM as zero.

        Raises:
            FilterRuleError: If the field cannot be filtered.
            BrowseQueryError: If the field is not numeric.
        """
        spec = field_spec(field)
        sql, params = build_facet_range(self._checked(query), spec.name)
        row = self._db.connect().execute(sql, params).fetchone()
        if row is None:
            return FacetRange(field=spec.name)
        return FacetRange(
            field=spec.name,
            minimum=None if row["low"] is None else float(row["low"]),
            maximum=None if row["high"] is None else float(row["high"]),
            missing=int(row["missing"] or 0),
        )

    def facet_sum(
        self, query: Optional[BrowseQuery] = None, field: str = "duration_seconds"
    ) -> FacetSum:
        """Return the track count and the total of a numeric field in the view.

        The view's own rules all apply, the field's included, so the total is
        that of exactly the tracks shown. A track with no value adds nothing
        and is counted in ``missing``.

        Raises:
            FilterRuleError: If the field cannot be filtered.
            BrowseQueryError: If the field is not numeric.
        """
        spec = field_spec(field)
        sql, params = build_facet_sum(self._checked(query), spec.name)
        row = self._db.connect().execute(sql, params).fetchone()
        if row is None:
            return FacetSum()
        return FacetSum(
            total=int(row["total"] or 0),
            sum=float(row["total_sum"] or 0),
            missing=int(row["missing"] or 0),
        )

    def count(self) -> int:
        """Return the number of tracks in the library."""
        row = self._db.connect().execute("SELECT count(*) AS n FROM tracks").fetchone()
        return int(row["n"]) if row is not None else 0

    def key_notation_counts(self) -> Tuple[int, int]:
        """Return ``(Camelot keys, other keys)`` among the imported keys.

        What decides the notation an override is stored in (CLEAN-05): the
        one most of the library already uses. Counted here, in one pass over
        the column, rather than by reading fifty thousand keys into Python.
        """
        row = (
            self._db.connect()
            .execute(
                "SELECT"
                " COALESCE(SUM(CASE WHEN TRIM(key) GLOB '[1-9][ABab]'"
                " OR TRIM(key) GLOB '1[0-2][ABab]' THEN 1 ELSE 0 END), 0) AS camelot,"
                " COALESCE(SUM(CASE WHEN TRIM(key) <> '' THEN 1 ELSE 0 END), 0) AS keyed"
                " FROM tracks WHERE key IS NOT NULL"
            )
            .fetchone()
        )
        camelot = int(row["camelot"])
        return camelot, int(row["keyed"]) - camelot

    def iter_export_values(
        self, batch_size: int = EXPORT_VALUES_BATCH_SIZE
    ) -> Iterator[ExportTrackValues]:
        """Stream every track's two exportable layers, in id order (EXPORT-04).

        A LEFT JOIN, so a track nobody has touched in CuePoint arrives with
        five ``None`` overrides rather than being left out: the export writes
        the effective value of every track in the file, and a track with no
        overrides is one whose effective value is the import's own.

        Streamed rather than returned as a list because the caller is building
        a map of the whole library and does not need a second copy of it beside
        the first.
        """
        cursor = self._db.connect().execute(_EXPORT_VALUES_SQL)
        try:
            while True:
                rows = cursor.fetchmany(max(1, int(batch_size)))
                if not rows:
                    return
                for row in rows:
                    yield ExportTrackValues.from_row(row)
        finally:
            cursor.close()

    def get_many(self, track_ids: Iterable[int]) -> List[LibraryTrack]:
        """Return the tracks these ids name, once each, in the order given.

        An id that names no track is left out rather than raised: a group or a
        page read a moment ago can name a track a refresh has since removed.
        Chunked, so a long list stays under SQLite's parameter limit.
        """
        wanted = unique_ids(track_ids)
        found: Dict[int, LibraryTrack] = {}
        connection = self._db.connect()
        for chunk in chunked(wanted, CHUNK_SIZE):
            placeholders = ", ".join("?" for _ in chunk)
            for row in connection.execute(
                f"{_SELECT} WHERE id IN ({placeholders})", chunk
            ):
                found[int(row["id"])] = LibraryTrack.from_row(row)
        return [found[track_id] for track_id in wanted if track_id in found]

    def clean_states(self, track_ids: Iterable[int]) -> Dict[int, TrackCleanState]:
        """Return what each existing track's row says about Clean (CLEAN-11).

        One query per chunk: a window of a hundred rows asks once, not a
        hundred times. Ids that are not library tracks are absent.
        """
        wanted = unique_ids(track_ids)
        found: Dict[int, TrackCleanState] = {}
        connection = self._db.connect()
        for chunk in chunked(wanted, CHUNK_SIZE):
            for row in connection.execute(build_clean_states(len(chunk)), chunk):
                state = TrackCleanState.from_row(row)
                found[state.track_id] = state
        return found

    def review_before(
        self, track_ids: Iterable[int]
    ) -> Dict[int, Tuple[Optional[str], Optional[str], Optional[str]]]:
        """Return each track's ``(key, key_source, genre)`` before its match.

        The key is Camelot (the shown key without the match) and its source is
        ``yours`` (a correction), ``file`` or ``None``; the genre is the
        track's own, never one a match applied. A track that has none, or an id
        that names no track, answers ``None``.
        """
        wanted = unique_ids(track_ids)
        found: Dict[int, Tuple[Optional[str], Optional[str], Optional[str]]] = {}
        connection = self._db.connect()
        for chunk in chunked(wanted, CHUNK_SIZE):
            for row in connection.execute(build_review_before(len(chunk)), chunk):
                genre = str(row["genre"]).strip() if row["genre"] else None
                found[int(row["id"])] = (
                    row["key"] or None,
                    row["key_source"] or None,
                    genre or None,
                )
        return found

    def review_rows(self, track_ids: Iterable[int]) -> List[Dict[str, Any]]:
        """Return an exported review row per existing track, in the order given.

        The track's effective values and match state beside the candidate the
        state points at, every candidate column prefixed ``candidate_``.
        """
        wanted = unique_ids(track_ids)
        found: Dict[int, Dict[str, Any]] = {}
        connection = self._db.connect()
        for chunk in chunked(wanted, CHUNK_SIZE):
            for row in connection.execute(build_review_rows(len(chunk)), chunk):
                found[int(row["id"])] = dict(row)
        return [found[track_id] for track_id in wanted if track_id in found]

    def exists(self, rekordbox_track_id: str) -> bool:
        """Return True if a track with this Rekordbox TrackID is stored."""
        return self.find_by_rekordbox_id(rekordbox_track_id) is not None

    # ----------------------------------------------------------------- upsert

    def upsert_from_rekordbox(
        self, track: LibraryTrack
    ) -> tuple[LibraryTrack, str, bool]:
        """Insert or update an incoming Rekordbox track, applying DEC-002.

        Returns:
            ``(track, action, relinked)`` where ``action`` is ``"inserted"`` or
            ``"updated"`` and ``relinked`` is True when an existing track was
            matched by path because Rekordbox had renumbered it. Callers report
            re-links rather than applying them silently.
        """
        match = self.resolve_identity(track.rekordbox_track_id, track.file_path)
        if match is None:
            return self.add(track), "inserted", False

        existing = match.track
        track.id = existing.id
        # created_at belongs to the row, not to the incoming export.
        track.created_at = existing.created_at
        track.updated_at = utc_now_iso()
        return self.update(track), "updated", match.relinked

    # ----------------------------------------------------------- bulk upsert

    def upsert_many_from_rekordbox(
        self,
        tracks: Iterable[LibraryTrack],
        batch_size: int = _UPSERT_BATCH_SIZE,
        *,
        read_id: Optional[int] = None,
        baseline: bool = False,
    ) -> BulkUpsertResult:
        """Insert or update a whole collection, applying DEC-002 identity.

        The bulk form of :meth:`upsert_from_rekordbox`, and it exists because
        that method cannot be looped. It runs two lookups and a write per track,
        each in **its own transaction**: fifty thousand tracks would be fifty
        thousand commits, which is the difference between seconds and an hour.

        It is not a second identity rule. The same
        :func:`~cuepoint.models.library_track.plan_identities` decides every
        match, resolving the whole export together so the order of tracks in
        the file never matters (it takes the two lookups as dictionaries, the
        single-track :func:`~cuepoint.models.library_track.resolve_identity`
        as callables). The refresh preview uses the same function, so the two
        cannot drift.

        **Identity is resolved against the library as it was before this import
        began.** The maps are built once, up front, and a row already written by
        this same import is never matched again. Both halves matter:

        - Without the snapshot, two incoming tracks sharing a file path would
          collapse into one row — the second would path-match the row the first
          had just inserted and overwrite it. Rekordbox says they are two
          tracks, and the library must agree.
        - Without the claim set, the same would happen through an update.

        The cost is holding the identity of every existing track in memory —
        roughly 25 MB at fifty thousand tracks, freed when the import ends. A
        per-batch query instead would be smaller but would see this import's own
        writes, which is the behaviour above that has to be avoided.

        Args:
            tracks: Incoming tracks, in any order.
            batch_size: Rows per ``executemany``. Everything is still one
                transaction; this only bounds the size of a single statement.
            read_id: The ``library_reads`` row this upsert belongs to
                (STATS-01). ``None`` keeps no play history, exactly as before.
            baseline: Whether this is the library's first read, the only one
                that stores a count that did not change (DEC-168).

        Returns:
            A :class:`BulkUpsertResult` with the counts and every re-link.

        **Play history (DEC-137).** Given a ``read_id`` it also stores, in the
        same transaction, the counts that moved: an update stores the incoming
        count when it is known and differs from the stored one (or always on the
        baseline), so unknown to known stores, known to unknown stores nothing,
        and up and down both store; a new track stores its first known count.
        A re-link updates the row, so the history stays on the same ``id``.

        Note:
            Inserted tracks are **not** stamped with their new ``id`` —
            ``executemany`` does not report one per row. Callers needing ids
            read them back; ``PlaylistRepository`` already does.
        """
        incoming = []
        seen_ids: set = set()
        repeated = 0
        for track in tracks:
            # A TrackID is unique in the library. An export that repeats one
            # (hand-edited, or two exports merged) keeps its first track; the
            # later ones are counted and left out rather than failing the import.
            if track.rekordbox_track_id in seen_ids:
                repeated += 1
                continue
            seen_ids.add(track.rekordbox_track_id)
            incoming.append(track)
        if repeated:
            _logger.warning(
                "[library] Skipped %s track(s) that repeat an earlier TrackID; "
                "the first one of each ID was kept",
                repeated,
            )
        by_rekordbox_id, by_path = self.identity_snapshot()
        unclaimed = {
            track.id: track
            for track in by_rekordbox_id.values()
            if track.id is not None
        }
        if not incoming:
            # Still a real answer: an empty export claims nothing, so every row
            # in the library is unclaimed. A refresh against an emptied
            # collection has to be able to say that.
            return BulkUpsertResult(unclaimed_track_ids=tuple(sorted(unclaimed)))

        claimed: set = set()
        matches = plan_identities(incoming, by_rekordbox_id, by_path)

        inserted = 0
        updated = 0
        relinked: List[RelinkedTrack] = []
        insert_rows: List[tuple] = []
        update_rows: List[tuple] = []
        # The credits each flush has to write beside it (DISCOVER-03): every
        # inserted track's, and an updated track's only when a credit changed.
        inserted_tracks: List[LibraryTrack] = []
        recredited: List[CreditSource] = []
        # The play history to write beside them (STATS-01): updated tracks
        # already have their ids; inserted ones get theirs from the read-back
        # the credits need anyway.
        stored_counts = 0
        played_updates: List[tuple] = []
        new_ids: List[int] = []

        def flush_inserts(conn: Any) -> None:
            nonlocal stored_counts
            # Updates first. A relink gives up its row's old TrackID, and a new
            # track in this export may take it: inserted before the relink is
            # written, it meets the row still holding that id and the unique
            # TrackID fails the whole import. A relink's new id may be one a
            # row held at the start, but every id that changes hands was parked
            # under a placeholder first (_park_contested_track_ids), so the
            # updates cannot collide with it.
            if update_rows:
                flush_updates(conn)
            conn.executemany(_INSERT_SQL, insert_rows)
            stored = self._read_back_inserted(conn, inserted_tracks)
            new_ids.extend(track_id for track_id, _ in stored)
            write_credits(
                conn, [(track_id, t.artist, t.remixer) for track_id, t in stored]
            )
            if read_id is not None:
                # A new track's first known count is its own baseline.
                rows = [
                    (track_id, read_id, t.play_count)
                    for track_id, t in stored
                    if t.play_count is not None
                ]
                if rows:
                    conn.executemany(_PLAY_COUNT_SQL, rows)
                    stored_counts += len(rows)
            insert_rows.clear()
            inserted_tracks.clear()

        def flush_updates(conn: Any) -> None:
            nonlocal stored_counts
            conn.executemany(_UPDATE_SQL, update_rows)
            write_credits(conn, recredited)
            if played_updates:
                conn.executemany(_PLAY_COUNT_SQL, played_updates)
                stored_counts += len(played_updates)
                played_updates.clear()
            update_rows.clear()
            recredited.clear()

        with self._db.transaction(join_existing=True) as conn:
            self._park_contested_track_ids(conn, incoming, matches, by_rekordbox_id)
            for track, match in zip(incoming, matches):
                existing = match.track if match is not None else None
                if existing is None or existing.id in claimed:
                    insert_rows.append(self._values(track))
                    inserted_tracks.append(track)
                    inserted += 1
                else:
                    claimed.add(existing.id)
                    unclaimed.pop(existing.id, None)
                    track.id = existing.id
                    # created_at belongs to the row, not to the incoming export.
                    track.created_at = existing.created_at
                    track.updated_at = utc_now_iso()
                    update_rows.append((*self._values(track), existing.id))
                    if (
                        read_id is not None
                        and track.play_count is not None
                        and (baseline or existing.play_count != track.play_count)
                    ):
                        played_updates.append((existing.id, read_id, track.play_count))
                    if existing.id is not None and _credit_changed(
                        (existing.artist, existing.remixer),
                        (track.artist, track.remixer),
                    ):
                        recredited.append((existing.id, track.artist, track.remixer))
                    updated += 1
                    if match is not None and match.relinked:
                        relinked.append(
                            RelinkedTrack(
                                rekordbox_track_id=track.rekordbox_track_id,
                                previous_rekordbox_track_id=(
                                    existing.rekordbox_track_id
                                ),
                                file_path=track.file_path,
                            )
                        )

                if len(insert_rows) >= batch_size:
                    flush_inserts(conn)
                if len(update_rows) >= batch_size:
                    flush_updates(conn)

            if update_rows:
                flush_updates(conn)
            if insert_rows:
                flush_inserts(conn)

        return BulkUpsertResult(
            inserted=inserted,
            updated=updated,
            relinked=tuple(relinked),
            unclaimed_track_ids=tuple(sorted(unclaimed)),
            play_counts_stored=stored_counts,
            inserted_track_ids=tuple(sorted(new_ids)),
        )

    @staticmethod
    def _park_contested_track_ids(
        conn: Any,
        incoming: List[LibraryTrack],
        matches: List[Any],
        by_rekordbox_id: Dict[str, LibraryTrack],
    ) -> None:
        """Move aside the TrackIDs that rows are about to trade or give up.

        TrackID is unique, and a renumbering can have two rows swap ids, or a
        row take an id a departed row still holds, so writing the new ids in any
        order could collide. Every row that will change id, and every row that
        holds an id some incoming track now wants but does not get that row, is
        first given a unique placeholder (the old id is kept inside it). The
        real writes then cannot collide, whatever order they happen in.
        """
        park: Dict[int, str] = {}
        wanted: Dict[str, Any] = {}
        for track, match in zip(incoming, matches):
            tid = str(track.rekordbox_track_id).strip()
            if tid:
                wanted.setdefault(tid, match)
            if match is not None and match.relinked and match.track.id is not None:
                park[match.track.id] = match.track.rekordbox_track_id
        for tid, match in wanted.items():
            holder = by_rekordbox_id.get(tid)
            if holder is None or holder.id is None:
                continue
            if match is None or match.track.id != holder.id:
                park[holder.id] = holder.rekordbox_track_id
        if park:
            conn.executemany(
                "UPDATE tracks SET rekordbox_track_id = ? WHERE id = ?",
                [(f"{old}~replaced~{row_id}", row_id) for row_id, old in park.items()],
            )

    def ids_by_rekordbox_id(self, rekordbox_track_ids: Iterable[str]) -> Dict[str, int]:
        """Map each of these Rekordbox TrackIDs that is stored to its library id.

        Read through the open transaction when there is one, so an import sees
        the rows it has just inserted. A few ids (up to ``_LOOKUP_BELOW``) are
        looked up through the unique index in batches of ``CHUNK_SIZE``; more
        than that read the table once and keep the wanted ones. Duplicates in
        the input count once, and an id that is not stored is left out.
        """
        wanted = set(rekordbox_track_ids)
        if not wanted:
            return {}
        conn = self._db.connect()
        if len(wanted) <= _LOOKUP_BELOW:
            # A chunk of an import's marks asks about a thousand ids of a library
            # that can hold millions: the unique index answers it, where a scan
            # per chunk would read the whole table once per thousand tracks.
            found: Dict[str, int] = {}
            ordered = sorted(wanted)
            for start in range(0, len(ordered), CHUNK_SIZE):
                chunk = ordered[start : start + CHUNK_SIZE]
                marks = ", ".join("?" for _ in chunk)
                rows = conn.execute(
                    "SELECT id, rekordbox_track_id FROM tracks"
                    f" WHERE rekordbox_track_id IN ({marks})",
                    chunk,
                )
                found.update({str(row[1]): int(row[0]) for row in rows})
            return found
        rows = conn.execute("SELECT id, rekordbox_track_id FROM tracks")
        return {str(row[1]): int(row[0]) for row in rows if str(row[1]) in wanted}

    def identity_snapshot(self) -> tuple:
        """Return ``(by_rekordbox_id, by_normalized_path)`` for the whole library.

        Whole rows rather than the four columns identity strictly needs, because
        two callers share this: the bulk upsert, which needs ``id`` and
        ``created_at``, and LIBRARY-07's refresh diff, which also compares every
        Rekordbox-sourced field. One method means the two cannot drift on *what
        a match is* — and a preview that classified a track differently from the
        apply that follows it would be worse than no preview. The cost is
        roughly 35 MB at fifty thousand tracks, freed when the operation ends.

        Ordered by id so that a path shared by several rows resolves to the
        lowest one — matching :meth:`find_by_normalized_path`, which a
        single-track upsert would have used.
        """
        by_rekordbox_id: dict = {}
        by_path: dict = {}
        rows = self._db.connect().execute(f"{_SELECT} ORDER BY id")
        for row in rows:
            track = LibraryTrack.from_row(row)
            by_rekordbox_id[track.rekordbox_track_id] = track
            if track.normalized_path and track.normalized_path not in by_path:
                by_path[track.normalized_path] = track
        return by_rekordbox_id, by_path
