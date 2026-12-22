#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""One operation over a selection that may be the whole library (ORG-07).

DEC-045 made a selection a *description* — the current query, possibly 47,913
rows — precisely so this phase could tag all of them. DEC-063 says what happens
next: below a threshold the operation applies inline, above it the same work
runs as a cancellable job, and either way every changed field writes its own
``track_history`` row under one shared batch id.

The selection is resolved once
-----------------------------
:meth:`BatchService.resolve` turns a selection into an id set at the start and
nothing re-reads it afterwards. A job that re-evaluated its query would report a
count that drifted underneath it: tag every track matching "no genre", and the
tracks stop matching as the tag lands. The id set is the batch's target, and the
count it reports is the size of that target.

Chunked transactions, and why they are not a nicety
---------------------------------------------------
ORG-02 measured the difference: a metadata write through the ordinary path costs
1.95 ms per track because each write is its own commit, and 0.014 ms inside an
open transaction — **144×**, or a hundred seconds against under a second for a
47,913-track batch. Every write service opens its transaction with
``join_existing=True``, so a batch opens one per chunk and the existing calls do
the rest. One transaction for the whole batch would be faster still and is the
wrong shape: a cancel could then only be honoured by throwing away everything
already applied, and 47,913 rows would sit in one journal.

What a chunk buys, therefore, is a cancel that is honoured within one chunk and
a failure that costs at most one chunk. What it costs is stated rather than
hidden: **a cancelled batch leaves applied work applied** (DEC-063), and the
activity event records how far it got.

A chunk is applied set-shaped, and retried one track at a time
--------------------------------------------------------------
Tagging five hundred tracks is one INSERT, not five hundred; asking a Collection
to take five hundred tracks reads its membership once rather than five hundred
times. But a set-shaped call cannot say *which* track a foreign-key violation
came from, and a track deleted while the batch runs must cost one failure rather
than five hundred. So a chunk that raises is rolled back and re-applied one
track at a time, which is the only path where the counts and the cost differ
from the fast one — and it is the path a deleted track takes.

What is recorded
----------------
One activity event per batch, carrying the operation and the counts (DEC-029) —
not one per track. The per-track detail is the history rows, which is where a
user looks for it, and every one of them carries the batch id that "revert this
batch" reverts it by, without an undo stack (CLEAN-06, DEC-008, DEC-063).

Collection membership is the exception, and deliberately so: it is not a field
of a track. ORG-04 records membership as an entry row with its own identity
(DEC-058) and writes no history for it, by any path — a drag, a menu, or this.
Writing history here alone would mean the same user action was recorded when it
came from the toolbar and not when it came from a drag, which is worse than the
gap. If membership belongs in the History tab, it belongs in
:class:`~cuepoint.services.collection_service.CollectionService`, where both
paths would get it.
"""

from __future__ import annotations

import logging
import sqlite3
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, TypeVar

from cuepoint.models.track_metadata import normalize_rating
from cuepoint.services import busy_wait
from cuepoint.services.match_apply import chosen_fields
from cuepoint.services.match_correct import correct_fields
from cuepoint.services.override_values import (
    NOTATION_CLASSIC,
    normalize_override,
    require_field,
)
from cuepoint.persistence.id_chunks import chunked, unique_ids
from cuepoint.persistence.track_query import BrowseQuery
from cuepoint.services.interfaces import (
    IActivityService,
    IBatchService,
    ICollectionService,
    IDatabaseService,
    IMatchApplyService,
    IMatchCorrectService,
    IMatchStateService,
    IMetadataService,
    ITagService,
    ITrackRepository,
)

_logger = logging.getLogger(__name__)

_T = TypeVar("_T")

#: The things a batch can do. One vocabulary, so ORG-11's context menu and its
#: selection toolbar do not each invent their own verbs — and CLEAN-04's match
#: decisions joined it rather than starting a second one.
OPERATION_SET_RATING = "set_rating"
OPERATION_SET_FAVORITE = "set_favorite"
OPERATION_ADD_TAG = "add_tag"
OPERATION_REMOVE_TAG = "remove_tag"
OPERATION_ADD_TO_COLLECTION = "add_to_collection"
OPERATION_REMOVE_FROM_COLLECTION = "remove_from_collection"
OPERATION_ACCEPT_MATCH = "accept_match"
OPERATION_REJECT_MATCH = "reject_match"
OPERATION_APPLY_MATCH = "apply_match"
OPERATION_SET_OVERRIDE = "set_override"
OPERATION_CORRECT_MATCH = "correct_match"

BATCH_OPERATIONS: Tuple[str, ...] = (
    OPERATION_SET_RATING,
    OPERATION_SET_FAVORITE,
    OPERATION_ADD_TAG,
    OPERATION_REMOVE_TAG,
    OPERATION_ADD_TO_COLLECTION,
    OPERATION_REMOVE_FROM_COLLECTION,
    OPERATION_ACCEPT_MATCH,
    OPERATION_REJECT_MATCH,
    OPERATION_APPLY_MATCH,
    OPERATION_SET_OVERRIDE,
    OPERATION_CORRECT_MATCH,
)

#: Operations that take no value: what they decide is already on each track.
_VALUELESS_OPERATIONS = (OPERATION_ACCEPT_MATCH, OPERATION_REJECT_MATCH)

#: The activity event a batch records (DEC-029, DEC-063). One per batch,
#: carrying the counts; the per-track detail lives in ``track_history``.
EVENT_BATCH_APPLIED = "library.batch"

#: Above this many tracks the operation runs as a background job rather than
#: inline (DEC-063). A named constant this step fixes, not a setting: it is a
#: statement about how long a request may block, and it is measured rather than
#: guessed. At 50,000 tracks the most expensive operation — a rating, which is
#: four statements a track — settles at **62 microseconds a track**, so a
#: thousand of them is **61 ms**: about as long as a click may take before it
#: needs a progress bar instead of a result.
BATCH_JOB_THRESHOLD = 1_000

#: Tracks per committed transaction. This number is the cancel latency and the
#: size of one journal, and it is not a speed dial: over 10,000 tracks the same
#: work takes 882 ms in chunks of 100, 561 ms in 500, 546 ms in 1,000, 524 ms in
#: 2,000 and 521 ms in 5,000. Everything past 500 is within a few per cent of
#: everything else, so the size is chosen for the cancel — measured at **41 ms**
#: between ticks while tagging 50,000 tracks — rather than for the clock.
BATCH_CHUNK_SIZE = 1_000

#: Ids per query while a selection is resolved. Paging is not an optimization:
#: ``browse_ids`` caps one request at 50,000, so an unpaged read would silently
#: batch the first page of a larger library and report it as the whole answer.
SELECTION_PAGE_SIZE = 10_000


@dataclass(frozen=True)
class BatchSelection:
    """The tracks a batch applies to: ids, or the query that names them.

    Exactly one of the two is set, and the constructor refuses anything else.
    Both would leave two answers to "what is this batch about" with nothing
    saying which wins; neither would leave a batch with no target that still
    reads as a valid request.

    A selection of 47,913 tracks never crosses the wire as 47,913 numbers
    (DEC-045); it crosses as :attr:`query` and is resolved here, once.

    :attr:`exclude_track_ids` is the other half of DEC-045's shape, added in
    ORG-11 when a user interface finally had one: "everything matching, except
    these" is what select-all-then-deselect-three means, and it is what the
    count on screen already says. Without it the renderer could either send a
    query that applies to three more tracks than it promised, or materialize
    47,913 ids to say the same thing — and both of those are the mistake this
    class exists to prevent. It is bounded by what a person can click, so it
    reintroduces nothing. It belongs to the query branch only: a selection made
    of ids already lists exactly what it means.
    """

    track_ids: Optional[Sequence[int]] = None
    query: Optional[BrowseQuery] = None
    exclude_track_ids: Sequence[int] = ()

    def __post_init__(self) -> None:
        if (self.track_ids is None) == (self.query is None):
            raise ValueError(
                "A selection is either tracks or a query, never both and never neither"
            )
        if self.track_ids is not None and self.exclude_track_ids:
            raise ValueError(
                "A selection made of ids cannot also exclude ids: leave them out"
            )

    @classmethod
    def of_ids(cls, track_ids: Sequence[int]) -> "BatchSelection":
        """The tracks a user actually has in front of them."""
        return cls(track_ids=list(track_ids))

    @classmethod
    def matching(
        cls, query: BrowseQuery, exclude: Optional[Sequence[int]] = None
    ) -> "BatchSelection":
        """Everything matching a query, minus the tracks taken back out."""
        return cls(query=query, exclude_track_ids=tuple(exclude or ()))


@dataclass(frozen=True)
class BatchOperation:
    """What to do to each track: one verb and its value.

    :meth:`validated` normalizes the value into the form it will be stored in,
    using the same functions the single-track path uses, so a batch and an
    Inspector edit cannot disagree about what ``"4"`` means.
    """

    kind: str
    value: Any = None

    def validated(self) -> "BatchOperation":
        """Return a normalized copy, or raise.

        Raises:
            ValueError: If the verb is not one of :data:`BATCH_OPERATIONS`, or
                its value is not something that verb can be given.
        """
        kind = (self.kind or "").strip()
        if kind not in BATCH_OPERATIONS:
            known = ", ".join(BATCH_OPERATIONS)
            raise ValueError(
                f"Unknown batch operation {self.kind!r}. Known operations: {known}"
            )

        if kind == OPERATION_SET_RATING:
            return replace(self, kind=kind, value=normalize_rating(self.value))
        if kind == OPERATION_SET_FAVORITE:
            if not isinstance(self.value, bool):
                # Not coerced: ``bool("false")`` is True, and a batch that
                # favorited 47,913 tracks because the word arrived as text is
                # not a mistake worth being lenient about.
                raise ValueError(f"Favorite must be true or false, not {self.value!r}")
            return replace(self, kind=kind, value=self.value)
        if kind == OPERATION_APPLY_MATCH:
            # The fields, each once, in the order asked for; which values
            # they take is each track's own accepted candidate.
            return replace(
                self, kind=kind, value=tuple(chosen_fields(_listed(self.value)))
            )
        if kind == OPERATION_SET_OVERRIDE:
            return replace(self, kind=kind, value=_override_request(self.value))
        if kind == OPERATION_CORRECT_MATCH:
            return replace(self, kind=kind, value=_correct_request(self.value))
        if kind in _VALUELESS_OPERATIONS:
            # Refused rather than ignored: a caller that sent a candidate id
            # believes it chose one, and a batch accepts what each track
            # proposes instead.
            if self.value is not None:
                raise ValueError(f"{kind} takes no value, not {self.value!r}")
            return replace(self, kind=kind, value=None)
        return replace(self, kind=kind, value=_as_id(self.value, kind))


@dataclass(frozen=True)
class BatchResult:
    """What a batch did, in the numbers a user is owed.

    ``changed`` and ``unchanged`` are separate because they are different
    sentences: "tagged 40 tracks (12 already had it)" is true and "tagged 52
    tracks" is not. ``failed`` is the tracks that could not be touched at all —
    a track deleted while the batch ran — which is counted and reported rather
    than fatal.

    The constructor refuses a result whose parts do not add up. A batch that ran
    to the end accounts for every track it resolved; only a cancelled one stops
    short, and then it says so.
    """

    batch_id: str
    operation: str
    target: str
    total: int
    changed: int = 0
    unchanged: int = 0
    failed: int = 0
    cancelled: bool = False
    #: The entries an add-to-Collection made, so the add can be undone by
    #: removing them (M519). Only for that operation, and only up to
    #: :data:`UNDO_ENTRIES_MAX`; kept out of :meth:`to_dict`, which the activity
    #: feed stores, and answered by :meth:`answer`.
    added_entry_ids: Tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.completed > self.total:
            raise ValueError(
                f"A batch cannot account for {self.completed} of {self.total} tracks"
            )
        if not self.cancelled and self.completed != self.total:
            raise ValueError(
                f"A batch that was not cancelled accounts for every track it "
                f"resolved: {self.completed} of {self.total}"
            )

    @property
    def completed(self) -> int:
        """How many tracks the batch reached, however it went for them."""
        return self.changed + self.unchanged + self.failed

    def to_dict(self) -> Dict[str, Any]:
        """The counts as a payload, for a job result and ORG-08's response."""
        return {
            "batch_id": self.batch_id,
            "operation": self.operation,
            "target": self.target,
            "total": self.total,
            "changed": self.changed,
            "unchanged": self.unchanged,
            "failed": self.failed,
            "cancelled": self.cancelled,
        }

    def answer(self) -> Dict[str, Any]:
        """The counts, and what an undo of this batch would need (M519).

        ``added_entry_ids`` names the entries an add-to-Collection made and
        ``undoable`` says the list is whole: an add of more than
        :data:`UNDO_ENTRIES_MAX` tracks answers an empty list and ``False``
        rather than a payload of tens of thousands of ids.
        """
        added = self.operation == OPERATION_ADD_TO_COLLECTION
        return {
            **self.to_dict(),
            "added_entry_ids": list(self.added_entry_ids),
            "undoable": bool(added and (self.added_entry_ids or self.changed == 0)),
        }


#: The most entries an add reports for its undo (M519).
UNDO_ENTRIES_MAX = 10_000

#: Called with (completed, total) as a batch works through its chunks.
BatchProgressCallback = Callable[[int, int], None]

#: Asked between chunks. Returning True stops the batch where it is.
BatchCancelCallback = Callable[[], bool]


class BatchService(IBatchService):
    """Applies one operation to a selection of any size (ORG-07, DEC-063).

    Owns no rules of its own about ratings, tags or Collections: each operation
    is delegated to the service that owns it, so a batch and a single-track edit
    validate identically and record identically. What lives here is the part
    neither of them has — resolving a selection once, moving through it in
    committed chunks, honouring a cancel, counting what happened, and saying so
    once in the activity feed.
    """

    def __init__(
        self,
        metadata_service: IMetadataService,
        tag_service: ITagService,
        collection_service: ICollectionService,
        track_repository: ITrackRepository,
        activity_service: IActivityService,
        database_service: IDatabaseService,
        match_state_service: IMatchStateService,
        match_apply_service: IMatchApplyService,
        match_correct_service: Optional[IMatchCorrectService] = None,
    ) -> None:
        """Initialize the service.

        Args:
            metadata_service: Ratings and favorites, with their history.
            tag_service: Tag assignment, with its history.
            collection_service: Collection membership.
            track_repository: Resolves a query selection to ids, through the
                same projection the table itself pages (DEC-045).
            activity_service: Where the one event per batch is recorded.
            database_service: Used only to open the transaction a chunk shares.
                No SQL is run here.
            match_state_service: Match decisions, with their history (CLEAN-04).
            match_apply_service: Applying accepted matches (CLEAN-05).
            match_correct_service: Accepting and applying in one act (C14);
                without it ``correct_match`` is refused.
        """
        self._metadata = metadata_service
        self._tags = tag_service
        self._collections = collection_service
        self._tracks = track_repository
        self._activity = activity_service
        self._db = database_service
        self._states = match_state_service
        self._apply = match_apply_service
        self._correct = match_correct_service

    def resolve(self, selection: BatchSelection) -> List[int]:
        """Turn a selection into the ids it names, once.

        Ids are deduplicated: the same track named twice is one track, and
        counting it twice would report a number no user could reconcile with
        what they selected.

        Raises:
            ValueError: If the selection names no tracks at all. A batch over
                nothing is a request that cannot be honoured, not a batch that
                did nothing — and refusing it here means a job is never started
                for work that does not exist. A selection that excludes
                everything it matched is exactly that, and is refused the same
                way rather than reported as a batch of zero.
            BrowseQueryError: If the query cannot be built.
        """
        if selection.track_ids is not None:
            found = unique_ids(selection.track_ids)
        else:
            query = selection.query
            assert query is not None  # guaranteed by BatchSelection
            found = self._matching_ids(query.validated())
            if selection.exclude_track_ids:
                taken_out = set(unique_ids(selection.exclude_track_ids))
                found = [track_id for track_id in found if track_id not in taken_out]

        if not found:
            raise ValueError(
                "That selection names no tracks, so there is nothing to apply "
                "the change to"
            )
        return found

    def check(
        self, operation: BatchOperation, track_ids: Optional[Sequence[int]] = None
    ) -> str:
        """Refuse an operation that cannot be applied, and name what it targets.

        Everything :meth:`apply_batch` would refuse before its first write, in
        the one place a caller can ask about it without applying anything: the
        verb, its value, and whether the tag or Collection it names is still
        there. The engine asks before it decides whether to start a job, so a
        request that cannot be honoured comes back as a refusal rather than as
        a job that starts and fails.

        Given the tracks it would apply to, it also asks whether they fit
        (PREP-02): a selection that would take a Set past its limit is refused
        whole, rather than added a chunk at a time until the limit stops it.

        Raises:
            ValueError: If the operation is unknown, its value is wrong for it,
                its target does not exist, or the tracks would not fit it.

        Returns:
            The name of what it applies — a tag's name, a Collection's name, or
            the value itself for a rating or a favorite.
        """
        applier = self._applier_for(operation.validated())
        target = applier.target()
        if track_ids is not None:
            applier.admit(track_ids)
        return target

    def apply_batch(
        self,
        selection: BatchSelection,
        operation: BatchOperation,
        *,
        on_progress: Optional[BatchProgressCallback] = None,
        should_cancel: Optional[BatchCancelCallback] = None,
    ) -> BatchResult:
        """Apply one operation to every track a selection names.

        Args:
            selection: Ids, or the query that names them.
            operation: The verb and its value.
            on_progress: Called with (completed, total) after each chunk, and
                once with (0, total) before the first.
            should_cancel: Asked before each chunk. Work already applied stays
                applied (DEC-063), and the result says how far it got.

        Raises:
            ValueError: If the operation is not one this service knows, its
                value is wrong for it, its target does not exist, or the
                selection names no tracks. Every one of those is refused before
                anything is written.

        Returns:
            What happened, in counts.
        """
        wanted = operation.validated()
        track_ids = self.resolve(selection)
        applier = self._applier_for(wanted)
        # Before the first write, and outside every transaction: a tag or a
        # Collection that is not there refuses the batch by name once, rather
        # than failing 47,913 times and reporting that as the answer.
        target = applier.target()
        applier.admit(track_ids)
        applier.begin()

        batch_id = str(uuid.uuid4())
        total = len(track_ids)
        changed = unchanged = failed = 0
        cancelled = False
        completed = 0
        _report(on_progress, 0, total)

        for chunk in chunked(track_ids, BATCH_CHUNK_SIZE):
            if should_cancel is not None and should_cancel():
                cancelled = True
                break
            chunk_changed, chunk_unchanged, chunk_failed = self._apply_chunk(
                applier, chunk, batch_id
            )
            changed += chunk_changed
            unchanged += chunk_unchanged
            failed += chunk_failed
            completed += len(chunk)
            _report(on_progress, completed, total)

        result = BatchResult(
            batch_id=batch_id,
            operation=wanted.kind,
            target=target,
            total=total,
            changed=changed,
            unchanged=unchanged,
            failed=failed,
            cancelled=cancelled,
            added_entry_ids=applier.added_entry_ids()[:UNDO_ENTRIES_MAX]
            if changed <= UNDO_ENTRIES_MAX
            else (),
        )
        self._record(result, applier)
        return result

    # --------------------------------------------------------------- helpers

    def _apply_chunk(
        self, applier: "_Applier", chunk: Sequence[int], batch_id: str
    ) -> Tuple[int, int, int]:
        """Apply one chunk in one transaction, returning its three counts.

        The fast path is one set-shaped call. When it raises — a track deleted
        while the batch ran is the case that matters — the chunk has rolled
        back and written nothing, so it is re-applied one track at a time to
        find out which one it was. That costs the chunk twice, on the only path
        where the alternative is five hundred tracks reported as failures
        because one of them was.
        """
        try:
            applied = _waiting(lambda: self._apply_together(applier, chunk, batch_id))
            return applied, len(chunk) - applied, 0
        except (ValueError, sqlite3.Error) as exc:
            if busy_wait.database_busy(exc):
                # Still busy after waiting: the chunk wrote nothing, and one
                # track at a time would only find the same lock again.
                raise
            _logger.warning(
                "[batch] %s: a chunk of %d could not be applied together (%s); "
                "retrying one track at a time",
                applier.operation,
                len(chunk),
                exc,
            )

        changed = unchanged = failed = 0
        with self._db.transaction():
            # The lock is held from here on, so a savepoint below cannot be busy.
            for track_id in chunk:
                try:
                    # A savepoint per track: one that fails after some of its
                    # writes (a Correct that accepted, then could not write a
                    # field) is undone whole, not left half done in the chunk.
                    with self._db.savepoint():
                        applied = applier.apply((track_id,), batch_id)
                except (ValueError, sqlite3.Error) as exc:
                    _logger.info("[batch] track %s skipped: %s", track_id, exc)
                    failed += 1
                else:
                    changed += applied
                    unchanged += 1 - applied
        return changed, unchanged, failed

    def _apply_together(
        self, applier: "_Applier", chunk: Sequence[int], batch_id: str
    ) -> int:
        """Apply one chunk in one transaction: a busy answer wrote none of it."""
        with self._db.transaction():
            return applier.apply(chunk, batch_id)

    def _matching_ids(self, query: BrowseQuery) -> List[int]:
        """Read every id a query matches, a page at a time."""
        found: List[int] = []
        while True:
            page = self._tracks.browse_ids(
                query, limit=SELECTION_PAGE_SIZE, offset=len(found)
            )
            found.extend(page)
            if len(page) < SELECTION_PAGE_SIZE:
                return found

    def _applier_for(self, operation: BatchOperation) -> "_Applier":
        """Return the thing that knows how to do this operation."""
        if operation.kind == OPERATION_SET_RATING:
            return _SetRating(self._metadata, operation.value)
        if operation.kind == OPERATION_SET_FAVORITE:
            return _SetFavorite(self._metadata, operation.value)
        if operation.kind == OPERATION_ADD_TAG:
            return _Tagging(self._tags, operation.value, adding=True)
        if operation.kind == OPERATION_REMOVE_TAG:
            return _Tagging(self._tags, operation.value, adding=False)
        if operation.kind == OPERATION_ADD_TO_COLLECTION:
            return _AddToCollection(self._collections, operation.value)
        if operation.kind == OPERATION_ACCEPT_MATCH:
            return _DecideMatch(self._states, accepting=True)
        if operation.kind == OPERATION_REJECT_MATCH:
            return _DecideMatch(self._states, accepting=False)
        if operation.kind == OPERATION_APPLY_MATCH:
            return _ApplyMatch(self._apply, self._metadata, operation.value)
        if operation.kind == OPERATION_SET_OVERRIDE:
            return _SetOverride(self._metadata, operation.value)
        if operation.kind == OPERATION_CORRECT_MATCH:
            if self._correct is None:
                raise ValueError("Correcting matches is not available")
            return _CorrectMatch(self._correct, self._metadata, operation.value)
        # The last one rather than an else-raise: ``validated`` has already
        # refused everything that is not in the vocabulary, and a branch no
        # test can reach is a branch that is not there.
        return _RemoveFromCollection(self._collections, operation.value)

    def _record(self, result: BatchResult, applier: "_Applier") -> None:
        """Record the one event a batch writes (DEC-029, DEC-063).

        Written after the chunks rather than inside one, because it describes
        all of them — including a cancelled run, where saying how far it got is
        the whole point. It waits while the library is busy, since the chunks
        it describes are already committed.
        """
        summary = _summarize(applier.describe(result), result)
        detail = result.to_dict()
        _waiting(
            lambda: self._activity.record_event(EVENT_BATCH_APPLIED, summary, detail)
        )


def _waiting(work: Callable[[], _T]) -> _T:
    """Run one transaction's work, trying it again while the library is busy.

    A batch is several transactions, so it is never run again whole: each one
    waits on its own (Sentry PYTHON-1N), and a busy answer from one of them
    wrote nothing of it.
    """
    return busy_wait.retry_while_busy(
        work,
        patience_seconds=busy_wait.REQUEST_PATIENCE_SECONDS,
        interval_seconds=busy_wait.REQUEST_INTERVAL_SECONDS,
    )


# ---------------------------------------------------------------------------
# The six operations
# ---------------------------------------------------------------------------


class _Applier(ABC):
    """One verb, applied to a set of tracks at a time.

    Each delegates to the service that owns the rule it is applying. None of
    them opens a transaction: :class:`BatchService` opens one per chunk and
    every service call joins it, which is what makes a chunk one commit.
    """

    #: The vocabulary word this applier is, for logs and the event.
    operation: str

    @abstractmethod
    def target(self) -> str:
        """Check what this applies to exists, and return its name.

        Cheap, and separate from :meth:`begin` on purpose: it is what decides
        whether an operation can be honoured at all, and the engine asks it
        before it decides whether to start a job — so a tag deleted a moment
        ago is a refusal rather than a job that fails.

        Raises:
            ValueError: If the tag or Collection is not there, or cannot hold
                what is being asked of it.
        """

    def admit(self, track_ids: Sequence[int]) -> None:
        """Refuse the whole selection if it cannot be applied whole.

        Nothing, for most operations: each track either takes the change or
        does not. Overridden where a limit applies to the selection as a whole,
        so that it refuses before the first chunk rather than partway through.

        Raises:
            ValueError: If the selection cannot be applied whole.
        """

    def added_entry_ids(self) -> Tuple[int, ...]:
        """The entries this operation made, for undoing it; none for most."""
        return ()

    def begin(self) -> None:
        """Read whatever the operation needs before its first chunk.

        Nothing, for most of them. Overridden where the operation needs a
        snapshot of something, which is then taken once — like the id set, and
        for the same reason.
        """

    @abstractmethod
    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        """Apply to these tracks, returning how many actually changed."""

    @abstractmethod
    def describe(self, result: BatchResult) -> str:
        """Say what this did, in a sentence an activity feed can show."""


class _SetRating(_Applier):
    """Set or clear CuePoint's rating (DEC-034, DEC-057)."""

    operation = OPERATION_SET_RATING

    def __init__(self, metadata: IMetadataService, rating: Optional[int]) -> None:
        self._metadata = metadata
        self._rating = rating

    def target(self) -> str:
        return "no rating" if self._rating is None else f"{self._rating}"

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        # One read for the whole chunk rather than one per track: the stored
        # value is what decides whether this is a change, and it is the same
        # value ``record_field_change`` compares against.
        before = self._metadata.get_many(track_ids)
        changed = 0
        for track_id in track_ids:
            record = before.get(int(track_id))
            self._metadata.set_rating(int(track_id), self._rating, batch_id)
            if (record.rating if record else None) != self._rating:
                changed += 1
        return changed

    def describe(self, result: BatchResult) -> str:
        tracks = _tracks(result.changed)
        if self._rating is None:
            return f"Cleared the rating on {tracks}"
        stars = "star" if self._rating == 1 else "stars"
        return f"Rated {tracks} {self._rating} {stars}"


class _SetFavorite(_Applier):
    """Set or clear the favorite flag."""

    operation = OPERATION_SET_FAVORITE

    def __init__(self, metadata: IMetadataService, favorite: bool) -> None:
        self._metadata = metadata
        self._favorite = favorite

    def target(self) -> str:
        return "favorite" if self._favorite else "not favorite"

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        before = self._metadata.get_many(track_ids)
        changed = 0
        for track_id in track_ids:
            record = before.get(int(track_id))
            self._metadata.set_favorite(int(track_id), self._favorite, batch_id)
            if bool(record.favorite if record else False) != self._favorite:
                changed += 1
        return changed

    def describe(self, result: BatchResult) -> str:
        tracks = _tracks(result.changed)
        return f"Favorited {tracks}" if self._favorite else f"Unfavorited {tracks}"


class _Tagging(_Applier):
    """Put a tag on tracks, or take it off (ORG-03).

    One class for both directions: they are the same operation with the same
    target, the same idempotence and the same history entry inverted, and two
    classes would be the same code twice.
    """

    def __init__(self, tags: ITagService, tag_id: int, *, adding: bool) -> None:
        self._tags = tags
        self._tag_id = tag_id
        self._adding = adding
        self.operation = OPERATION_ADD_TAG if adding else OPERATION_REMOVE_TAG

    def target(self) -> str:
        # The vocabulary read, rather than a lookup of our own: it answers both
        # questions at once — whether the tag is there, and what it is called,
        # which the event has to say.
        for usage in self._tags.list_all():
            if usage.tag.id == self._tag_id:
                return usage.tag.name
        raise ValueError(f"No such tag: {self._tag_id}")

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        if self._adding:
            return len(self._tags.assign(track_ids, self._tag_id, batch_id))
        return len(self._tags.unassign(track_ids, self._tag_id, batch_id))

    def describe(self, result: BatchResult) -> str:
        tracks = _tracks(result.changed)
        if self._adding:
            return f"Tagged {tracks} as “{result.target}”"
        return f"Removed “{result.target}” from {tracks}"


class _AddToCollection(_Applier):
    """Append tracks to a Collection, skipping the ones already there."""

    operation = OPERATION_ADD_TO_COLLECTION

    def __init__(self, collections: ICollectionService, collection_id: int) -> None:
        self._collections = collections
        self._collection_id = collection_id
        self._entries: List[int] = []

    def added_entry_ids(self) -> Tuple[int, ...]:
        return tuple(self._entries)

    def target(self) -> str:
        return _require_collection_named(self._collections, self._collection_id)

    def admit(self, track_ids: Sequence[int]) -> None:
        # A Set holds at most MAX_SET_ENTRIES (PREP-02), and chunks commit one
        # at a time: checked once, for everything, before any of it.
        self._collections.check_add(self._collection_id, track_ids)

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        # No batch id: membership is an entry row rather than a field of a
        # track, and ORG-04 writes no history for it by any path.
        added = self._collections.add_tracks(self._collection_id, track_ids)
        self._entries.extend(added.added_entry_ids)
        return added.added

    def describe(self, result: BatchResult) -> str:
        return f"Added {_tracks(result.changed)} to “{result.target}”"


class _RemoveFromCollection(_Applier):
    """Take tracks out of a Collection, entries and all (DEC-058).

    A track a user put in a Collection twice has two entries, and "remove it"
    means both: the alternative is a removal that leaves the track visibly
    still there.
    """

    operation = OPERATION_REMOVE_FROM_COLLECTION

    def __init__(self, collections: ICollectionService, collection_id: int) -> None:
        self._collections = collections
        self._collection_id = collection_id
        self._entries: Dict[int, List[int]] = {}

    def target(self) -> str:
        return _require_collection_named(self._collections, self._collection_id)

    def begin(self) -> None:
        # Membership is read once, like the selection itself, and for the same
        # reason: what the batch is about is decided at the start.
        for entry in self._collections.entries(self._collection_id):
            if entry.id is not None:
                self._entries.setdefault(int(entry.track_id), []).append(int(entry.id))

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        holding = [
            int(track_id) for track_id in track_ids if self._entries.get(int(track_id))
        ]
        entry_ids = [
            entry_id for track_id in holding for entry_id in self._entries[track_id]
        ]
        if not entry_ids:
            return 0
        self._collections.remove_entries(entry_ids)
        return len(holding)

    def describe(self, result: BatchResult) -> str:
        return f"Removed {_tracks(result.changed)} from “{result.target}”"


class _DecideMatch(_Applier):
    """Accept or reject what the matcher proposed (CLEAN-04, DEC-067).

    One class for both, as tagging is, because they are the same act inverted.
    A batch runs over a query that may name forty thousand tracks, so it
    decides only what nobody has: a track a user already accepted or rejected
    is left as it is and counted unchanged, and so is a track never matched.
    Overriding a person's decision is a per-track act, which is the protection
    DEC-067 exists for.

    One exception, for accepting only: a track a user ticked that a newer search
    disagrees with is listed as To check, and accepting it here confirms the
    same candidate again, which ends the dispute (B4,
    :meth:`~cuepoint.services.match_state.MatchStateService.accept_proposed`).
    """

    def __init__(self, states: IMatchStateService, *, accepting: bool) -> None:
        self._states = states
        self._accepting = accepting
        self.operation = OPERATION_ACCEPT_MATCH if accepting else OPERATION_REJECT_MATCH

    def target(self) -> str:
        return "Beatport match"

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        decide = (
            self._states.accept_proposed
            if self._accepting
            else self._states.reject_proposed
        )
        return sum(1 for track_id in track_ids if decide(int(track_id), batch_id))

    def describe(self, result: BatchResult) -> str:
        verb = "Accepted" if self._accepting else "Rejected"
        return f"{verb} the Beatport match for {_tracks(result.changed)}"


class _ApplyMatch(_Applier):
    """Copy chosen fields from each track's accepted match (CLEAN-05, DEC-068).

    A track that is not accepted is left as it is and counted unchanged, and a
    field its candidate has no value for is skipped rather than written empty,
    so an override the user already has is never erased by a batch.
    """

    operation = OPERATION_APPLY_MATCH

    def __init__(
        self,
        apply: IMatchApplyService,
        metadata: IMetadataService,
        fields: Sequence[str],
    ) -> None:
        self._apply = apply
        self._metadata = metadata
        self._fields = tuple(fields)
        self._notation = ""

    def target(self) -> str:
        return ", ".join(_FIELD_WORDS[name] for name in self._fields)

    def begin(self) -> None:
        # Asked once for the whole batch: the notation is the library's, and
        # counting fifty thousand keys per track would be the whole cost.
        self._notation = self._metadata.key_notation()

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        return sum(
            1
            for track_id in track_ids
            if self._apply.apply_decided(
                int(track_id), self._fields, batch_id, self._notation
            )
        )

    def describe(self, result: BatchResult) -> str:
        return f"Applied the Beatport {result.target} to {_tracks(result.changed)}"


class _CorrectMatch(_Applier):
    """Accept what each track proposes and copy the ticked fields (C14, DEC-068).

    Accepting follows :class:`_DecideMatch`'s rule, so a decision a person made
    is kept; unlike it, a track the person accepted still gets the fields. Each
    field follows :class:`_ApplyMatch`'s: one the candidate has no value for is
    skipped, never written empty. With ``replace_key`` a key that is the
    person's own correction is cleared so Beatport's shows (DEC-201).
    """

    operation = OPERATION_CORRECT_MATCH

    def __init__(
        self,
        correct: IMatchCorrectService,
        metadata: IMetadataService,
        request: Dict[str, Any],
    ) -> None:
        self._correct = correct
        self._metadata = metadata
        self._fields: Tuple[str, ...] = tuple(request["fields"])
        self._replace_key: bool = request["replace_key"]
        self._notation = ""

    def target(self) -> str:
        if not self._fields:
            return "Beatport match"
        return ", ".join(_FIELD_WORDS[name] for name in self._fields)

    def begin(self) -> None:
        # Asked once for the whole batch, as an apply asks it, and only when
        # the key is in play: no other field reads the notation.
        if self._replace_key:
            self._notation = self._metadata.key_notation()

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        return sum(
            1
            for track_id in track_ids
            if self._correct.correct_proposed(
                int(track_id),
                self._fields,
                self._replace_key,
                batch_id,
                self._notation,
            )
        )

    def describe(self, result: BatchResult) -> str:
        if not self._fields:
            return f"Accepted the Beatport match for {_tracks(result.changed)}"
        return f"Corrected {_tracks(result.changed)} with the Beatport {result.target}"


class _SetOverride(_Applier):
    """Type one override onto tracks, or clear it (CLEAN-05, DEC-069)."""

    operation = OPERATION_SET_OVERRIDE

    def __init__(self, metadata: IMetadataService, request: Dict[str, Any]) -> None:
        self._metadata = metadata
        self._field: str = request["field"]
        self._value = request["value"]
        self._notation = ""

    def target(self) -> str:
        words = _FIELD_WORDS[self._field]
        return (
            f"no {words} override" if self._value is None else f"{words} {self._value}"
        )

    def begin(self) -> None:
        self._notation = self._metadata.key_notation()

    def apply(self, track_ids: Sequence[int], batch_id: str) -> int:
        before = self._metadata.get_many(track_ids)
        changed = 0
        for track_id in track_ids:
            record = self._metadata.set_override(
                int(track_id),
                self._field,
                self._value,
                batch_id=batch_id,
                notation=self._notation,
            )
            previous = before.get(int(track_id))
            if (getattr(previous, self._field) if previous else None) != getattr(
                record, self._field
            ):
                changed += 1
        return changed

    def describe(self, result: BatchResult) -> str:
        words = _FIELD_WORDS[self._field]
        if self._value is None:
            return f"Cleared the {words} override on {_tracks(result.changed)}"
        return f"Set the {words} to {self._value} on {_tracks(result.changed)}"


# ---------------------------------------------------------------------------
# Small shared pieces
# ---------------------------------------------------------------------------

#: How each override field is named in a sentence.
_FIELD_WORDS = {
    "key": "key",
    "bpm": "BPM",
    "genre": "genre",
    "label": "label",
    "year": "year",
}


def _listed(value: Any) -> Sequence[Any]:
    """A list of fields from a request, refusing anything that is not one."""
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"apply_match needs a list of fields, not {value!r}")
    return value


def _override_request(value: Any) -> Dict[str, Any]:
    """Validate ``{"field": ..., "value": ...}`` for a batch hand edit.

    The value is checked here, before any track is touched, so a bad BPM is a
    refusal of the batch rather than forty thousand failures. A key is checked
    against every notation and stored in the library's own when applied.
    """
    if not isinstance(value, dict) or set(value) != {"field", "value"}:
        raise ValueError(
            'set_override needs {"field": ..., "value": ...}, not ' + repr(value)
        )
    field = require_field(value["field"])
    typed = normalize_override(field, value["value"], NOTATION_CLASSIC)
    return {"field": field, "value": value["value"] if field == "key" else typed}


def _correct_request(value: Any) -> Dict[str, Any]:
    """Validate ``{"fields": [...], "replace_key"?: bool}`` for a batch Correct.

    ``fields`` may be empty: a batch that only accepts is a Correct with nothing
    ticked.
    """
    if (
        not isinstance(value, dict)
        or "fields" not in value
        or not set(value) <= {"fields", "replace_key"}
    ):
        raise ValueError(
            'correct_match needs {"fields": [...], "replace_key": true | false},'
            " not " + repr(value)
        )
    replace_key = value.get("replace_key", False)
    if not isinstance(replace_key, bool):
        raise ValueError("replace_key must be true or false")
    return {
        "fields": tuple(correct_fields(_listed(value["fields"]))),
        "replace_key": replace_key,
    }


def _require_collection_named(
    collections: ICollectionService, collection_id: int
) -> str:
    """Return a Collection's name, refusing anything that cannot hold tracks.

    The refusal is the tree service's own: adding *no* tracks validates the node
    and writes nothing, so which kinds hold tracks stays one rule in one place
    (ORG-04, DEC-061) rather than a second copy that could drift from it.
    """
    node = collections.get(int(collection_id))
    if node is None:
        raise ValueError(f"No such collection: {collection_id}")
    collections.add_tracks(int(collection_id), ())
    return node.name


def _as_id(value: Any, kind: str) -> int:
    """Read an identifier out of a request, refusing what is not one."""
    if isinstance(value, bool):
        raise ValueError(f"{kind} needs an id, not {value!r}")
    try:
        identifier = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{kind} needs an id, not {value!r}") from None
    if identifier <= 0:
        raise ValueError(f"{kind} needs an id, not {value!r}")
    return identifier


def _tracks(count: int) -> str:
    """``"1 track"`` or ``"40 tracks"``."""
    return f"{count} track" if count == 1 else f"{count} tracks"


def _summarize(sentence: str, result: BatchResult) -> str:
    """Add what the sentence leaves out: the tracks it did not change.

    "Tagged 40 tracks" is the answer to what happened; "12 already had it" is
    the answer to why the number is not 52, and a user who selected 52 tracks
    will ask.
    """
    notes = []
    if result.unchanged:
        notes.append(f"{result.unchanged} unchanged")
    if result.failed:
        notes.append(f"{result.failed} could not be changed")
    if result.cancelled:
        notes.append(f"cancelled after {result.completed} of {result.total}")
    if not notes:
        return sentence
    return f"{sentence}: {', '.join(notes)}"


def _report(
    callback: Optional[BatchProgressCallback], completed: int, total: int
) -> None:
    """Report progress, if anyone is listening."""
    if callback is not None:
        callback(completed, total)
