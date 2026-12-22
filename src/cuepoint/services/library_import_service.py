#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Library import: turning a Rekordbox export into the persistent library.

Separate from :class:`~cuepoint.services.library_service.LibraryService`, which
reads the library, because this is the other half of the Library phase and it
grows: LIBRARY-07 and LIBRARY-09 add computing and applying a refresh diff, and
LIBRARY-05 hands the whole thing to a background job. Putting all of that on the
read service would give the engine's search endpoint a dependency on the parser,
the playlist repository and the activity feed, and give the import job a
dependency on search. Each caller resolves the one it needs.

What writing an export does, in order:

1. Refuse a file that has no ``COLLECTION`` element. It would otherwise import
   as a successful import of nothing, which is worse than an error.
2. Upsert every track, applying DEC-002 identity and reporting re-links, and
   keep the play counts that moved with the read that saw them (STATS-01).
3. Delete the library rows the export no longer claimed — **refresh only**
   (DEC-003), and only once DEC-011's reference check has been consulted.
4. Replace each track's cue points and beat grid, and record that the
   library's marks have been read (WAVE-04, DEC-118).
5. Replace the mirrored playlist tree (DEC-031).
6. Record where the library came from (DEC-035).

An import and a refresh are the same pass differing only in step 3, and they run
the same code (:meth:`LibraryImportService._write_export`) rather than two
versions of it that can drift about what a write means.

All of it happens **inside one transaction**. A refresh requires that, because
it deletes: half of one would be a library missing tracks its owner never agreed
to lose. The first import gets the same property for free. Repositories join the
open transaction instead of opening their own — see
``DatabaseService.transaction(join_existing=True)``, which participates without
committing, so the outer block still decides the outcome. Every track write is
an upsert, so re-running either converges rather than duplicating.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, Optional, Tuple

from cuepoint.data.rekordbox import (
    collection_entry_count,
    iter_collection_entries,
    iter_playlist_nodes,
)
from cuepoint.exceptions.cuepoint_exceptions import ValidationError
from cuepoint.models.library_source import LibrarySource, source_for_import
from cuepoint.models.library_track import plan_identities, utc_now_iso
from cuepoint.models.refresh_diff import (
    DEFAULT_DETAIL_LIMIT,
    PlaylistChange,
    PlaylistSummary,
    RefreshDiff,
    TrackChange,
    changed_fields,
    summarize,
)
from cuepoint.models.references import NO_REFERENCES, ReferenceSummary
from cuepoint.models.track_marks import EMPTY_FINGERPRINT, ReadMarks, marks_fingerprint
from cuepoint.models.rekordbox_playlist import PlaylistTreeWriteResult
from cuepoint.persistence.track_repository import (
    BulkUpsertResult,
    RelinkedTrack,
)
from cuepoint.services.interfaces import (
    IActivityService,
    IDatabaseService,
    ILibraryImportService,
    ILibraryService,
    ILibrarySourceRepository,
    IPlaylistRepository,
    IPlayHistoryRepository,
    ITrackMarksRepository,
    ITrackRepository,
)
from cuepoint.services.marks_spill import MarksSpill
from cuepoint.utils.quoting import quoted

_logger = logging.getLogger(__name__)

#: Tracks whose marks are written per step. Each step looks up the rows its
#: tracks were given and replaces their marks, so memory is a step, not the file.
MARKS_CHUNK_SIZE = 1000

#: Activity event recorded when an import finishes (DEC-029's pattern).
EVENT_LIBRARY_IMPORTED = "library.imported"

#: Recorded when a refresh finishes. Distinct from an import because a
#: refresh can delete, and DEC-029's feed is the only durable record a user
#: has that it did.
EVENT_LIBRARY_REFRESHED = "library.refreshed"

#: Phase names reported through ``on_progress``, for a status message.
PHASE_TRACKS = "tracks"
PHASE_PLAYLISTS = "playlists"


class ImportCancelled(Exception):
    """Raised inside an import when the caller asked it to stop.

    Raised from the track iterator on purpose: that runs inside the upsert's
    transaction, so the exception rolls it back and the library is left exactly
    as it was. Cancelling is therefore all-or-nothing for the part of the import
    that takes the time.
    """


#: Called with ``(completed, total, phase)`` as an import proceeds. ``total`` is
#: Rekordbox's declared entry count, which is a claim rather than a fact, so it
#: is clamped upward if more tracks turn up than were declared.
ProgressCallback = Callable[[int, int, str], None]

#: Called between tracks; returning True stops the import.
CancelCheck = Callable[[], bool]


@dataclass(frozen=True)
class MarksWritten:
    """What one import or refresh wrote of the tracks' marks (WAVE-04).

    Attributes:
        cues: ``track_cues`` rows written.
        markers: ``track_beat_grid`` rows written.
        skipped: Marks the reader refused as unknown or malformed, counted and
            never stored (DEC-118).
    """

    cues: int = 0
    markers: int = 0
    skipped: int = 0

    def to_dict(self) -> Dict[str, int]:
        """Serialize for the API and the activity feed."""
        return {"cues": self.cues, "markers": self.markers, "skipped": self.skipped}


#: Nothing written, for a summary built without marks.
NO_MARKS_WRITTEN = MarksWritten()


def _skipped_phrase(count: int) -> str:
    """``1 unreadable mark skipped``, ``3 unreadable marks skipped``."""
    return f"{_counted(count, 'unreadable mark')} skipped"


@dataclass(frozen=True)
class ImportSummary:
    """What one import did.

    Attributes:
        source: The DEC-035 record written at the end of the import.
        tracks_inserted: Tracks the library had not seen before.
        tracks_updated: Tracks matched to an existing row and refreshed.
        relinked: Tracks matched by path because Rekordbox renumbered them.
            Listed, not counted, because DEC-002 requires re-links to be
            reported rather than applied silently.
        playlists: What the mirrored playlist tree write produced.
        duration_seconds: Wall-clock time for the whole import.
        marks: The cue points and beat grid markers written (WAVE-04), and
            the marks skipped as unknown or malformed.
    """

    source: LibrarySource
    tracks_inserted: int
    tracks_updated: int
    relinked: Tuple[RelinkedTrack, ...]
    playlists: PlaylistTreeWriteResult
    duration_seconds: float
    marks: MarksWritten = NO_MARKS_WRITTEN

    @property
    def track_count(self) -> int:
        """Tracks written, inserted and updated together."""
        return self.tracks_inserted + self.tracks_updated

    @property
    def relinked_count(self) -> int:
        """How many tracks kept their CuePoint data through a renumbering."""
        return len(self.relinked)

    def summary_line(self) -> str:
        """One line a user can read, for the activity feed."""
        parts = [f"{self.track_count} tracks"]
        if self.tracks_inserted:
            parts.append(f"{self.tracks_inserted} new")
        if self.tracks_updated:
            parts.append(f"{self.tracks_updated} updated")
        if self.relinked_count:
            parts.append(f"{self.relinked_count} re-linked")
        if self.playlists.playlists:
            parts.append(f"{self.playlists.playlists} playlists")
        if self.marks.skipped:
            parts.append(_skipped_phrase(self.marks.skipped))
        return "Library imported: " + ", ".join(parts)


@dataclass(frozen=True)
class ExportWriteResult:
    """What one pass over an export wrote.

    Internal to this service: an import and a refresh each produce one, and each
    turns it into the summary its own callers know.
    """

    tracks: BulkUpsertResult
    playlists: PlaylistTreeWriteResult
    source: LibrarySource
    deleted: int = 0
    references: ReferenceSummary = NO_REFERENCES
    marks: MarksWritten = NO_MARKS_WRITTEN


@dataclass(frozen=True)
class RefreshSummary:
    """What one refresh did.

    :class:`ImportSummary` plus the one thing an import never has: a count of
    what was deleted. Reported on its own rather than folded into a total,
    because DEC-003 makes that the irreversible part.

    Attributes:
        source: The DEC-035 record written by the refresh.
        tracks_inserted: Tracks the export added.
        tracks_updated: Tracks matched to an existing row and refreshed.
        tracks_deleted: Tracks the export no longer contains, now gone along
            with their tags, ratings, history and playlist membership.
        relinked: Tracks matched by path because Rekordbox renumbered them.
            Listed rather than counted, as DEC-002 requires.
        playlists: What the mirrored playlist tree write produced.
        references: What DEC-011's seam said about the deleted tracks, asked at
            the moment they were deleted rather than when the diff was computed.
        duration_seconds: Wall-clock time for the whole refresh.
        marks: The cue points and beat grid markers written (WAVE-04), and
            the marks skipped as unknown or malformed.
        new_track_ids: The library ids of the tracks the export added, sorted
            (M517), so "Match the 12 new tracks" can name them.
    """

    source: LibrarySource
    tracks_inserted: int
    tracks_updated: int
    tracks_deleted: int
    relinked: Tuple[RelinkedTrack, ...]
    playlists: PlaylistTreeWriteResult
    references: ReferenceSummary
    duration_seconds: float
    marks: MarksWritten = NO_MARKS_WRITTEN
    new_track_ids: Tuple[int, ...] = ()

    @property
    def track_count(self) -> int:
        """Tracks the library holds after the refresh."""
        return self.tracks_inserted + self.tracks_updated

    @property
    def relinked_count(self) -> int:
        """How many tracks kept their CuePoint data through a renumbering."""
        return len(self.relinked)

    def summary_line(self) -> str:
        """One line a user can read, for the activity feed."""
        parts = []
        if self.tracks_inserted:
            parts.append(f"{self.tracks_inserted} added")
        if self.tracks_updated:
            parts.append(f"{self.tracks_updated} updated")
        if self.tracks_deleted:
            parts.append(f"{self.tracks_deleted} removed")
        if self.relinked_count:
            parts.append(f"{self.relinked_count} re-linked")
        parts.append(f"{self.track_count} tracks now")
        if self.marks.skipped:
            parts.append(_skipped_phrase(self.marks.skipped))
        return "Library refreshed: " + ", ".join(parts)


def _kinds_of_work(references: ReferenceSummary) -> str:
    """Each non-zero kind of work a refresh would delete, as one phrase.

    The engine's form of the renderer's ``referenceWarning``, for a caller that
    reaches the refusal without a preview.
    """
    parts = []
    if references.collection_count:
        parts.append(
            f"{references.collection_track_count} in "
            f"{_counted(references.collection_count, 'Collection')}"
        )
    if references.set_count:
        parts.append(
            f"{references.set_track_count} in {_counted(references.set_count, 'Set')}"
        )
    for count, words in (
        (references.rated_track_count, "rated or noted"),
        (references.tagged_track_count, "tagged"),
        (references.reviewed_track_count, "reviewed"),
        (references.edited_track_count, "edited"),
    ):
        if count:
            parts.append(f"{count} {words}")
    return ", ".join(parts)


def _counted(count: int, noun: str) -> str:
    """``1 Collection``, ``2 Collections``: a count with its noun agreeing."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


class LibraryImportService(ILibraryImportService):
    """Imports and refreshes a Rekordbox export into the persistent library."""

    def __init__(
        self,
        track_repository: ITrackRepository,
        playlist_repository: IPlaylistRepository,
        source_repository: ILibrarySourceRepository,
        database_service: IDatabaseService,
        activity_service: Optional[IActivityService] = None,
        library_service: Optional[ILibraryService] = None,
        marks_repository: Optional[ITrackMarksRepository] = None,
        play_history_repository: Optional[IPlayHistoryRepository] = None,
    ) -> None:
        """Initialize the service.

        Args:
            track_repository: Owns the ``tracks`` table.
            playlist_repository: Owns the mirrored playlist tree.
            source_repository: Owns the DEC-035 source record.
            database_service: Opens the one transaction a write runs inside.
                Required rather than optional: a service built without it would
                delete tracks in a transaction of their own and could then fail
                with them already gone, which is the exact outcome this step
                exists to make impossible. Nothing here runs SQL — the
                repositories do — but this is the only place that knows those
                writes belong together.
            activity_service: Records the completion event. Optional because the
                feed is a record of what happened, not a dependency of it — the
                same contract the engine's launch producers keep.
            library_service: Answers DEC-011's reference check. Optional only so
                a caller that never computes a diff need not build one; when a
                diff *is* computed without it, the summary is the same
                ``NO_REFERENCES`` the real seam returns today, so the shape a
                caller sees never changes.
            marks_repository: Owns each track's cue points and beat grid
                (WAVE-04). Defaults to one over ``database_service``: the marks
                live in the same database and are written in the same
                transaction, so there is no import that may leave them out.
            play_history_repository: Owns the ``library_reads`` row each read
                leaves (STATS-01, DEC-137). Defaults to one over
                ``database_service`` for the same reason as the marks: no import
                or refresh may be built that forgets to keep the history.
        """
        self._tracks = track_repository
        self._playlists = playlist_repository
        self._source = source_repository
        self._db = database_service
        self._activity = activity_service
        self._library = library_service
        if marks_repository is None:
            from cuepoint.persistence.track_marks_repository import (
                TrackMarksRepository,
            )

            marks_repository = TrackMarksRepository(database_service)
        self._marks = marks_repository
        if play_history_repository is None:
            from cuepoint.persistence.play_history_repository import (
                PlayHistoryRepository,
            )

            play_history_repository = PlayHistoryRepository(database_service)
        self._history = play_history_repository

    # ----------------------------------------------------------------- import

    def import_rekordbox_xml(
        self,
        xml_path: str,
        on_progress: Optional[ProgressCallback] = None,
        should_cancel: Optional[CancelCheck] = None,
    ) -> ImportSummary:
        """Import a Rekordbox export, and return what it did.

        Idempotent: importing the same file twice reports zero inserted and
        every track updated, and leaves exactly the same number of rows. That is
        the property most likely to break subtly, and the one a user notices
        last, so it is what the tests lean on hardest.

        **Cancellation is all-or-nothing.** The check runs before anything is
        written and then between tracks, inside the single transaction the whole
        import runs in — so a cancel at any point rolls everything back and
        leaves the library exactly as it was, source record included. That
        record therefore only ever describes an import that finished.

        Args:
            xml_path: Path to the Rekordbox XML export.
            on_progress: Called with ``(completed, total, phase)`` as the import
                proceeds. Called on the calling thread; a slow callback slows
                the import, so a caller that persists should sample.
            should_cancel: Called between tracks; returning True stops the
                import with :class:`ImportCancelled` and writes nothing.

        Returns:
            An :class:`ImportSummary`.

        Raises:
            FileNotFoundError: If the file does not exist.
            ValidationError: If the file has no ``COLLECTION`` element.
            ImportCancelled: If ``should_cancel`` asked it to stop.
            ValueError: If the file exceeds the parser's size limit.
            xml.etree.ElementTree.ParseError: If the XML is malformed.
        """
        started = time.perf_counter()
        declared = self._require_collection(xml_path)

        if should_cancel is not None and should_cancel():
            raise ImportCancelled("Cancelled before the import began")

        written = self._write_export(
            xml_path, declared, on_progress, should_cancel, delete_unclaimed=False
        )

        summary = ImportSummary(
            source=written.source,
            tracks_inserted=written.tracks.inserted,
            tracks_updated=written.tracks.updated,
            relinked=written.tracks.relinked,
            playlists=written.playlists,
            duration_seconds=time.perf_counter() - started,
            marks=written.marks,
        )
        self._record_activity(summary)
        _logger.info(
            "[library] Imported %s: %s inserted, %s updated, %s re-linked, "
            "%s playlist nodes, %s entries in %.2fs",
            xml_path,
            summary.tracks_inserted,
            summary.tracks_updated,
            summary.relinked_count,
            summary.playlists.nodes,
            summary.playlists.entries,
            summary.duration_seconds,
        )
        return summary

    # ------------------------------------------------------------------ reads

    def current_source(self) -> Optional[LibrarySource]:
        """Return the file the library was imported from, or None."""
        return self._source.get()

    # --------------------------------------------------------------- internal

    @staticmethod
    def _observed_tracks(
        xml_path: str,
        observed: dict,
        spill: MarksSpill,
        on_progress: Optional[ProgressCallback],
        should_cancel: Optional[CancelCheck],
    ) -> Iterator:
        """Yield parsed tracks, reporting progress and honouring cancellation.

        A generator wrapped around the parser rather than a loop inside the
        repository, so that both concerns stay out of the SQL and — the part
        that matters — so a cancel raises *inside* the upsert's transaction and
        rolls it back.

        ``observed["total"]`` is clamped upward when more tracks arrive than the
        file declared: ``Entries`` is Rekordbox's claim, and a progress bar that
        reads 104% is a worse bug than one that finishes early. It is written
        back so the caller's phase-transition tick reports the same total.

        Each track's cue points and grid are read in the same pass and written to
        ``spill`` by Rekordbox TrackID, every track's, so a track whose marks
        Rekordbox removed has them removed here too. They are written after the
        tracks (:meth:`_write_marks`); holding them until then made the import's
        memory grow with the file.
        """
        total = observed["total"]
        entries = iter_collection_entries(xml_path)
        seen: set = set()
        repeated = 0
        for completed, (track, track_marks) in enumerate(entries, start=1):
            if should_cancel is not None and should_cancel():
                raise ImportCancelled(f"Cancelled after reading {completed - 1} tracks")
            # Only the first track of a repeated TrackID goes on, with its own
            # marks: dropping the later ones further down would leave their cue
            # points and grid in the spill to land on the first one's file.
            if track.rekordbox_track_id in seen:
                repeated += 1
            else:
                seen.add(track.rekordbox_track_id)
                spill.add(track.rekordbox_track_id, track_marks)
                yield track
            if completed > total:
                total = completed
                observed["total"] = total
            if on_progress is not None:
                on_progress(completed, total, PHASE_TRACKS)
        if repeated:
            _logger.warning(
                "[library] Skipped %s track(s) that repeat an earlier TrackID; "
                "the first one of each ID was kept",
                repeated,
            )

    @staticmethod
    def _require_collection(xml_path: str) -> int:
        """Fail clearly on a file that is not a Rekordbox collection export.

        Checked before anything is written. The alternative — importing and
        finding nothing — leaves a user with an empty library and a success
        message, which reads as CuePoint losing their collection.

        Returns:
            The number of tracks the file declares, for progress reporting.
        """
        declared: Optional[int] = collection_entry_count(xml_path)
        if declared is not None:
            return declared
        raise ValidationError(
            message=(
                f"{quoted(xml_path)} has no COLLECTION section, so it is not a Rekordbox "
                "collection export. In Rekordbox, use File > Export Collection in "
                "xml format."
            ),
            error_code="LIBRARY_XML_NO_COLLECTION",
            context={"xml_path": str(xml_path)},
        )

    # ------------------------------------------------------------------ apply

    def apply_refresh(
        self,
        diff: RefreshDiff,
        confirm_references: bool = False,
        on_progress: Optional[ProgressCallback] = None,
        should_cancel: Optional[CancelCheck] = None,
    ) -> RefreshSummary:
        """Make the library match the export the diff was computed against.

        The only irreversible operation in this phase. DEC-003 deletes tracks
        that have left Rekordbox, and their tags, ratings, history and playlist
        membership go with them.

        **One transaction, and that is the whole safety story.** Deleting,
        upserting, rewriting the playlist mirror and recording the source all
        happen inside a single block, so a failure at any point leaves the
        library exactly as it was. A half-applied refresh would be a library
        missing tracks nobody agreed to lose.

        **The removals are recomputed, not replayed.** ``diff`` names the file
        and carries the numbers a user was shown, but *which rows to delete*
        comes from the pass this method runs — the same identity resolution,
        against a snapshot taken now. Replaying the diff's list would act on what
        was true when the preview was computed, and the file or the library may
        have moved since. Where neither has, the counts match what the preview
        promised, which is what the tests assert.

        Args:
            diff: The preview a user confirmed. Its ``xml_path`` is re-read.
            confirm_references: Required when Collections or Sets hold tracks
                that would be deleted (DEC-011). Always unnecessary today
                because nothing in this build can reference a track; the gate
                exists so Phase 6 fills in one method rather than reshaping
                this flow.
            on_progress: Called with ``(completed, total, phase)``.
            should_cancel: Checked between tracks. Cancelling rolls the whole
                transaction back, so nothing is applied.

        Returns:
            A :class:`RefreshSummary`.

        Raises:
            ValidationError: If the file has no ``COLLECTION`` element, or
                references exist and were not confirmed.
            FileNotFoundError: If the file is gone.
            ImportCancelled: If ``should_cancel`` asked it to stop.
        """
        started = time.perf_counter()
        xml_path = diff.xml_path
        declared = self._require_collection(xml_path)

        if should_cancel is not None and should_cancel():
            raise ImportCancelled("Cancelled before the refresh began")

        written = self._write_export(
            xml_path,
            declared,
            on_progress,
            should_cancel,
            delete_unclaimed=True,
            confirm_references=confirm_references,
        )

        summary = RefreshSummary(
            source=written.source,
            tracks_inserted=written.tracks.inserted,
            tracks_updated=written.tracks.updated,
            tracks_deleted=written.deleted,
            relinked=written.tracks.relinked,
            playlists=written.playlists,
            references=written.references,
            duration_seconds=time.perf_counter() - started,
            marks=written.marks,
            new_track_ids=written.tracks.inserted_track_ids,
        )
        self._record_refresh_activity(summary)
        _logger.info(
            "[library] Refreshed %s: %s inserted, %s updated, %s deleted, "
            "%s re-linked, %s playlist nodes in %.2fs",
            xml_path,
            summary.tracks_inserted,
            summary.tracks_updated,
            summary.tracks_deleted,
            summary.relinked_count,
            summary.playlists.nodes,
            summary.duration_seconds,
        )
        return summary

    # --------------------------------------------------------- shared writing

    def _write_export(
        self,
        xml_path: str,
        declared: int,
        on_progress: Optional[ProgressCallback],
        should_cancel: Optional[CancelCheck],
        *,
        delete_unclaimed: bool,
        confirm_references: bool = False,
    ) -> ExportWriteResult:
        """Write an export into the library — all of it, or none of it.

        The one place an import and a refresh both go through, so the two cannot
        drift on what a write means. They differ in exactly one thing, and it is
        the argument: an import never deletes, a refresh does.

        Which rows a refresh deletes is not decided here and not passed in. It
        is whatever ``upsert_many_from_rekordbox`` reports as *unclaimed* —
        the library rows this very pass failed to match to anything in the file.
        Taking it from the pass that did the matching is what stops the deleting
        and the matching from ever disagreeing.

        Everything runs inside a single transaction. That is what makes a failed
        refresh a no-op rather than a partly destroyed library, and it gives the
        first import the same property for free: before this, an import that
        failed after its tracks were committed left them behind.
        """
        # Shared with the generator so the phase-transition tick below reports
        # the total the track pass actually reached. Reporting `declared` here
        # made a file that under-declares its Entries count jump backwards —
        # 5/5 tracks, then 2/2 playlists.
        observed: Dict[str, Any] = {"total": declared}

        # Made in the library's own folder, so a full disk is the library's disk,
        # and closed whichever way this ends, which deletes the file: a cancel
        # and a failure leave nothing behind but the rolled-back transaction.
        # An unwritable folder fails here as any other write does.
        with MarksSpill(self._db.db_path.parent) as spill, self._db.transaction():
            # The read is recorded first so the counts it stores have a row to
            # point at, and in this transaction so a failure removes it (STATS-01).
            # A library with no read yet is on its baseline (DEC-168): the one
            # read that stores counts that did not change.
            baseline = not self._history.has_reads()
            read_id = self._history.start_read(
                "refresh" if delete_unclaimed else "import", utc_now_iso()
            )
            tracks = self._tracks.upsert_many_from_rekordbox(
                self._observed_tracks(
                    xml_path, observed, spill, on_progress, should_cancel
                ),
                read_id=read_id,
                baseline=baseline,
            )

            deleted = 0
            references = NO_REFERENCES
            if delete_unclaimed and tracks.unclaimed_track_ids:
                references = self._check_references(
                    tracks.unclaimed_track_ids, confirm_references
                )
                deleted = self._tracks.delete_many(tracks.unclaimed_track_ids)

            # After the deletes, so `tracks` is the library the read left.
            self._history.finish_read(
                read_id,
                tracks=self._tracks.count(),
                changed=tracks.play_counts_stored,
            )

            marks = self._write_marks(spill)

            if on_progress is not None:
                on_progress(observed["total"], observed["total"], PHASE_PLAYLISTS)
            playlists = self._playlists.replace_tree(iter_playlist_nodes(xml_path))

            source = self._source.replace(
                source_for_import(
                    xml_path=xml_path,
                    imported_at=utc_now_iso(),
                    track_count=self._tracks.count(),
                    playlist_count=self._playlists.count(),
                )
            )

        return ExportWriteResult(
            tracks=tracks,
            playlists=playlists,
            source=source,
            deleted=deleted,
            references=references,
            marks=marks,
        )

    def _write_marks(self, spill: MarksSpill) -> MarksWritten:
        """Replace every imported track's marks, and record them read.

        Inside the export's transaction, after the tracks: every track the
        file holds now has the row the file's TrackID names, re-linked ones
        included, because the upsert wrote that id. A track the file does not
        hold keeps its marks on an import and has lost them by cascade on a
        refresh, which deleted it.

        Read back from the spill file :data:`MARKS_CHUNK_SIZE` tracks at a time,
        each step finding its tracks' rows and replacing their marks, the way
        :class:`~cuepoint.services.marks_backfill_service.MarksBackfillService`
        writes a chunk. A TrackID the file repeats is here once, with the marks
        of the first track that has it, which is the track the library keeps:
        :meth:`_observed_tracks` leaves the later ones out of the spill. So
        every record is a different track and the skipped counts can simply be
        added.
        """
        cues = markers = 0
        skipped = 0
        for chunk in spill.chunks(MARKS_CHUNK_SIZE):
            latest: Dict[str, ReadMarks] = {}
            for rekordbox_id, read in chunk:
                latest[rekordbox_id] = read
                skipped += read.skipped
            ids = self._tracks.ids_by_rekordbox_id(latest)
            written = self._marks.replace_many(
                (ids[rekordbox_id], read.cues, read.grid)
                for rekordbox_id, read in latest.items()
                if rekordbox_id in ids
            )
            cues += written[0]
            markers += written[1]
        self._marks.mark_read(utc_now_iso())
        if skipped:
            _logger.info(
                "[library] Skipped %s cue points or grid markers CuePoint cannot read",
                skipped,
            )
        return MarksWritten(cues=cues, markers=markers, skipped=skipped)

    def _check_references(
        self, track_ids: Iterable[int], confirmed: bool
    ) -> ReferenceSummary:
        """Consult DEC-011's seam before deleting, and refuse if it says wait.

        Asked here rather than trusted from the diff: the preview may have been
        computed some time ago, and this is the moment the tracks actually go.

        The refusal is unreachable today — nothing in this build can reference a
        track — which is exactly why the gate is written now. Phase 6 makes the
        seam answer, and finds this flow, its error code and the confirmation
        that clears it already in place.
        """
        if self._library is None:
            return NO_REFERENCES

        references = self._library.references_for(track_ids)
        if references.has_references and not confirmed:
            raise ValidationError(
                message=(
                    f"{_counted(references.referenced_track_count, 'track')} removed "
                    "from Rekordbox "
                    f"{'carries' if references.referenced_track_count == 1 else 'carry'}"
                    " your own work: "
                    f"{_kinds_of_work(references)}. Confirm to remove "
                    f"{'it' if references.referenced_track_count == 1 else 'them'}"
                    " and everything attached."
                ),
                error_code="LIBRARY_REFRESH_NEEDS_CONFIRMATION",
                context={
                    "collection_count": references.collection_count,
                    "set_count": references.set_count,
                    "referenced_track_count": references.referenced_track_count,
                    "collection_track_count": references.collection_track_count,
                    "set_track_count": references.set_track_count,
                    "rated_track_count": references.rated_track_count,
                    "tagged_track_count": references.tagged_track_count,
                    "reviewed_track_count": references.reviewed_track_count,
                    "edited_track_count": references.edited_track_count,
                },
            )
        return references

    # ---------------------------------------------------------------- refresh

    def compute_refresh_diff(
        self,
        xml_path: Optional[str] = None,
        detail_limit: int = DEFAULT_DETAIL_LIMIT,
        should_cancel: Optional[CancelCheck] = None,
        force: bool = False,
    ) -> RefreshDiff:
        """Work out what a refresh would change, and change nothing (DEC-032).

        Every write is deliberately absent. DEC-003 deletes tracks that have
        left Rekordbox along with the tags and ratings attached to them, and
        that cannot be undone — the preview is what makes it a decision instead
        of a surprise.

        **The classification has to match what an import would actually do.**
        Identity is resolved with the same
        :func:`~cuepoint.models.library_track.plan_identities`, against the same
        kind of snapshot, with the same rule that a library row is claimed at
        most once. A preview computed a different way would eventually promise
        one thing while the apply did another, which is worse than no preview.

        Args:
            xml_path: The export to compare against. Defaults to the file the
                library was imported from (DEC-035) — a refresh re-reads that
                without asking, which is why it is recorded.
            detail_limit: How many examples each category keeps. Counts stay
                exact regardless.
            should_cancel: Checked between tracks; returning True aborts with
                :class:`ImportCancelled`. Nothing was written, so there is
                nothing to undo.
            force: Read the export even when its recorded state says it cannot
                have changed. The way out for a file that was edited in place
                without its modified time or size moving — rare, and impossible
                to detect by definition, which is why there is a switch for it.

        Returns:
            A :class:`RefreshDiff`.

        Raises:
            ValidationError: If no path was given and nothing has been imported,
                or the file has no ``COLLECTION`` element.
            FileNotFoundError: If the file does not exist.
            ImportCancelled: If ``should_cancel`` asked it to stop.
        """
        started = time.perf_counter()
        path = self._resolve_refresh_path(xml_path)

        if not force and self._file_is_provably_unchanged(path):
            # Measured at 50,000 tracks: reading the collection to conclude
            # nothing changed costs as much as importing it (11.0s against
            # 10.7s), and re-checking an untouched export is the common case —
            # it is what the Library page does every time it is opened on.
            # DEC-035 recorded the modified time and size for exactly this.
            #
            # Safe in the one direction that matters: the shortcut can only ever
            # produce an *empty* diff, so it cannot cause a deletion. The worst
            # it can do is fail to notice a change, which ``force`` undoes and
            # which a re-export from Rekordbox fixes by itself. The apply never
            # takes it — LIBRARY-09 re-reads the file every time.
            diff = RefreshDiff(xml_path=path, contents_compared=False)
            diff.references = NO_REFERENCES
            diff.duration_seconds = time.perf_counter() - started
            _logger.info(
                "[library] %s is unchanged since the import; nothing to refresh",
                path,
            )
            return diff

        self._require_collection(path)

        diff = RefreshDiff(xml_path=path)
        for category in (
            diff.added,
            diff.changed,
            diff.removed,
            diff.relinked,
            diff.playlists_added,
            diff.playlists_changed,
            diff.playlists_removed,
        ):
            category.limit = detail_limit

        snapshot = self._tracks.identity_snapshot()
        rows_for_refs = self._diff_tracks(
            path, diff, snapshot, self._marks.fingerprints(), should_cancel
        )
        self._diff_playlists(path, diff, rows_for_refs)
        diff.references = self._references_for_removed(diff)
        diff.duration_seconds = time.perf_counter() - started

        _logger.info(
            "[library] Refresh diff for %s: +%s ~%s -%s relinked=%s "
            "playlists +%s ~%s -%s in %.2fs",
            path,
            diff.added.count,
            diff.changed.count,
            diff.removed.count,
            diff.relinked.count,
            diff.playlists_added.count,
            diff.playlists_changed.count,
            diff.playlists_removed.count,
            diff.duration_seconds,
        )
        return diff

    def _file_is_provably_unchanged(self, path: str) -> bool:
        """True when this is the imported file and it demonstrably has not moved.

        Deliberately narrow. Every one of these has to hold:

        * something has been imported, so there is a state to compare against;
        * the path is the one that was imported, not a different export a user
          is considering;
        * the file is there now and its modified time and size are exactly what
          they were.

        ``matches_file_on_disk`` is already conservative — a missing file, an
        unreadable one, or an import that never recorded the state all answer
        False — so "I cannot tell" reads the file rather than skipping it.

        The invariant this rests on is that the library matches the source
        record's file whenever both exist: an import writes both in one
        transaction (LIBRARY-09), and a refresh rewrites the source record with
        the file it just applied. There is no half-written state in between.
        """
        source = self._source.get()
        if source is None:
            return False
        if str(Path(source.xml_path)) != str(Path(path)):
            return False
        # `bool(...)` so the annotation is carried rather than inferred: the
        # method already returns one, and mypy cannot see that from here.
        return bool(source.matches_file_on_disk())

    def _references_for_removed(self, diff: RefreshDiff) -> ReferenceSummary:
        """Ask DEC-011's question about the tracks this refresh would delete.

        Only removals: a track that is changing or being re-linked keeps its row
        and everything attached to it, so nothing is at risk. Asked even when
        nothing would be removed, because a caller reading ``diff.references``
        should never have to handle it being absent.

        The ids are every removed track's, not just the capped sample: the
        apply checks them all, so the preview must warn about the same set.
        """
        if self._library is None:
            return NO_REFERENCES
        return self._library.references_for(diff.removed_track_ids)

    def _resolve_refresh_path(self, xml_path: Optional[str]) -> str:
        """Return the export to diff against, defaulting to the source record."""
        if xml_path is not None and str(xml_path).strip():
            return str(xml_path).strip()

        source = self._source.get()
        if source is None:
            raise ValidationError(
                message=(
                    "No library has been imported yet, so there is nothing to "
                    "refresh. Import a Rekordbox file first."
                ),
                error_code="LIBRARY_NOT_IMPORTED",
                context={},
            )
        path: str = source.xml_path
        return path

    @staticmethod
    def _diff_tracks(
        xml_path: str,
        diff: RefreshDiff,
        snapshot: Tuple[dict, dict],
        fingerprints: Dict[int, bytes],
        should_cancel: Optional[CancelCheck],
    ) -> dict:
        """Classify every track, and return where each of its ids will land.

        The mapping comes back because the playlist comparison needs it: after a
        Rekordbox renumbering the same tracks are still in the same playlists,
        and comparing membership by TrackID would report every playlist as
        edited. Comparing by the *library row* each reference resolves to says
        what actually changed. Streaming the collection a second time to work
        this out would double the cost of the expensive half.

        A reference that resolves to nothing maps to ``None``: it is a track the
        refresh would add, so a playlist holding it has genuinely changed.

        Whatever the export never claimed is what a refresh would delete.

        A kept track whose cue points or grid differ from the stored ones is
        counted in ``diff.marks_changed`` (WAVE-04), by comparing the digest of
        each list of values. It is one count, not a per-field change: marks are
        copies of Rekordbox's, not something a user would refuse (DEC-118).
        """
        by_rekordbox_id, by_path = snapshot
        unclaimed = {track.id: track for track in by_rekordbox_id.values()}
        claimed: set = set()
        rows_for_refs: dict = {}

        # Identity is planned over the whole export at once, so the order of
        # tracks in the file cannot decide who keeps a row.
        entries: list = []
        seen: set = set()
        for incoming, incoming_marks in iter_collection_entries(xml_path):
            if should_cancel is not None and should_cancel():
                raise ImportCancelled("Cancelled while computing the diff")
            # A repeated TrackID: the apply keeps the first track only.
            if incoming.rekordbox_track_id in seen:
                continue
            seen.add(incoming.rekordbox_track_id)
            entries.append(
                (incoming, marks_fingerprint(incoming_marks.cues, incoming_marks.grid))
            )
        matches = plan_identities(
            [incoming for incoming, _ in entries], by_rekordbox_id, by_path
        )

        for (incoming, incoming_fingerprint), match in zip(entries, matches):
            if should_cancel is not None and should_cancel():
                raise ImportCancelled("Cancelled while computing the diff")

            stored = match.track if match is not None else None
            if stored is None or stored.id in claimed:
                rows_for_refs[incoming.rekordbox_track_id] = None
                diff.added.add(summarize(incoming))
                continue

            rows_for_refs[incoming.rekordbox_track_id] = stored.id
            claimed.add(stored.id)
            unclaimed.pop(stored.id, None)

            stored_marks = (
                EMPTY_FINGERPRINT
                if stored.id is None
                else fingerprints.get(stored.id, EMPTY_FINGERPRINT)
            )
            if stored_marks != incoming_fingerprint:
                diff.marks_changed += 1

            if match.relinked:
                diff.relinked.add(
                    RelinkedTrack(
                        rekordbox_track_id=incoming.rekordbox_track_id,
                        previous_rekordbox_track_id=stored.rekordbox_track_id,
                        file_path=incoming.file_path,
                    )
                )

            fields = changed_fields(stored, incoming)
            if fields:
                diff.changed.add(
                    TrackChange(
                        rekordbox_track_id=incoming.rekordbox_track_id,
                        title=incoming.title,
                        artist=incoming.artist,
                        fields=fields,
                    )
                )

        for stored in unclaimed.values():
            diff.removed.add(summarize(stored))
            if stored.id is not None:
                diff.removed_track_ids.append(stored.id)
        return rows_for_refs

    def _diff_playlists(
        self,
        xml_path: str,
        diff: RefreshDiff,
        rows_for_refs: dict,
    ) -> None:
        """Compare the mirrored tree with the export's.

        Keyed on the full path, because that is what a user recognizes in a
        preview and what ``--playlist`` already speaks. A path is not guaranteed
        unique — a real export has a playlist named ``COZMO_11/02`` — so two
        nodes rendering the same path are compared as one. That is a cosmetic
        limit on the preview, not a correctness one: applying a refresh replaces
        the mirror wholesale (LIBRARY-03), so nothing downstream depends on this
        pairing being exact.

        Membership is compared **by library row**, not by Rekordbox TrackID. A
        renumbering changes every id in the file while leaving the tracks exactly
        where they are: comparing ids reported 185 of one real export's 206
        playlists as edited when not one of them had been touched. A reference
        resolving to no existing row compares as ``None`` — a track the refresh
        would add, which is a real change to any playlist holding it.
        """
        stored_nodes = {
            node.rekordbox_path: node for node in self._playlists.list_all()
        }
        stored_members = {
            path: self._playlists.track_ids_for(node.id)
            for path, node in stored_nodes.items()
            if not node.is_folder
        }

        seen: set = set()
        for node in iter_playlist_nodes(xml_path):
            seen.add(node.rekordbox_path)
            stored = stored_nodes.get(node.rekordbox_path)
            if stored is None:
                diff.playlists_added.add(
                    PlaylistSummary(
                        rekordbox_path=node.rekordbox_path,
                        kind=node.kind,
                        track_count=node.track_count,
                    )
                )
                continue

            if stored.kind != node.kind:
                diff.playlists_changed.add(
                    PlaylistChange(
                        rekordbox_path=node.rekordbox_path,
                        kind=node.kind,
                        change="kind",
                        track_count=node.track_count,
                        previous_track_count=stored.track_count,
                    )
                )
                continue

            if node.is_folder:
                continue

            # A reference the export itself does not contain names nothing and
            # would not be stored, so it is dropped rather than counted as a
            # change the refresh would never make.
            incoming_rows = [
                rows_for_refs[ref] for ref in node.track_refs if ref in rows_for_refs
            ]
            previous = stored_members.get(node.rekordbox_path, [])
            if previous != incoming_rows:
                diff.playlists_changed.add(
                    PlaylistChange(
                        rekordbox_path=node.rekordbox_path,
                        kind=node.kind,
                        change="membership",
                        track_count=len(incoming_rows),
                        previous_track_count=len(previous),
                    )
                )

        for path, node in stored_nodes.items():
            if path not in seen:
                diff.playlists_removed.add(
                    PlaylistSummary(
                        rekordbox_path=path,
                        kind=node.kind,
                        track_count=node.track_count,
                    )
                )

    def _record_refresh_activity(self, summary: RefreshSummary) -> None:
        """Record what a refresh did, or quietly do nothing.

        DEC-029's feed is the only durable record a user has of a destructive
        refresh, so it matters most here — but it still must not be able to fail
        one that has already succeeded and committed.
        """
        if self._activity is None:
            return
        try:
            self._activity.record_event(
                EVENT_LIBRARY_REFRESHED,
                summary.summary_line(),
                {
                    "xml_path": summary.source.xml_path,
                    "inserted": summary.tracks_inserted,
                    "updated": summary.tracks_updated,
                    "deleted": summary.tracks_deleted,
                    "relinked": summary.relinked_count,
                    "playlists": summary.playlists.playlists,
                    "folders": summary.playlists.folders,
                    "entries": summary.playlists.entries,
                    "marks": summary.marks.to_dict(),
                    "duration_seconds": round(summary.duration_seconds, 3),
                },
            )
        except Exception as exc:  # noqa: BLE001 — the feed is best-effort
            _logger.debug("[activity] could not record the refresh: %s", exc)

    def _record_activity(self, summary: ImportSummary) -> None:
        """Record the completion event, or quietly do nothing.

        Never raises: an import that succeeded must not be reported as failed
        because the feed could not be written.
        """
        if self._activity is None:
            return
        try:
            self._activity.record_event(
                EVENT_LIBRARY_IMPORTED,
                summary.summary_line(),
                {
                    "xml_path": summary.source.xml_path,
                    "inserted": summary.tracks_inserted,
                    "updated": summary.tracks_updated,
                    "relinked": summary.relinked_count,
                    "playlists": summary.playlists.playlists,
                    "folders": summary.playlists.folders,
                    "entries": summary.playlists.entries,
                    "missing_track_refs": summary.playlists.missing_count,
                    "marks": summary.marks.to_dict(),
                    "duration_seconds": round(summary.duration_seconds, 3),
                },
            )
        except Exception as exc:  # noqa: BLE001 — the feed is best-effort
            _logger.debug("[activity] could not record the import: %s", exc)
