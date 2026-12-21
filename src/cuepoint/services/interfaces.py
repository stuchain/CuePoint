#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Service Interfaces

Abstract base classes defining the contracts for all services.
These interfaces enable dependency injection and testability.
"""

import sqlite3
from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from datetime import date, timedelta
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    ContextManager,
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from cuepoint.models.preflight import PreflightResult
from cuepoint.models.refresh_diff import DEFAULT_DETAIL_LIMIT
from cuepoint.models.result import TrackResult
from cuepoint.models.track import Track
from cuepoint.compat.gui_types import ProcessingController, ProgressCallback

if TYPE_CHECKING:
    # Imported for typing only: these modules import their interface from this
    # module, so a runtime import here would create a circular import.
    # Annotations referencing them are quoted forward references.
    from cuepoint.services.match_correct import CorrectOutcome
    from cuepoint.migrations import Migration
    from cuepoint.models.duplicate_group import (
        DuplicateDismissal,
        DuplicateGroupMembers,
        ScannedGroup,
    )
    from cuepoint.models.artwork import TrackArtwork
    from cuepoint.models.file_status import CurrentFile, TrackFileStatus
    from cuepoint.models.match_status import (
        PlaylistNode,
        PlaylistStatuses,
        StatusCounts,
    )
    from cuepoint.models.waveform import (
        AnalysisOutcome,
        DetailAnswer,
        WaveformAnswer,
        WaveformState,
    )
    from cuepoint.models.waveform_analysis import (
        AnalysisRunResult,
        PresentFile,
        RunProgress,
        WaveformDataDeleted,
        WorkPlan,
    )
    from cuepoint.services.waveform_analysis_service import AnalysisControl
    from cuepoint.persistence.artwork_repository import EmbeddedRecord
    from cuepoint.models.file_write import FileWrite
    from cuepoint.persistence.file_write_repository import (
        InterruptedTagJob,
        TagTarget,
    )
    from cuepoint.services.artwork_service import EmbeddableArtwork
    from cuepoint.services.tag_write_options import TagWriteOptions
    from cuepoint.services.tag_write_service import (
        TagRestoreResult,
        TagWritePreview,
        TagWriteResult,
    )
    from cuepoint.models.library_source import LibrarySource
    from cuepoint.persistence.statistics_repository import PlayedName, PlayedTrack
    from cuepoint.services.statistics_service import (
        StatisticsHealth,
        PlaysReport,
        PlaysScope,
        SpreadsReport,
    )
    from cuepoint.models.references import ReferenceSummary
    from cuepoint.models.track_metadata import TrackMetadata
    from cuepoint.models.track_credit import DerivedIndex, TrackCredit
    from cuepoint.models.track_marks import TrackMarks
    from cuepoint.services.credit_index_service import CreditIndexResult
    from cuepoint.services.marks_backfill_service import MarksBackfillResult
    from cuepoint.services.beatport_api_models import CatalogTrack
    from cuepoint.models.beatport_cache import (
        CachedBeatportCredit,
        CachedBeatportTrack,
        EntityArt,
        LibraryBeatportCredit,
    )
    from cuepoint.services.beatport_resolve_service import (
        BeatportResolveResult,
        ResolvePlan,
    )
    from cuepoint.models.beatport_cache import BeatportNameLookup
    from cuepoint.services.discovery_service import DiscoveryRequest
    from cuepoint.models.discovery_run import (
        DiscoveryRun,
        DiscoveryRunGroup,
        DiscoveryRunSource,
        GroupCard,
        GroupSelection,
        RunTracksPage,
    )
    from cuepoint.models.follow import Follow, FollowedTracks
    from cuepoint.models.wantlist import WantlistEntry, WantlistPage
    from cuepoint.services.wantlist_service import WantlistChange
    from cuepoint.services.beatport_playlist_service import (
        BeatportPlaylistResult,
        PlaylistPush,
    )
    from cuepoint.models.beatport_listing import BeatportListing
    from cuepoint.models.entity_page import (
        EntityBeatportHalf,
        EntityPage,
        EntityRef,
        EntityResolution,
        EntityTracksPage,
    )
    from cuepoint.models.similar_tracks import SimilarTracks, TraitRow
    from cuepoint.models.track_clean_state import TrackCleanState
    from cuepoint.models.rekordbox_export_values import ExportTrackValues
    from cuepoint.services.rekordbox_export_service import (
        ExportPlan,
        ExportPreview,
        ExportRequest,
        ExportResult,
        RememberedExport,
    )
    from cuepoint.models.rekordbox_export import (
        RekordboxExport,
        RekordboxExportPlaylist,
    )
    from cuepoint.services.health_service import HealthReport
    from cuepoint.services.review_export_service import ReviewExport
    from cuepoint.persistence.authored_data_repository import AuthoredTracks
    from cuepoint.models.match_attempt import (
        MatchAttempt,
        MatchCandidate,
        MatchJobTrack,
        MatchPlan,
        MatchRunSummary,
        ResumableMatch,
        TrackMatch,
    )
    from cuepoint.services.match_service import MatchDraft, MatchJobResult
    from cuepoint.models.tag import Tag, TagUsage
    from cuepoint.models.collection import (
        AddResult,
        Collection,
        CollectionEntry,
        SubtreeSummary,
    )
    from cuepoint.models.set_plan import (
        SetAcknowledgement,
        SetChapter,
        SetDetails,
        SetEntryPlan,
        SetEntryRow,
        EntryFactsRow,
        EntryTrackRow,
    )
    from cuepoint.models.refresh_diff import RefreshDiff
    from cuepoint.models.library_track import IdentityMatch, LibraryTrack, QueueTrack
    from cuepoint.models.filter_rule import Facet, FacetRange, FacetSum, RuleSet
    from cuepoint.persistence.track_query import BrowseQuery
    from cuepoint.persistence.track_repository import BulkUpsertResult
    from cuepoint.services.library_import_service import (
        ImportSummary,
        RefreshSummary,
    )
    from cuepoint.models.rekordbox_playlist import (
        PlaylistTreeWriteResult,
        RekordboxPlaylist,
    )
    from cuepoint.persistence.activity_repository import (
        ActivityEvent,
        TrackFieldChange,
    )
    from cuepoint.persistence.job_repository import JobRecord
    from cuepoint.services.backup_service import BackupInfo
    from cuepoint.services.batch_service import (
        BatchCancelCallback,
        BatchOperation,
        BatchProgressCallback,
        BatchResult,
        BatchSelection,
    )
    from cuepoint.services.collection_service import (
        FreezeResult,
        NewCollectionResult,
        NewSetResult,
        SetSource,
        SmartResolution,
    )
    from cuepoint.services.set_service import SetPlan
    from cuepoint.models.set_suggestions import SetSuggestions
    from cuepoint.services.set_analysis_service import SetAnalysisReport
    from cuepoint.services.set_list_service import SetListSaved
    from cuepoint.data.set_list_file import SetList
    from cuepoint.services.artwork_service import ArtworkScanResult
    from cuepoint.services.duplicate_service import DuplicateScanResult
    from cuepoint.services.file_check_service import FileCheckResult
    from cuepoint.services.revert_service import BatchRevert, FieldRevert
    from cuepoint.services.library_service import (
        LibraryBrowseResult,
        LibrarySearchResult,
        LibraryStats,
    )
    from cuepoint.services.checkpoint_service import CheckpointData
    from cuepoint.services.onboarding_service import OnboardingState
    from cuepoint.services.privacy_service import PrivacyPreferences
    from cuepoint.services.security_service import SecurityCheckResult


class ILoggingService(ABC):
    """Interface for logging service.

    Supports standard logging format: info("msg %s", arg) for %-style interpolation.
    """

    @abstractmethod
    def debug(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Log debug message.

        Args:
            message: Message (may contain %s, %d placeholders).
            *args: Format args for message interpolation.
            **kwargs: extra, exc_info, etc.
        """
        pass

    @abstractmethod
    def info(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Log info message.

        Args:
            message: Message (may contain %s, %d placeholders).
            *args: Format args for message interpolation.
            **kwargs: extra, exc_info, etc.
        """
        pass

    @abstractmethod
    def warning(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Log warning message.

        Args:
            message: Message (may contain %s, %d placeholders).
            *args: Format args for message interpolation.
            **kwargs: extra, exc_info, etc.
        """
        pass

    @abstractmethod
    def error(self, message: str, exc_info=None, *args: Any, **kwargs: Any) -> None:
        """Log error message."""
        pass

    @abstractmethod
    def critical(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Log critical message."""
        pass


class ICacheService(ABC):
    """Interface for caching service."""

    @abstractmethod
    def get(self, key: str) -> Optional[Any]:
        """Get value from cache."""
        pass

    @abstractmethod
    def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        """Set value in cache with optional TTL."""
        pass

    @abstractmethod
    def clear(self) -> None:
        """Clear all cache entries."""
        pass


class IConfigService(ABC):
    """Interface for configuration management service."""

    @abstractmethod
    def get(self, key: str, default: Any = None) -> Any:
        """Get configuration value by key (supports dot notation).

        Args:
            key: Configuration key. Supports dot notation (e.g., "beatport.timeout").
            default: Default value if key not found.

        Returns:
            Configuration value or default.
        """
        pass

    @abstractmethod
    def set(self, key: str, value: Any) -> None:
        """Set configuration value by key (supports dot notation).

        Args:
            key: Configuration key in dot notation (e.g., "beatport.timeout").
            value: Value to set.
        """
        pass

    @abstractmethod
    def save(self) -> None:
        """Save configuration to persistent storage."""
        pass

    @abstractmethod
    def load(self) -> None:
        """Load configuration from persistent storage."""
        pass

    @abstractmethod
    def reset_to_defaults(self) -> None:
        """Reset configuration to defaults."""
        pass

    @abstractmethod
    def validate(self) -> List[str]:
        """Validate configuration.

        Returns:
            List of validation errors (empty if valid).
        """
        pass

    @abstractmethod
    def register_change_callback(
        self, callback: Callable[[str, Any, Any], None]
    ) -> None:
        """Register a callback to be notified when configuration changes.

        Args:
            callback: Function that will be called with (key: str, old_value: Any, new_value: Any)
                     when a configuration value changes.
        """
        pass

    @abstractmethod
    def unregister_change_callback(
        self, callback: Callable[[str, Any, Any], None]
    ) -> None:
        """Unregister a configuration change callback.

        Args:
            callback: Callback function to remove.
        """
        pass


class IExportService(ABC):
    """Interface for export operations."""

    @abstractmethod
    def export_to_csv(
        self, results: List[TrackResult], filepath: str, delimiter: str = ","
    ) -> None:
        """Export results to CSV file."""
        pass

    @abstractmethod
    def export_to_json(self, results: List[TrackResult], filepath: str) -> None:
        """Export results to JSON file."""
        pass

    @abstractmethod
    def export_to_excel(self, results: List[TrackResult], filepath: str) -> None:
        """Export results to Excel file."""
        pass

    @abstractmethod
    def export_table(
        self,
        columns: Sequence[str],
        rows: Sequence[Dict[str, Any]],
        filepath: str,
        file_format: str,
        overwrite: bool = False,
        sheet_title: str = "Export",
    ) -> None:
        """Export rows of named columns as CSV, JSON or Excel (CLEAN-11)."""
        pass


class IReviewExportService(ABC):
    """Interface for "Export review list": match states and decided candidates."""

    @abstractmethod
    def export(
        self,
        selection: "BatchSelection",
        file_format: str,
        file_path: str,
        overwrite: bool = False,
    ) -> "ReviewExport":
        """Write a selection's review rows to a file."""
        ...


class IRekordboxExportService(ABC):
    """Interface for what a Rekordbox export would write (EXPORT-04, DEC-084).

    Not :class:`IExportService`, which is the CSV, JSON and Excel one reached
    from Settings. The preview is computed by walking the patch itself with the
    serialization skipped, and :meth:`export` is the same walk with it kept. That
    is the one method here that writes, and it writes one file: the XML at the
    destination a person chose, never the source and never an audio file
    (DEC-083, DEC-085).

    ``key_format`` carries no default on purpose. The vocabulary and its default
    live in ``services/tag_write_options.py`` (DEC-089), and an interface that
    spelled a notation here would be the second place to change when a fourth
    one arrives.
    """

    @abstractmethod
    def plan(self, collection_ids: Sequence[int], key_format: str) -> "ExportPlan":
        """Work out everything an export of these Collections would write."""
        ...

    @abstractmethod
    def preview(
        self, collection_ids: Sequence[int], key_format: str
    ) -> "ExportPreview":
        """Return what that export would do, before it is asked to do it."""
        ...

    @abstractmethod
    def validate(
        self, collection_ids: Sequence[int], key_format: str, destination_path: str
    ) -> "ExportRequest":
        """Refuse, with a typed reason, an export that cannot run (EXPORT-05)."""
        ...

    @abstractmethod
    def export(
        self,
        collection_ids: Sequence[int],
        key_format: str,
        destination_path: str,
        *,
        job_id: Optional[str] = None,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "ExportResult":
        """Write the export and record how it ended, whatever that was (EXPORT-05)."""
        ...

    @abstractmethod
    def remembered(self) -> "RememberedExport":
        """The folder and notation the last written export used (EXPORT-06)."""
        ...


class IRekordboxExportRepository(ABC):
    """Interface for the record of each Rekordbox export (EXPORT-05, DEC-086).

    One row per export and one per playlist it wrote. Written once, when an
    export ends, and never updated or deleted.
    """

    @abstractmethod
    def count_changes_since_last_export(self) -> int:
        """Return how many values changed since the last export wrote its file (M511).

        One per track and exportable field; every change when none was written.
        """
        ...

    @abstractmethod
    def add(self, export: "RekordboxExport") -> "RekordboxExport":
        """Record one export and return it with its id."""
        ...

    @abstractmethod
    def add_playlists(
        self, playlists: Sequence["RekordboxExportPlaylist"]
    ) -> List["RekordboxExportPlaylist"]:
        """Record the playlists an export wrote, and return them with ids."""
        ...

    @abstractmethod
    def get(self, export_id: int) -> Optional["RekordboxExport"]:
        """Return one export, or None."""
        ...

    @abstractmethod
    def for_job(self, job_id: str) -> Optional["RekordboxExport"]:
        """Return the export a job recorded, or None."""
        ...

    @abstractmethod
    def playlists_for(self, export_id: int) -> List["RekordboxExportPlaylist"]:
        """Return the playlists an export wrote, in order."""
        ...

    @abstractmethod
    def recent(self, limit: int = 20) -> List["RekordboxExport"]:
        """Return the newest exports first, whatever their outcome."""
        ...

    @abstractmethod
    def latest_written(self) -> Optional["RekordboxExport"]:
        """Return the most recent export that wrote its file (DEC-083), or None."""
        ...


class IMatcherService(ABC):
    """Interface for track matching service."""

    @abstractmethod
    def find_best_match(
        self,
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
    ) -> Tuple[Any, List[Any], List[Any], int]:
        """Find best Beatport match for a track.

        Executes search queries, fetches candidate data, scores candidates,
        and returns the best match along with all candidates and query audit trail.

        Args:
            idx: Track index (1-based) for logging.
            track_title: Track title to match.
            track_artists_for_scoring: Artist string for scoring (may differ from title).
            title_only_mode: If True, only match on title (ignore artist).
            queries: List of search queries to execute.
            input_year: Optional input year for bonus scoring.
            input_key: Optional input key for bonus scoring.
            input_mix: Optional mix flags dictionary.
            input_generic_phrases: Optional list of generic phrases from title.
            original_title: Optional title as written (with its brackets), for the
                review of same-title candidates.
            settings: Optional settings for this search only (over the global ones).

        Returns:
            Tuple containing:
            - best_candidate: Best matching BeatportCandidate or None if no match
            - all_candidates: List of all evaluated BeatportCandidate objects
            - queries_audit: List of query execution audit tuples (query_index, query_text, candidate_count, elapsed_ms)
            - last_query_index: Index of last query executed (0-based)
        """
        pass


class IBeatportService(ABC):
    """Interface for Beatport API access."""

    @abstractmethod
    def search_tracks(self, query: str, max_results: int = 50) -> List[str]:
        """Search for tracks on Beatport and return URLs."""
        pass

    @abstractmethod
    def fetch_track_data(self, url: str) -> Optional[Dict[str, Any]]:
        """Fetch detailed track data from Beatport URL."""
        pass


class ITelemetryService(ABC):
    """Interface for opt-in telemetry (Step 14)."""

    @abstractmethod
    def track(
        self, event_name: str, properties: Optional[Dict[str, Any]] = None
    ) -> None:
        """Track a telemetry event. No-op if disabled."""
        pass

    @abstractmethod
    def flush(self) -> None:
        """Flush queued events."""
        pass

    @abstractmethod
    def delete_local_data(self) -> None:
        """Delete local telemetry data (on opt-out)."""
        pass


class IProcessorService(ABC):
    """Interface for track processing service."""

    @abstractmethod
    def run_preflight(
        self,
        xml_path: str,
        playlist_name: str,
        output_dir: Optional[str] = None,
        settings: Optional[Dict[str, Any]] = None,
        force: bool = False,
    ) -> PreflightResult:
        """Run preflight validation for a run request."""
        pass

    @abstractmethod
    def process_track(
        self, idx: int, track: Track, settings: Optional[Dict[str, Any]] = None
    ) -> TrackResult:
        """Process a single track and return result."""
        pass

    @abstractmethod
    def process_playlist(
        self, tracks: List[Track], settings: Optional[Dict[str, Any]] = None
    ) -> List[TrackResult]:
        """Process a playlist of tracks."""
        pass

    @abstractmethod
    def process_playlist_from_xml(
        self,
        xml_path: str,
        playlist_name: str,
        settings: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[ProgressCallback] = None,
        controller: Optional[ProcessingController] = None,
        auto_research: bool = False,
    ) -> List[TrackResult]:
        """Process playlist from XML file with GUI-friendly interface.

        This method processes all tracks in a playlist from a Rekordbox XML file
        and returns structured results. It supports progress callbacks, cancellation,
        and auto-research of unmatched tracks.

        Args:
            xml_path: Path to Rekordbox XML export file.
            playlist_name: Name of playlist to process (must exist in XML).
            settings: Optional settings override dictionary.
            progress_callback: Optional callback for progress updates.
            controller: Optional controller for cancellation support.
            auto_research: If True, automatically re-search unmatched tracks with
                enhanced settings.

        Returns:
            List of TrackResult objects (one per track).

        Raises:
            ProcessingError: If XML file not found, playlist not found, or parsing
                errors occur.
        """
        pass

    @abstractmethod
    def process_playlist_from_m3u(
        self,
        m3u_path: str,
        settings: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[ProgressCallback] = None,
        controller: Optional[ProcessingController] = None,
    ) -> Tuple[List[TrackResult], Optional[str]]:
        """Process tracks from an M3U/M3U8 playlist file.

        Returns:
            Tuple of (list of TrackResult, optional warning message e.g. 'X of Y files found').
        """
        ...


class IDatabaseService(ABC):
    """Interface for the CuePoint library database.

    Owns connection lifecycle for the persistent library store: tracks,
    playlists, match decisions and CuePoint-owned metadata.
    """

    @property
    @abstractmethod
    def db_path(self) -> Path:
        """Path to the SQLite database file."""
        ...

    @abstractmethod
    def connect(self) -> "sqlite3.Connection":
        """Return this thread's connection, opening it if needed.

        The connection is owned by the service; callers must not close it.
        """
        ...

    @abstractmethod
    def transaction(
        self, join_existing: bool = False
    ) -> "AbstractContextManager[sqlite3.Connection]":
        """Context manager running a unit of work in a transaction.

        Commits on success, rolls back on exception.

        Args:
            join_existing: Participate in a transaction the caller already
                opened rather than refusing, doing nothing on the way out so
                that block still owns the commit or rollback. This is what lets
                several repositories succeed or fail together — a refresh that
                deletes tracks and then fails must undo the deletion.
        """
        ...

    @abstractmethod
    def read_snapshot(self) -> "AbstractContextManager[sqlite3.Connection]":
        """Context manager reading several things as of one moment.

        A deferred transaction that is always rolled back: it never takes the
        write lock, so a read cannot queue behind (or fail on) a writer. Joins
        a transaction already open on this connection and leaves its outcome to
        the owner. Only reads belong inside.
        """
        ...

    @abstractmethod
    def savepoint(self) -> "AbstractContextManager[sqlite3.Connection]":
        """Context manager for a part of the open transaction that can fail alone.

        On an exception everything written inside is undone and the exception
        propagates; the transaction itself stays open for its owner to decide.

        Raises:
            DatabaseError: If no transaction is open.
        """
        ...

    @abstractmethod
    def execute_script(self, script: str) -> None:
        """Execute a multi-statement SQL script (used by migrations)."""
        ...

    @abstractmethod
    def close(self) -> None:
        """Close this thread's connection, if open."""
        ...

    @abstractmethod
    def close_all(self) -> None:
        """Close every connection opened by this service, across all threads."""
        ...

    def schema_known_current(self, versions: Tuple[int, ...]) -> bool:
        """Whether these migrations were found all applied since the file was last replaced.

        Lets a migration runner skip asking the database again (DEC-223). A
        service that does not remember says no, and every runner asks.
        """
        return False

    def note_schema_current(self, versions: Tuple[int, ...]) -> None:
        """Remember that these migrations are all applied (DEC-223)."""
        return None


class IBackupService(ABC):
    """Interface for library database backup and restore (DEC-009)."""

    @abstractmethod
    def create_backup(self, reason: str = "manual") -> "BackupInfo":
        """Write a consistent copy of the database and prune old ones."""
        ...

    @abstractmethod
    def backup_on_launch(self) -> Optional["BackupInfo"]:
        """Back up if enabled and the database changed since the last backup."""
        ...

    @abstractmethod
    def list_backups(self) -> List["BackupInfo"]:
        """Return backups, newest first."""
        ...

    @abstractmethod
    def prune(self, keep: Optional[int] = None) -> int:
        """Delete the oldest backups beyond the retention cap."""
        ...

    @abstractmethod
    def verify_backup(self, backup_path: Path) -> None:
        """Check a backup is a readable library before it is used."""
        ...

    @abstractmethod
    def sweep_partials(self) -> int:
        """Remove backups an earlier run left half-written."""
        ...

    @abstractmethod
    def backup_path(self, name: str) -> Path:
        """The backup called ``name`` in the backup folder, or raise."""
        ...

    @abstractmethod
    def delete_backup(self, name: str) -> None:
        """Delete one backup by name."""
        ...

    @abstractmethod
    def ensure_pre_upgrade(
        self, pending: Optional[Sequence[int]] = None
    ) -> "BackupInfo":
        """The copy to keep before an upgrade: found or taken, never skipped."""
        ...

    @abstractmethod
    def restore(self, backup_path: Path) -> "BackupInfo":
        """Replace the library database with a backup."""
        ...


class IActivityRepository(ABC):
    """Interface for the activity feed and per-track field history.

    Both are append-only: implementations expose no update or delete.
    """

    @abstractmethod
    def add_event(self, event: "ActivityEvent") -> "ActivityEvent":
        """Append an activity event."""
        ...

    @abstractmethod
    def recent_events(
        self, limit: int = 50, event_type: Optional[str] = None
    ) -> List["ActivityEvent"]:
        """Return recent activity, newest first."""
        ...

    @abstractmethod
    def event_count(self) -> int:
        """Return the number of recorded activity events."""
        ...

    @abstractmethod
    def add_field_change(self, change: "TrackFieldChange") -> "TrackFieldChange":
        """Append a field change to a track's history."""
        ...

    @abstractmethod
    def history_for_track(
        self, track_id: int, limit: Optional[int] = None
    ) -> List["TrackFieldChange"]:
        """Return a track's field history, newest first."""
        ...

    @abstractmethod
    def get_field_change(self, change_id: int) -> Optional["TrackFieldChange"]:
        """Return one recorded field change, or None."""
        ...

    @abstractmethod
    def history_count(self, track_id: Optional[int] = None) -> int:
        """Return the number of recorded field changes."""
        ...

    @abstractmethod
    def batch_change_ids(
        self, batch_id: str, track_id: Optional[int] = None
    ) -> List[int]:
        """Return the ids of every change in a batch (or one track's), newest first."""
        ...

    @abstractmethod
    def batch_field_counts(self, batch_id: str) -> Dict[str, int]:
        """Return how many changes a batch recorded per field."""
        ...

    @abstractmethod
    def get_field_changes(self, change_ids: Sequence[int]) -> List["TrackFieldChange"]:
        """Return recorded changes in the order their ids were given."""
        ...

    @abstractmethod
    def previous_change(
        self, track_id: int, field_name: str, before_change_id: int
    ) -> Optional["TrackFieldChange"]:
        """Return the latest change to a track's field recorded before another."""
        ...

    @abstractmethod
    def batch_events(self, batch_id: str) -> List["ActivityEvent"]:
        """Return the activity events describing a batch, newest first."""
        ...


class IActivityService(ABC):
    """Interface for recording activity and reverting track fields (DEC-008)."""

    @abstractmethod
    def record_event(
        self,
        event_type: str,
        summary: str,
        detail: Optional[Dict[str, Any]] = None,
    ) -> "ActivityEvent":
        """Append a user-readable activity event."""
        ...

    @abstractmethod
    def record_field_change(
        self,
        track_id: int,
        field_name: str,
        old_value: Any,
        new_value: Any,
        source: str = "cuepoint",
        batch_id: Optional[str] = None,
    ) -> Optional["TrackFieldChange"]:
        """Record a change to one track field, optionally as part of a batch."""
        ...

    @abstractmethod
    def apply_field_change(
        self,
        track: "LibraryTrack",
        field_name: str,
        new_value: Any,
        source: str = "cuepoint",
    ) -> Optional["TrackFieldChange"]:
        """Set a field on a track, persist it, and record the change."""
        ...

    @abstractmethod
    def recent_events(
        self, limit: int = 50, event_type: Optional[str] = None
    ) -> List["ActivityEvent"]:
        """Return recent activity, newest first."""
        ...

    @abstractmethod
    def event_count(self) -> int:
        """Return how many activity events have been recorded in total."""
        ...

    @abstractmethod
    def track_history(
        self, track_id: int, limit: Optional[int] = None
    ) -> List["TrackFieldChange"]:
        """Return a track's field history, newest first."""
        ...

    @abstractmethod
    def revert_field_change(self, change_id: int) -> "TrackFieldChange":
        """Restore the value a field held before a recorded change."""
        ...


class IJobRepository(ABC):
    """Interface for durable background-job records (DEC-007)."""

    @abstractmethod
    def save(self, record: "JobRecord") -> None:
        """Insert or update a job record."""
        ...

    @abstractmethod
    def get(self, job_id: str) -> Optional["JobRecord"]:
        """Return a job record by id, or None."""
        ...

    @abstractmethod
    def list_recent(self, limit: int = 50) -> List["JobRecord"]:
        """Return the most recent job records, newest first."""
        ...

    @abstractmethod
    def count(self) -> int:
        """Return the number of stored job records."""
        ...

    @abstractmethod
    def mark_interrupted(self, updated_at: str) -> int:
        """Close out jobs left running by a previous process."""
        ...


class ILibraryService(ABC):
    """Interface for the persistent library entry point.

    Engine handlers, the CLI and the renderer call this rather than reaching
    for repositories directly.
    """

    @abstractmethod
    def get_track(self, track_id: int) -> Optional["LibraryTrack"]:
        """Return a track by its library id, or None."""
        ...

    @abstractmethod
    def find_by_rekordbox_id(self, rekordbox_track_id: str) -> Optional["LibraryTrack"]:
        """Return the track with this Rekordbox TrackID, or None."""
        ...

    @abstractmethod
    def list_tracks(
        self, limit: Optional[int] = None, offset: int = 0
    ) -> List["LibraryTrack"]:
        """Return tracks ordered by artist then title."""
        ...

    @abstractmethod
    def search_tracks(
        self, query: str, limit: int = 50, offset: int = 0
    ) -> "LibrarySearchResult":
        """Return tracks matching a query, with the unpaged total."""
        ...

    @abstractmethod
    def browse_tracks(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional["RuleSet"] = None,
        sort: str = "artist",
        direction: str = "asc",
        limit: int = 100,
        offset: int = 0,
    ) -> "LibraryBrowseResult":
        """Return one scoped, filtered, sorted window of the library."""
        ...

    @abstractmethod
    def browse_track_ids(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional["RuleSet"] = None,
        sort: str = "artist",
        direction: str = "asc",
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> "LibraryBrowseResult":
        """Return the ids of one window, in the same order as the rows."""
        ...

    @abstractmethod
    def browse_queue_tracks(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional["RuleSet"] = None,
        sort: str = "artist",
        direction: str = "asc",
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> "LibraryBrowseResult":
        """Return one window of the view as playable queue entries."""
        ...

    @abstractmethod
    def facet(
        self,
        field: str,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional["RuleSet"] = None,
        limit: int = 0,
        collection_id: Optional[int] = None,
    ) -> "Facet":
        """Return the values a field takes in the current view (DEC-043)."""
        ...

    @abstractmethod
    def facet_range(
        self,
        field: str,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional["RuleSet"] = None,
        collection_id: Optional[int] = None,
    ) -> "FacetRange":
        """Return the span of a numeric field in the current view."""
        ...

    @abstractmethod
    def browse_count(
        self,
        query: str = "",
        playlist_id: Optional[int] = None,
        rules: Optional["RuleSet"] = None,
        collection_id: Optional[int] = None,
    ) -> int:
        """Return how many tracks the view holds: a window's ``total`` alone."""
        ...

    @abstractmethod
    def track_count(self) -> int:
        """Return the number of tracks in the library."""
        ...

    @abstractmethod
    def is_empty(self) -> bool:
        """Return True when no tracks have been imported yet."""
        ...

    @abstractmethod
    def stats(self) -> "LibraryStats":
        """Return a summary of the library."""
        ...

    @abstractmethod
    def override_sources(self, track_ids: Iterable[int]) -> Dict[int, Dict[str, str]]:
        """Return where each track's current overrides came from (CLEAN-13)."""
        ...

    @abstractmethod
    def clean_states(self, track_ids: Iterable[int]) -> Dict[int, "TrackCleanState"]:
        """Return what each track's row says about Clean, keyed by id (CLEAN-11)."""
        ...

    @abstractmethod
    def references_for(self, track_ids: Iterable[int]) -> "ReferenceSummary":
        """Return what Collections and Sets hold these tracks (DEC-011).

        Consulted before a refresh deletes anything. ORG-04 gave it Collections
        to find; Sets stay zero until Phase 10.
        """
        ...


class ITrackRepository(ABC):
    """Interface for library track persistence.

    Implementations own all SQL against the ``tracks`` table, including the
    DEC-002 identity lookups a Rekordbox refresh depends on.
    """

    @abstractmethod
    def add(self, track: "LibraryTrack") -> "LibraryTrack":
        """Insert a track and return it with its assigned id."""
        ...

    @abstractmethod
    def add_many(self, tracks: Iterable["LibraryTrack"]) -> int:
        """Insert many tracks in one transaction; returns the count inserted."""
        ...

    @abstractmethod
    def update(self, track: "LibraryTrack") -> "LibraryTrack":
        """Persist changes to an existing track."""
        ...

    @abstractmethod
    def delete(self, track_id: int) -> bool:
        """Delete a track by id; True if a row was removed."""
        ...

    @abstractmethod
    def delete_by_rekordbox_ids(self, rekordbox_track_ids: Iterable[str]) -> int:
        """Delete tracks by Rekordbox TrackID; returns the count deleted."""
        ...

    @abstractmethod
    def delete_many(self, track_ids: Iterable[int]) -> int:
        """Delete tracks by library id; returns the count deleted."""
        ...

    @abstractmethod
    def get(self, track_id: int) -> Optional["LibraryTrack"]:
        """Return a track by primary key, or None."""
        ...

    @abstractmethod
    def find_by_rekordbox_id(self, rekordbox_track_id: str) -> Optional["LibraryTrack"]:
        """Return the track with this Rekordbox TrackID, or None."""
        ...

    @abstractmethod
    def find_by_normalized_path(self, normalized: str) -> Optional["LibraryTrack"]:
        """Return a track whose normalized path matches, or None."""
        ...

    @abstractmethod
    def track_ids_by_normalized_path(
        self, normalized: Sequence[str]
    ) -> Dict[str, List[int]]:
        """The ids of the tracks holding each normalized path; a path none holds is left out."""
        ...

    @abstractmethod
    def find_by_path(self, file_path: str) -> Optional["LibraryTrack"]:
        """Return a track matching this path, normalizing it first."""
        ...

    @abstractmethod
    def resolve_identity(
        self, rekordbox_track_id: str, file_path: Optional[str]
    ) -> Optional["IdentityMatch"]:
        """Find the library track an incoming Rekordbox track refers to."""
        ...

    @abstractmethod
    def list_all(
        self, limit: Optional[int] = None, offset: int = 0
    ) -> List["LibraryTrack"]:
        """Return tracks ordered by artist then title."""
        ...

    @abstractmethod
    def search(
        self, query: str, limit: int = 50, offset: int = 0
    ) -> List["LibraryTrack"]:
        """Return tracks matching a case-insensitive substring query."""
        ...

    @abstractmethod
    def search_count(self, query: str) -> int:
        """Return how many tracks match a query, ignoring paging."""
        ...

    @abstractmethod
    def browse(
        self,
        query: Optional["BrowseQuery"] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List["LibraryTrack"]:
        """Return one scoped, ordered, paged window of the library (DEC-040)."""
        ...

    @abstractmethod
    def browse_ids(
        self,
        query: Optional["BrowseQuery"] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List[int]:
        """Return the ids of one window, in the same order as the rows."""
        ...

    @abstractmethod
    def browse_queue(
        self,
        query: Optional["BrowseQuery"] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> List["QueueTrack"]:
        """Return one window as playable queue entries, in the rows' order."""
        ...

    @abstractmethod
    def browse_count(self, query: Optional["BrowseQuery"] = None) -> int:
        """Return how many tracks a browse query matches, ignoring paging."""
        ...

    @abstractmethod
    def facet_values(
        self,
        query: Optional["BrowseQuery"] = None,
        field: str = "genre",
        limit: int = 0,
    ) -> "Facet":
        """Return the values a field takes in the current view (DEC-043)."""
        ...

    def key_file_counts(self, query: Optional["BrowseQuery"] = None) -> Dict[str, int]:
        """Return per Camelot code how many tracks show only the file's key (DEC-324)."""
        return {}

    @abstractmethod
    def facet_range(
        self, query: Optional["BrowseQuery"] = None, field: str = "bpm"
    ) -> "FacetRange":
        """Return the span of a numeric field in the current view."""
        ...

    @abstractmethod
    def facet_sum(
        self, query: Optional["BrowseQuery"] = None, field: str = "duration_seconds"
    ) -> "FacetSum":
        """Return the track count and the total of a numeric field in the view."""
        ...

    @abstractmethod
    def count(self) -> int:
        """Return the number of tracks in the library."""
        ...

    @abstractmethod
    def exists(self, rekordbox_track_id: str) -> bool:
        """Return True if a track with this Rekordbox TrackID is stored."""
        ...

    @abstractmethod
    def upsert_from_rekordbox(
        self, track: "LibraryTrack"
    ) -> Tuple["LibraryTrack", str, bool]:
        """Insert or update an incoming Rekordbox track, applying DEC-002."""
        ...

    @abstractmethod
    def upsert_many_from_rekordbox(
        self,
        tracks: Iterable["LibraryTrack"],
        batch_size: int = 1000,
        *,
        read_id: Optional[int] = None,
        baseline: bool = False,
    ) -> "BulkUpsertResult":
        """Insert or update a whole collection in one transaction (DEC-002).

        ``read_id`` names the ``library_reads`` row this read belongs to: given,
        the play counts that moved are stored under it (STATS-01, DEC-137); left
        out, no history is kept. ``baseline`` marks the first read of a library
        (DEC-168), which stores every known count, moved or not.
        """
        ...

    @abstractmethod
    def ids_by_rekordbox_id(self, rekordbox_track_ids: Iterable[str]) -> Dict[str, int]:
        """Map each stored Rekordbox TrackID to its library id (WAVE-04)."""
        ...

    @abstractmethod
    def key_notation_counts(self) -> Tuple[int, int]:
        """Return (Camelot keys, other keys) among the imported keys (CLEAN-05)."""
        ...

    @abstractmethod
    def clean_states(self, track_ids: Iterable[int]) -> Dict[int, "TrackCleanState"]:
        """Return what each track's row says about Clean, keyed by id (CLEAN-11)."""
        ...

    @abstractmethod
    def review_before(
        self, track_ids: Iterable[int]
    ) -> Dict[int, Tuple[Optional[str], Optional[str], Optional[str]]]:
        """Return each track's (key, key_source, genre) before its match, for the review."""
        ...

    @abstractmethod
    def review_rows(self, track_ids: Iterable[int]) -> List[Dict[str, Any]]:
        """Return an exported review row per track, in the order given (CLEAN-11)."""
        ...

    @abstractmethod
    def get_many(self, track_ids: Iterable[int]) -> List["LibraryTrack"]:
        """Return the tracks these ids name, once each, in the order given (CLEAN-12)."""
        ...

    @abstractmethod
    def iter_export_values(
        self, batch_size: int = 2000
    ) -> Iterator["ExportTrackValues"]:
        """Stream every track's imported and CuePoint values, in id order (EXPORT-04).

        ``batch_size`` is how many rows are materialized at a time, and the
        number here exists only so the method can be called without one. The
        repository's ``EXPORT_VALUES_BATCH_SIZE`` is the real default; the two
        differing would cost a read nothing, which is why it is spelled twice
        where a vocabulary would not be.
        """
        ...


class ITrackCreditRepository(ABC):
    """Interface for the library's name index (DISCOVER-03, DEC-094).

    Reads a track's credits and which rule version built the index, and
    rebuilds the credits and label keys a chunk of tracks at a time. Writing
    them when a track is written is ``ITrackRepository``'s and
    ``ITrackMetadataRepository``'s job, inside their own transactions.
    """

    @abstractmethod
    def credits(self, track_id: int) -> List["TrackCredit"]:
        """One track's credits, artists first, each role in credit order."""
        ...

    @abstractmethod
    def built(self) -> List["DerivedIndex"]:
        """The name indexes that have been built, and by which version."""
        ...

    @abstractmethod
    def is_current(self, version: int) -> bool:
        """True when every name index was built by exactly this rule version."""
        ...

    @abstractmethod
    def library_artists(self) -> List[Tuple[str, str]]:
        """Every credited name in the library as ``(key, name)``, by key."""
        ...

    @abstractmethod
    def library_labels(self) -> List[Tuple[str, str]]:
        """Every effective label in the library as ``(key, name)``, by key."""
        ...

    @abstractmethod
    def artist_ids_by_key(self) -> Dict[int, str]:
        """Each Beatport artist id resolution has linked to a library artist key."""
        ...

    @abstractmethod
    def label_ids_by_key(self) -> Dict[str, int]:
        """The Beatport label id resolution has linked to each library label key."""
        ...

    @abstractmethod
    def artist_links(self, key: str) -> List[Tuple[int, str, int]]:
        """The Beatport artist ids a library name is linked to (DISCOVER-07)."""
        ...

    @abstractmethod
    def label_links(self, key: str) -> List[Tuple[int, Optional[str], int]]:
        """The Beatport labels a library label's resolved tracks are on."""
        ...

    @abstractmethod
    def linked_names(self, kind: str, beatport_id: int) -> List[Tuple[str, str, int]]:
        """The library names whose unresolved tracks a Beatport id takes."""
        ...

    @abstractmethod
    def track_identity(self, track_id: int) -> Tuple[Dict[str, int], Optional[int]]:
        """One resolved track's Beatport artist ids by name key, and its label id."""
        ...

    @abstractmethod
    def library_name(self, kind: str, key: str) -> Optional[str]:
        """How the library spells a name, or None when no track carries it."""
        ...

    @abstractmethod
    def unresolved_owned(self, kind: str, key: str) -> int:
        """How many of a name's tracks a resolve job could still identify."""
        ...

    @abstractmethod
    def follow_candidates(self, kind: str, limit: int) -> List[Tuple[int, str, int]]:
        """Library names linked to exactly one Beatport id, as (id, name, tracks).

        Followed ones are included; the caller marks them.
        """
        ...

    @abstractmethod
    def follow_counts(self, kind: str, ids: Iterable[int]) -> Dict[int, int]:
        """Library tracks by each id a library name is linked to alone."""
        ...

    @abstractmethod
    def track_count(self) -> int:
        """How many tracks a rebuild will read."""
        ...

    @abstractmethod
    def rebuild_chunk(self, after_id: int, limit: int) -> Tuple[int, int]:
        """Rebuild the next ``limit`` tracks after ``after_id`` in one transaction."""
        ...

    @abstractmethod
    def mark_built(self, version: int, built_at: str) -> None:
        """Record that every name index is now built by rule ``version``."""
        ...


class ICreditIndexService(ABC):
    """Interface for keeping the library's name index current (DISCOVER-03)."""

    @abstractmethod
    def is_current(self) -> bool:
        """True when the index was built by the running rule version."""
        ...

    @abstractmethod
    def rebuild(
        self,
        *,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "CreditIndexResult":
        """Rebuild every track's credits and label keys, a chunk at a time."""
        ...


class IBeatportCatalogRepository(ABC):
    """Interface for the Beatport catalog cache and the library's identity on it.

    Owns the SQL for ``beatport_tracks`` and ``beatport_track_artists``
    (DISCOVER-02), and reads migration 0023's two views: what the library owns
    (DEC-092) and who Beatport says its tracks are by (DEC-095).
    """

    @abstractmethod
    def upsert_tracks(self, tracks: Sequence["CatalogTrack"], fetched_at: str) -> int:
        """Store catalog tracks and their credits, replacing what was read before."""
        ...

    @abstractmethod
    def release_cover(self, track_id: int) -> Optional[Tuple[Optional[str], bool]]:
        """``(cover URL, whether Beatport was asked)`` of a cached track, or None."""
        ...

    @abstractmethod
    def set_release_cover(self, track_id: int, url: Optional[str]) -> None:
        """Keep what Beatport answered for a track's cover (a miss counts as asked)."""
        ...

    @abstractmethod
    def entity_art(
        self, keys: Iterable[Tuple[str, int]]
    ) -> Dict[Tuple[str, int], "EntityArt"]:
        """The kept pictures of artists and labels, keyed by ``(kind, id)``.

        A key with no row was not asked yet.
        """
        ...

    @abstractmethod
    def set_entity_art(
        self, kind: str, beatport_id: int, image_url: Optional[str], read_at: str
    ) -> None:
        """Keep what Beatport answered for an artist's or label's picture.

        A picture always overwrites; None never erases a known picture.
        """
        ...

    @abstractmethod
    def get_tracks(self, ids: Iterable[int]) -> Dict[int, "CachedBeatportTrack"]:
        """The cached tracks among ``ids``, keyed by Beatport track id."""
        ...

    @abstractmethod
    def credits(self, beatport_track_id: int) -> List["CachedBeatportCredit"]:
        """One cached track's credits, artists first, each role in order."""
        ...

    @abstractmethod
    def owned_among(self, ids: Iterable[int]) -> Set[int]:
        """Which of ``ids`` the library owns (DEC-092)."""
        ...

    @abstractmethod
    def resolve_plan(self, stale_before: str) -> Tuple[List[int], int]:
        """Owned Beatport ids to read, and how many owned ids there are in all."""
        ...

    @abstractmethod
    def resolve_counts(self, stale_before: str) -> Tuple[int, int]:
        """``(to_read, owned)``: the plan's two numbers, counted in one read."""
        ...

    @abstractmethod
    def library_credits(
        self, track_ids: Iterable[int]
    ) -> Dict[int, List["LibraryBeatportCredit"]]:
        """The Beatport artists and label of each resolved library track."""
        ...

    @abstractmethod
    def store_listing(
        self, listing: "BeatportListing", tracks: Sequence["CatalogTrack"]
    ) -> int:
        """Store an artist's or label's recent tracks and when they were read."""
        ...

    @abstractmethod
    def listing(self, kind: str, beatport_id: int) -> Optional["BeatportListing"]:
        """When an artist's or label's recent tracks were last read, or None."""
        ...

    @abstractmethod
    def entity_name(self, kind: str, beatport_id: int) -> Optional[str]:
        """How Beatport spells an artist or label the cache has seen, or None."""
        ...

    @abstractmethod
    def entity_tracks(
        self,
        kind: str,
        beatport_id: int,
        since: str,
        until: str,
        owned: str = "all",
        offset: int = 0,
        limit: int = 100,
    ) -> "EntityTracksPage":
        """A window of an artist's or label's cached tracks released in a window."""
        ...

    @abstractmethod
    def followed_tracks(
        self,
        sources: Sequence[Tuple[str, int, str]],
        until: str,
        owned: str = "all",
        offset: int = 0,
        limit: int = 100,
        *,
        new_after: Optional[Sequence[str]] = None,
    ) -> "FollowedTracks":
        """Cached tracks of several artists and labels, each track once.

        With ``new_after`` (one date per source) seen tracks are read too and
        the answer says which are new.
        """
        ...


class IDiscoveryRepository(ABC):
    """Interface for discovery runs and the name-lookup cache (DISCOVER-05, DEC-091)."""

    @abstractmethod
    def start_run(self, run: "DiscoveryRun") -> "DiscoveryRun":
        """Store a run as it starts, and return it with its id."""
        ...

    @abstractmethod
    def record_found(
        self,
        run_id: int,
        tracks: Sequence["CatalogTrack"],
        sources: Sequence["DiscoveryRunSource"],
        fetched_at: str,
        counts: Mapping[str, int],
        groups: Sequence["DiscoveryRunGroup"] = (),
    ) -> int:
        """Store what one chart or label gave a run; how many tracks were new."""
        ...

    @abstractmethod
    def update_counts(self, run_id: int, counts: Mapping[str, int]) -> None:
        """Set some of a running run's counts."""
        ...

    @abstractmethod
    def finish_run(
        self,
        run_id: int,
        outcome: str,
        finished_at: str,
        error: Optional[str] = None,
        error_class: Optional[str] = None,
    ) -> "DiscoveryRun":
        """Record how a running run ended."""
        ...

    @abstractmethod
    def save_progress(
        self, run_id: int, progress: Mapping[str, Sequence[object]]
    ) -> None:
        """Record what a running run has fully read, for a later continue."""
        ...

    @abstractmethod
    def reopen_run(self, run_id: int, job_id: Optional[str] = None) -> "DiscoveryRun":
        """Mark a failed or cancelled run as running again."""
        ...

    @abstractmethod
    def close_interrupted(self, finished_at: str, error: str) -> List[int]:
        """Fail every run still marked running; the ids closed."""
        ...

    @abstractmethod
    def get_run(self, run_id: int) -> Optional["DiscoveryRun"]:
        """One run, or None."""
        ...

    @abstractmethod
    def list_runs(self, limit: int = 50, offset: int = 0) -> List["DiscoveryRun"]:
        """Runs, newest first."""
        ...

    @abstractmethod
    def count_runs(self) -> int:
        """How many runs are kept."""
        ...

    @abstractmethod
    def run_track_ids(
        self,
        run_id: int,
        owned: str = "hide",
        sort: str = "position",
        descending: bool = False,
    ) -> List[int]:
        """Every track id a run's list shows, in its order."""
        ...

    @abstractmethod
    def delete_run(self, run_id: int) -> bool:
        """Delete an ended run with what it found; True when it existed."""
        ...

    @abstractmethod
    def run_tracks(
        self,
        run_id: int,
        owned: str = "hide",
        sort: str = "position",
        descending: bool = False,
        offset: int = 0,
        limit: int = 100,
        groups: Optional[Sequence[Tuple[str, str]]] = None,
    ) -> "RunTracksPage":
        """A window of a run's tracks, with ownership as it is now."""
        ...

    @abstractmethod
    def run_groups(self, run_id: int) -> List["GroupCard"]:
        """The cards a run's results are grouped into, with counts as they are now."""
        ...

    @abstractmethod
    def group_track_ids(
        self,
        run_id: int,
        groups: Sequence[Tuple[str, str]],
        owned: str = "all",
    ) -> List[int]:
        """The distinct track ids of some cards, in first-seen order."""
        ...

    @abstractmethod
    def group_selection(
        self, run_id: int, groups: Sequence[Tuple[str, str]]
    ) -> "GroupSelection":
        """How many distinct tracks some cards hold, and how many are owned."""
        ...

    @abstractmethod
    def group_art(self, run_id: int, kind: str, key: str) -> Optional[str]:
        """The image URL Beatport named for a card, or None."""
        ...

    @abstractmethod
    def group_ref(
        self, run_id: int, kind: str, key: str
    ) -> Optional["DiscoveryRunGroup"]:
        """One stored card, or None."""
        ...

    @abstractmethod
    def set_group_art(self, run_id: int, kind: str, key: str, art_url: str) -> None:
        """Keep the picture Beatport named for a card."""
        ...

    @abstractmethod
    def mark_group_art_read(self, run_id: int, kind: str, key: str) -> None:
        """Remember that a card's picture was asked for and none was named."""
        ...

    @abstractmethod
    def groups_art_read(self, run_id: int) -> Set[Tuple[str, str]]:
        """The cards of a run, as ``(kind, key)``, whose picture was asked for."""
        ...

    @abstractmethod
    def run_sources(self, run_id: int) -> List["DiscoveryRunSource"]:
        """Every reason a run found each track."""
        ...

    @abstractmethod
    def tracks_in_run(self, run_id: int, ids: Iterable[int]) -> Set[int]:
        """Which of ``ids`` a run found."""
        ...

    @abstractmethod
    def lookups(
        self, kind: str, keys: Iterable[str]
    ) -> Dict[str, "BeatportNameLookup"]:
        """The cached name searches among ``keys``, by key."""
        ...

    @abstractmethod
    def save_lookup(self, lookup: "BeatportNameLookup") -> None:
        """Store what a name search answered."""
        ...


class IDiscoveryService(ABC):
    """Interface for discovery over the library, kept as runs (DISCOVER-05)."""

    @abstractmethod
    def require_token(self) -> None:
        """Refuse, as ``no_token``, when no Beatport token is configured."""
        ...

    @abstractmethod
    def request(
        self,
        genre_ids: Optional[Iterable[int]] = None,
        charts_from: Optional[date] = None,
        charts_to: Optional[date] = None,
        new_releases_days: Optional[int] = None,
        artists: Optional[Iterable[str]] = None,
        labels: Optional[Iterable[str]] = None,
        include_user_charts: bool = False,
        releases_from: Optional[date] = None,
        releases_to: Optional[date] = None,
    ) -> "DiscoveryRequest":
        """A run's request, with the defaults filled in; ValueError if unusable."""
        ...

    @abstractmethod
    def run(
        self,
        request: "DiscoveryRequest",
        *,
        job_id: Optional[str] = None,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "DiscoveryRun":
        """Run discovery and return the run as it ended."""
        ...

    @abstractmethod
    def check_continuable(self, run_id: int) -> "DiscoveryRun":
        """The run, if it stopped partway and can continue; else LookupError/ValueError."""
        ...

    @abstractmethod
    def continue_run(
        self,
        run_id: int,
        *,
        job_id: Optional[str] = None,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "DiscoveryRun":
        """Pick a stopped run up where it stopped; the run as it ended."""
        ...

    @abstractmethod
    def close_interrupted(self) -> List[int]:
        """End every run a crash left open; the ids closed."""
        ...

    @abstractmethod
    def list_runs(self, limit: int = 50, offset: int = 0) -> List["DiscoveryRun"]:
        """Runs, newest first."""
        ...

    @abstractmethod
    def count_runs(self) -> int:
        """How many runs are kept."""
        ...

    @abstractmethod
    def get_run(self, run_id: int) -> Optional["DiscoveryRun"]:
        """One run, or None."""
        ...

    @abstractmethod
    def run_tracks(
        self,
        run_id: int,
        owned: str = "hide",
        sort: str = "position",
        descending: bool = False,
        offset: int = 0,
        limit: int = 100,
    ) -> "RunTracksPage":
        """A window of a run's tracks, owned hidden by default."""
        ...

    @abstractmethod
    def visible_track_ids(
        self,
        run_id: int,
        owned: str = "hide",
        sort: str = "position",
        descending: bool = False,
    ) -> List[int]:
        """Every Beatport track id a run's list shows, in its order."""
        ...

    @abstractmethod
    def delete_run(self, run_id: int) -> bool:
        """Delete an ended run; True when it existed."""
        ...

    @abstractmethod
    def run_groups(self, run_id: int) -> List["GroupCard"]:
        """The cards a run's results are grouped into; none for an older run."""
        ...

    @abstractmethod
    def group_tracks(
        self,
        run_id: int,
        groups: Sequence[Tuple[str, str]],
        owned: str = "hide",
        sort: str = "position",
        descending: bool = False,
        offset: int = 0,
        limit: int = 100,
    ) -> "RunTracksPage":
        """A window of the tracks of some cards, merged."""
        ...

    @abstractmethod
    def group_selection(
        self, run_id: int, groups: Sequence[Tuple[str, str]]
    ) -> "GroupSelection":
        """How many distinct tracks some ticked cards hold, and how many are owned."""
        ...

    @abstractmethod
    def group_track_ids(
        self,
        run_id: int,
        groups: Sequence[Tuple[str, str]],
        owned: str = "all",
    ) -> List[int]:
        """Every distinct Beatport track id of some cards, in first-seen order."""
        ...

    @abstractmethod
    def run_notes(self, run_id: int) -> List[str]:
        """What a run left out on purpose, in words."""
        ...

    @abstractmethod
    def group_art_url(self, run_id: int, kind: str, key: str) -> Optional[str]:
        """The picture Beatport named for a card (for the thumbnailer only)."""
        ...

    @abstractmethod
    def track_art_url(self, run_id: int, track_id: int) -> Optional[str]:
        """The release cover Beatport named for a track a run found (thumbnailer only)."""
        ...

    @abstractmethod
    def entity_art_url(self, kind: str, beatport_id: int) -> Optional[str]:
        """The picture of a Beatport artist or label, asked for once (thumbnailer only)."""
        ...

    @abstractmethod
    def cached_track_art_url(self, track_id: int) -> Optional[str]:
        """The release cover of any cached Beatport track (thumbnailer only)."""
        ...


class IDiscoverListRepository(ABC):
    """Interface for saved artist and label lists (migration 0029)."""

    @abstractmethod
    def all(self, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        """Every list with its members, or one kind's."""
        ...

    @abstractmethod
    def get(self, list_id: int) -> Optional[Dict[str, Any]]:
        """One list with its members, or None."""
        ...

    @abstractmethod
    def create(self, kind: Any, name: Any, members: Any = ()) -> Dict[str, Any]:
        """Save a new list."""
        ...

    @abstractmethod
    def update(
        self,
        list_id: int,
        name: Optional[Any] = None,
        members: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """Rename and/or replace the members; None when there is no such list."""
        ...

    @abstractmethod
    def delete(self, list_id: int) -> bool:
        """Delete a list; False when there was none."""
        ...


class IWantlistRepository(ABC):
    """Interface for the wantlist's rows (DISCOVER-06, DEC-093)."""

    @abstractmethod
    def entries(self, ids: Sequence[int]) -> Dict[int, "WantlistEntry"]:
        """The entries among ``ids``, keyed by Beatport track id."""
        ...

    @abstractmethod
    def get(self, beatport_track_id: int) -> Optional["WantlistEntry"]:
        """One entry, or None."""
        ...

    @abstractmethod
    def page(
        self,
        owned: str = "all",
        bought: str = "all",
        sort: str = "added_at",
        descending: bool = True,
        offset: int = 0,
        limit: int = 100,
    ) -> "WantlistPage":
        """A window of the list, with ownership as it is now."""
        ...

    @abstractmethod
    def add(
        self,
        entries: Sequence["WantlistEntry"],
        tracks: Sequence["CatalogTrack"] = (),
        fetched_at: Optional[str] = None,
    ) -> List[int]:
        """Add entries, storing catalog rows first; the ids added."""
        ...

    @abstractmethod
    def remove(self, ids: Sequence[int]) -> List[int]:
        """Remove entries; the ids that were on the list."""
        ...

    @abstractmethod
    def set_note(self, beatport_track_id: int, note: Optional[str]) -> bool:
        """Set or clear a note; False when there is no such entry."""
        ...

    @abstractmethod
    def set_bought(self, ids: Sequence[int], bought_at: Optional[str]) -> List[int]:
        """Mark or unmark entries bought; the ids whose mark changed."""
        ...


class IWantlistService(ABC):
    """Interface for the wantlist (DISCOVER-06, DEC-093)."""

    @abstractmethod
    def add(
        self, track_ids: Sequence[int], *, run_id: Optional[int] = None
    ) -> "WantlistChange":
        """Add Beatport tracks, reading any the catalog lacks."""
        ...

    @abstractmethod
    def remove(self, track_ids: Sequence[int]) -> "WantlistChange":
        """Remove entries."""
        ...

    @abstractmethod
    def set_note(self, track_id: int, note: Optional[str]) -> "WantlistChange":
        """Set an entry's note, or clear it with None or blank text."""
        ...

    @abstractmethod
    def set_bought(self, track_ids: Sequence[int], bought: bool) -> "WantlistChange":
        """Mark entries bought, or unmark them."""
        ...

    @abstractmethod
    def get(self, track_id: int) -> Optional["WantlistEntry"]:
        """One entry, or None."""
        ...

    @abstractmethod
    def page(
        self,
        owned: str = "all",
        bought: str = "all",
        sort: str = "added_at",
        descending: bool = True,
        offset: int = 0,
        limit: int = 100,
    ) -> "WantlistPage":
        """A window of the list, with ownership as it is now."""
        ...


class IBeatportPlaylistService(ABC):
    """Interface for pushing tracks to a Beatport playlist (DISCOVER-06, DEC-099)."""

    @abstractmethod
    def require_token(self) -> None:
        """Refuse, as ``no_token``, when no Beatport token is configured."""
        ...

    @abstractmethod
    def default_name(self) -> str:
        """The name a push given none would take today."""
        ...

    @abstractmethod
    def plan(
        self,
        track_ids: Sequence[int],
        name: Optional[str] = None,
        include_owned: bool = False,
        playlist_id: Optional[str] = None,
    ) -> "PlaylistPush":
        """What a push will do; ValueError when it could do nothing."""
        ...

    @abstractmethod
    def my_playlists(self) -> List[Dict[str, str]]:
        """The user's own Beatport playlists, as ``{"id", "name"}``."""
        ...

    @abstractmethod
    def push(
        self,
        plan: "PlaylistPush",
        *,
        on_progress: Optional[Callable[[str, int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "BeatportPlaylistResult":
        """Create the playlist and add the tracks; what happened."""
        ...


class IEntityPageService(ABC):
    """Interface for Artist and Label pages' data (DISCOVER-07, DEC-094, DEC-095)."""

    @abstractmethod
    def reference(self, kind: str, token: str) -> "EntityRef":
        """Read a ``bp:<id>`` or ``name:<key>`` reference, the key folded."""
        ...

    @abstractmethod
    def resolve(self, kind: str, token: str) -> "EntityResolution":
        """What a reference names, following a name to the id it is linked to."""
        ...

    @abstractmethod
    def page(self, kind: str, token: str) -> "EntityPage":
        """A reference resolved, with its library half's header facts."""
        ...

    @abstractmethod
    def beatport(
        self,
        kind: str,
        token: str,
        *,
        refresh: bool = False,
        owned: str = "all",
        offset: int = 0,
        limit: int = 100,
        listing_only: bool = False,
    ) -> "EntityBeatportHalf":
        """A page's recent Beatport tracks, or the state that stands in for them."""
        ...

    @abstractmethod
    def search(self, query: str, limit: int = 20) -> Dict[str, Any]:
        """Beatport artists and labels by name: ``{state, message, results}``."""
        ...


class IFollowRepository(ABC):
    """Interface for the followed artists and labels (migrations 0034, 0036)."""

    @abstractmethod
    def list(self) -> List["Follow"]:
        """Every follow, artists first, each by name."""
        ...

    @abstractmethod
    def get(self, kind: str, beatport_id: int) -> Optional["Follow"]:
        """One follow, or None."""
        ...

    @abstractmethod
    def add(self, follow: "Follow") -> bool:
        """Follow; True when new, False when it already was."""
        ...

    @abstractmethod
    def remove(self, kind: str, beatport_id: int) -> bool:
        """Unfollow; True when it was followed."""
        ...

    @abstractmethod
    def mark_seen(
        self,
        seen_through: str,
        kind: Optional[str] = None,
        beatport_id: Optional[int] = None,
        *,
        until: Optional[str] = None,
    ) -> List["Follow"]:
        """Move seen_through forward and record the track ids seen, for one follow or all.

        Returns the follows the mark changed: ``seen_through`` moved or the
        stored ids changed.
        """
        ...


class IFollowService(ABC):
    """Interface for following Beatport artists and labels (Discover)."""

    @abstractmethod
    def follows(
        self, since: Optional[str] = None, until: Optional[str] = None
    ) -> Dict[str, Any]:
        """Every follow with its new-track count (and a period's), from the cache only."""
        ...

    @abstractmethod
    def search(self, query: str, limit: int = 20) -> Dict[str, Any]:
        """Beatport artists and labels by name, to follow."""
        ...

    @abstractmethod
    def suggestions(self, limit: int = 20) -> Dict[str, Any]:
        """Library artists and labels worth following, by owned track count."""
        ...

    @abstractmethod
    def feed(
        self,
        kind: Optional[str] = None,
        beatport_id: Optional[int] = None,
        owned: str = "hide",
        offset: int = 0,
        limit: int = 100,
        since: Optional[str] = None,
        until: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cached tracks released since each follow was last seen (or in a period), newest first."""
        ...

    @abstractmethod
    def add(self, kind: str, beatport_id: int, name: str) -> Dict[str, Any]:
        """Follow an artist or label."""
        ...

    @abstractmethod
    def remove(self, kind: str, beatport_id: int) -> Dict[str, Any]:
        """Unfollow an artist or label."""
        ...

    @abstractmethod
    def mark_seen(
        self, kind: Optional[str] = None, beatport_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Mark one follow's, or every follow's, new tracks as seen."""
        ...

    @abstractmethod
    def is_followed(self, kind: str, beatport_id: int) -> bool:
        """Whether an artist or label is followed."""
        ...

    @abstractmethod
    def check(
        self,
        refresh: bool = False,
        *,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """Read each follow's releases from Beatport where the cache is stale."""
        ...


class ISimilarityRepository(ABC):
    """Interface for Similar Tracks' reads (DISCOVER-08, DEC-096)."""

    @abstractmethod
    def seed(self, track_id: int) -> Optional["TraitRow"]:
        """A track's effective values, or None when there is no such track."""
        ...

    @abstractmethod
    def check_scope(self, scope: "BrowseQuery") -> "BrowseQuery":
        """A scope validated, with its tag and Collection references checked."""
        ...

    @abstractmethod
    def candidates(
        self,
        scope: "BrowseQuery",
        *,
        tempo_ranges: Sequence[Tuple[float, float]] = (),
        genres: Sequence[str] = (),
        labels: Sequence[str] = (),
        keys: Sequence[str] = (),
        artist_keys: Sequence[str] = (),
        credits_among: Sequence[str] = (),
        exclude: Sequence[int] = (),
    ) -> Iterator["TraitRow"]:
        """The tracks in a scope meeting any criterion given, less ``exclude``."""
        ...

    @abstractmethod
    def spellings(self, field: str) -> List[str]:
        """Every effective value ``genre``, ``label`` or ``key`` takes, once."""
        ...

    @abstractmethod
    def duplicates_of(self, track_id: int) -> Set[int]:
        """Every other track in a duplicate group shown with this one."""
        ...


class ISimilarityService(ABC):
    """Interface for Similar Tracks (DISCOVER-08, DEC-096)."""

    @abstractmethod
    def similar(
        self,
        track_id: int,
        *,
        scope: Optional["BrowseQuery"] = None,
        limit: int = 50,
    ) -> "SimilarTracks":
        """A seed's suggestions, best first, each with its reasons."""
        ...


class IBeatportResolveService(ABC):
    """Interface for resolving accepted matches into Beatport identities (DISCOVER-04)."""

    @abstractmethod
    def require_token(self) -> None:
        """Refuse, as ``no_token``, when no Beatport token is configured."""
        ...

    @abstractmethod
    def plan(self) -> "ResolvePlan":
        """What a resolve started now would read; asks Beatport nothing."""
        ...

    @abstractmethod
    def resolve(
        self,
        *,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "BeatportResolveResult":
        """Read every owned Beatport track the cache lacks or holds stale."""
        ...


class ITrackMetadataRepository(ABC):
    """Interface for CuePoint's own per-track metadata (DEC-057).

    Deliberately separate from :class:`ITrackRepository`. That one owns what
    Rekordbox wrote and rewrites every column of it on a refresh; this one owns
    what the user wrote, and nothing on either side can reach the other's
    columns. The separation is the mechanism behind "a refresh can never
    overwrite your rating", which is why it is two interfaces and not one with
    more methods.
    """

    @abstractmethod
    def get(self, track_id: int) -> Optional["TrackMetadata"]:
        """Return one track's metadata, or None when it has none."""
        ...

    @abstractmethod
    def get_many(self, track_ids: Iterable[int]) -> Dict[int, "TrackMetadata"]:
        """Return metadata for the tracks that have any, keyed by track id."""
        ...

    @abstractmethod
    def count(self) -> int:
        """Return how many tracks have any CuePoint metadata."""
        ...

    @abstractmethod
    def override_sources(self, track_ids: Iterable[int]) -> Dict[int, Dict[str, str]]:
        """Return where each track's overrides came from, per override column."""
        ...

    @abstractmethod
    def set_rating(self, track_id: int, rating: Optional[int]) -> "TrackMetadata":
        """Set or clear the CuePoint rating (None clears; 0 is a rating)."""
        ...

    @abstractmethod
    def set_favorite(self, track_id: int, favorite: bool) -> "TrackMetadata":
        """Set the favorite flag."""
        ...

    @abstractmethod
    def set_notes(self, track_id: int, notes: Optional[str]) -> "TrackMetadata":
        """Set or clear the note."""
        ...

    @abstractmethod
    def clear(self, track_id: int) -> bool:
        """Delete everything CuePoint knows about a track."""
        ...

    @abstractmethod
    def set_override(self, track_id: int, field: str, value: Any) -> "TrackMetadata":
        """Set or clear one override column (DEC-068)."""
        ...


class IAuthoredDataRepository(ABC):
    """Interface for which tracks carry work a user did (DEC-011, CLEAN-05).

    Ratings, notes and favorites, tags, a user's match decisions and overrides:
    what a refresh deleting those tracks would take with it, and nothing could
    recompute.
    """

    @abstractmethod
    def tracks_carrying(self, track_ids: Iterable[int]) -> "AuthoredTracks":
        """Return which of the tracks carry each kind of user work."""
        ...


class IMatchRepository(ABC):
    """Interface for stored match attempts and each track's match state (DEC-066).

    Every attempt is kept with every candidate it scored, and reading them back
    never reaches Beatport. A re-match adds an attempt; nothing here updates or
    deletes one — attempts leave only when their track does.
    """

    @abstractmethod
    def add_attempt(
        self,
        track_id: int,
        job_id: Optional[str],
        result: TrackResult,
        track: Track,
        started_at: Optional[str] = None,
        finished_at: Optional[str] = None,
        matcher_version: Optional[str] = None,
    ) -> "MatchAttempt":
        """Store one matcher result as an attempt with all its candidates."""
        ...

    @abstractmethod
    def get_attempt(self, attempt_id: int) -> Optional["MatchAttempt"]:
        """Return one attempt, or None."""
        ...

    @abstractmethod
    def attempts_for(self, track_id: int) -> List["MatchAttempt"]:
        """Return a track's attempts, most recently stored first."""
        ...

    @abstractmethod
    def latest_attempt(self, track_id: int) -> Optional["MatchAttempt"]:
        """Return a track's most recently stored attempt, or None."""
        ...

    @abstractmethod
    def add_hand_search(
        self, track_id: int, result: "TrackResult", track: "Track"
    ) -> "MatchAttempt":
        """Store a search the person made by hand, and propose its best result, in one transaction.

        Never accepts: a track with no state, or none but no_match, waits for
        review on the best result the guards passed; any other state is left as it is.
        """
        ...

    @abstractmethod
    def latest_attempts(self, track_ids: Iterable[int]) -> Dict[int, "MatchAttempt"]:
        """Return each track's most recent attempt, keyed by track id: one query per chunk."""
        ...

    @abstractmethod
    def candidates_for(self, attempt_id: int) -> List["MatchCandidate"]:
        """Return an attempt's candidates in the order they were scored."""
        ...

    @abstractmethod
    def get_candidate(self, candidate_id: int) -> Optional["MatchCandidate"]:
        """Return one candidate, or None."""
        ...

    def get_candidates(
        self, candidate_ids: Iterable[int]
    ) -> Dict[int, "MatchCandidate"]:
        """Return the candidates that exist, keyed by id. Repositories read in bulk."""
        found: Dict[int, "MatchCandidate"] = {}
        for candidate_id in candidate_ids:
            candidate = self.get_candidate(candidate_id)
            if candidate is not None:
                found[int(candidate_id)] = candidate
        return found

    @abstractmethod
    def winner_of(self, attempt_id: int) -> Optional["MatchCandidate"]:
        """Return the candidate an attempt chose, or None."""
        ...

    @abstractmethod
    def get_match(self, track_id: int) -> Optional["TrackMatch"]:
        """Return a track's match state, or None when it was never matched."""
        ...

    @abstractmethod
    def get_matches(self, track_ids: Iterable[int]) -> Dict[int, "TrackMatch"]:
        """Return the states of the tracks that have one, keyed by track id."""
        ...

    @abstractmethod
    def set_match(self, match: "TrackMatch") -> "TrackMatch":
        """Write a track's match state, refusing evidence that is not its own."""
        ...

    @abstractmethod
    def delete_match(self, track_id: int) -> bool:
        """Remove a track's state, keeping every attempt; True if one was there."""
        ...

    @abstractmethod
    def latest_answered_attempt(self, track_id: int) -> Optional["MatchAttempt"]:
        """Return a track's newest attempt that matched or judged a candidate."""
        ...

    @abstractmethod
    def has_candidates(self, attempt_id: int) -> bool:
        """True when an attempt scored at least one candidate."""
        ...


class IMatchStateService(ABC):
    """Interface for each track's match state and a user's decisions (DEC-067).

    The state rule decides automatically as attempts are stored; a user's
    accept or reject is never changed by it, only flagged when a newer attempt
    disagrees. Deciding applies nothing (DEC-004).
    """

    @abstractmethod
    def apply_attempt(self, attempt: "MatchAttempt") -> Optional["TrackMatch"]:
        """Bring a track's state up to date with an attempt just stored."""
        ...

    @abstractmethod
    def accept(
        self, track_id: int, candidate_id: int, batch_id: Optional[str] = None
    ) -> "TrackMatch":
        """Accept any candidate of any of the track's attempts."""
        ...

    @abstractmethod
    def reject(self, track_id: int, batch_id: Optional[str] = None) -> "TrackMatch":
        """Say that no candidate is this track."""
        ...

    @abstractmethod
    def clear_decision(
        self, track_id: int, batch_id: Optional[str] = None
    ) -> Optional["TrackMatch"]:
        """Return a track to what its latest answered attempt says."""
        ...

    @abstractmethod
    def accept_proposed(self, track_id: int, batch_id: Optional[str] = None) -> bool:
        """Accept the proposed candidate unless a user decided; True if changed."""
        ...

    @abstractmethod
    def reject_proposed(self, track_id: int, batch_id: Optional[str] = None) -> bool:
        """Reject the proposal unless a user decided; True if changed."""
        ...

    @abstractmethod
    def decide_many(
        self,
        accept: Sequence[Tuple[int, int]],
        reject: Sequence[int],
        batch_id: Optional[str] = None,
    ) -> int:
        """Accept ``(track, candidate)`` pairs and reject tracks as one transaction."""
        ...

    @abstractmethod
    def restore_decision(
        self,
        track_id: int,
        recorded: Optional[Dict[str, Any]],
        batch_id: Optional[str] = None,
    ) -> Optional["TrackMatch"]:
        """Put back a recorded user decision, or re-derive an automatic state."""
        ...


class IMatchJobRepository(ABC):
    """Interface for a match job's plan and its progress (DEC-065).

    The plan is written once and flagged track by track, so resuming an
    interrupted job is a query. Nothing here reaches Beatport or stores an
    attempt; that is :class:`IMatchRepository`'s.
    """

    @abstractmethod
    def existing(self, track_ids: Iterable[int]) -> List[int]:
        """Return the ids that are library tracks, once each, in order."""
        ...

    @abstractmethod
    def playlist_order(self, playlist_ids: Sequence[int]) -> List[int]:
        """Return these playlists' tracks, playlist by playlist, once each."""
        ...

    @abstractmethod
    def settled(self, track_ids: Iterable[int]) -> Set[int]:
        """Return the tracks a match that is not a re-match leaves out."""
        ...

    @abstractmethod
    def create(
        self,
        job_id: str,
        track_ids: Sequence[int],
        *,
        rematch: bool,
        selected: int,
        created_at: str,
        label: Optional[str] = None,
    ) -> "MatchPlan":
        """Write a job's plan and one waiting row per track, in one transaction."""
        ...

    @abstractmethod
    def take_over(self, from_job_id: str, job_id: str, created_at: str) -> "MatchPlan":
        """Move an interrupted job's waiting tracks to the job resuming it."""
        ...

    @abstractmethod
    def mark_done(self, job_id: str, position: int) -> None:
        """Flag one waiting track finished, refusing one that is not waiting."""
        ...

    @abstractmethod
    def mark_waiting(self, job_id: str, positions: Iterable[int]) -> int:
        """Put finished tracks back in the queue; returns how many moved."""
        ...

    @abstractmethod
    def get(self, job_id: str) -> Optional["MatchPlan"]:
        """Return a job's plan, or None."""
        ...

    @abstractmethod
    def waiting(self, job_id: str) -> List["MatchJobTrack"]:
        """Return a job's tracks not yet done, in plan order."""
        ...

    @abstractmethod
    def progress(self, job_id: str) -> Tuple[int, int]:
        """Return (tracks in the plan, tracks done)."""
        ...

    @abstractmethod
    def resumable(self) -> List["ResumableMatch"]:
        """Return every job with tracks still waiting, newest first."""
        ...

    @abstractmethod
    def interrupted(self, job_type: str) -> List["ResumableMatch"]:
        """Return resumable jobs whose job record still says they are running."""
        ...

    @abstractmethod
    def run_chain(self, job_ids: Iterable[str]) -> Set[str]:
        """Return these jobs and every resume below them, as ``delete_runs`` would take."""
        ...

    @abstractmethod
    def delete_runs(self, job_ids: Iterable[str]) -> int:
        """Delete past matches, each with its whole chain of resumes; return how many.

        Only the run's plan rows go; no track's match, attempt or decision does.
        Raises if any job of a chain is still running.
        """
        ...

    @abstractmethod
    def history(
        self, query: Optional[str], limit: int, offset: int
    ) -> Tuple[List["MatchRunSummary"], int]:
        """Return a page of past searches, newest first, and how many there are."""
        ...

    @abstractmethod
    def review_entries(
        self,
        job_id: Optional[str] = None,
        playlist_id: Optional[int] = None,
    ) -> List[Tuple[int, int]]:
        """Return the tracks a review lists as (track id, stable rank), by rank.

        A run's tracks by plan position (a chain of resumes is one run); else a
        playlist's, or the whole library's, that have been matched, by id.
        """
        ...


class IMatchService(ABC):
    """Interface for matching library tracks on Beatport as a resumable job.

    DEC-065's input change: a scope the Library browses, resolved once into a
    plan, matched through ``process_track`` with the settings the CLI uses, one
    stored attempt per track.
    """

    @abstractmethod
    def prepare(
        self,
        selection: "BatchSelection",
        rematch: bool = False,
        label: Optional[str] = None,
        playlist_order: Sequence[int] = (),
    ) -> "MatchDraft":
        """Resolve a selection into the tracks a match job will cover.

        ``playlist_order`` lists playlists in the order to work them: their
        tracks come first, playlist by playlist, in playlist position.
        """
        ...

    @abstractmethod
    def write_plan(self, job_id: str, draft: "MatchDraft") -> "MatchPlan":
        """Write a prepared selection as a job's plan."""
        ...

    @abstractmethod
    def resumable(self) -> List["ResumableMatch"]:
        """Return every match job with tracks still waiting."""
        ...

    @abstractmethod
    def check_resumable(self, job_id: str) -> "ResumableMatch":
        """Return a job that can be resumed, or raise saying why it cannot."""
        ...

    @abstractmethod
    def take_over(self, from_job_id: str, job_id: str) -> "MatchPlan":
        """Give a new job the tracks an interrupted one left."""
        ...

    @abstractmethod
    def run(
        self,
        job_id: str,
        *,
        on_progress: Optional[Callable[["MatchJobResult"], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "MatchJobResult":
        """Match every waiting track of a job's plan."""
        ...


class IRevertService(ABC):
    """Interface for reverting CuePoint's own changes (CLEAN-06, DEC-068).

    A revert is written through the service that owns the field, appended as a
    new change, and refused when the field has changed since. Rekordbox's
    fields are ``IActivityService.revert_field_change``'s, and refused here.
    """

    @abstractmethod
    def revert_change(self, change_id: int) -> "FieldRevert":
        """Revert one recorded change to a CuePoint field."""
        ...

    @abstractmethod
    def check_batch(self, batch_id: str) -> int:
        """Refuse a batch that cannot be reverted; return its change count."""
        ...

    @abstractmethod
    def revert_batch(
        self,
        batch_id: str,
        *,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
        track_id: Optional[int] = None,
        raise_busy: bool = False,
    ) -> "BatchRevert":
        """Revert every change in a batch (or one track's), newest first, under a new batch id.

        With ``raise_busy``, a library still busy after waiting, before anything
        was reverted, is raised rather than counted as failed changes.
        """
        ...


class IFileStatusRepository(ABC):
    """Interface for what a file check found, per track (CLEAN-07, DEC-073).

    Reads the paths to check and writes one row per track, replacing the last.
    Nothing here touches the filesystem; that is :class:`IFileCheckService`'s.
    """

    @abstractmethod
    def existing(self, track_ids: Iterable[int]) -> List[int]:
        """Return the ids that are library tracks, once each, in order."""
        ...

    @abstractmethod
    def library_ids(self) -> List[int]:
        """Return every library track's id."""
        ...

    @abstractmethod
    def paths(self, track_ids: Iterable[int]) -> List[Tuple[int, str]]:
        """Return ``(track id, file path)`` for the ids that are tracks, in order."""
        ...

    @abstractmethod
    def current_files(self, track_ids: Iterable[int]) -> List["CurrentFile"]:
        """Return each track's current path and the check at that path (WAVE-02)."""
        ...

    @abstractmethod
    def record(self, checks: Sequence["TrackFileStatus"]) -> Set[int]:
        """Store checks, skipping tracks that are gone; return the ids written."""
        ...

    @abstractmethod
    def refresh_size(
        self, track_id: int, checked_path: str, size_bytes: int, checked_at: str
    ) -> bool:
        """Record a present file's size after CuePoint wrote to it (CLEAN-10)."""
        ...

    @abstractmethod
    def get(self, track_id: int) -> Optional["TrackFileStatus"]:
        """Return a track's stored check, or None."""
        ...

    @abstractmethod
    def unavailable_paths(self) -> List[str]:
        """Return the current paths the last check found on an unavailable root (CLEAN-12)."""
        ...

    @abstractmethod
    def missing_count(self) -> Optional[int]:
        """Return how many tracks have no file, or None if none was checked (DEC-088)."""
        ...


class IFileCheckService(ABC):
    """Interface for checking whether tracks' files are there (CLEAN-07, DEC-073).

    A check looks and records. It relocates nothing, reads nothing beyond
    opening a file, and never writes outside the database.
    """

    @abstractmethod
    def resolve(self, selection: "BatchSelection") -> List[int]:
        """Return the library tracks a selection names, refusing none."""
        ...

    @abstractmethod
    def library(self) -> List[int]:
        """Return every library track, which may be none."""
        ...

    @abstractmethod
    def check(
        self,
        track_ids: Sequence[int],
        *,
        trigger: str = "request",
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "FileCheckResult":
        """Check each track's file, committing in chunks, and say what was found."""
        ...


class IArtworkRepository(ABC):
    """Interface for what CuePoint knows about each track's artwork (CLEAN-09).

    Never reads a file and never fetches anything; that is
    :class:`IArtworkService`'s.
    """

    @abstractmethod
    def get(self, track_id: int) -> Optional["TrackArtwork"]:
        """A track's artwork record, or None."""
        ...

    @abstractmethod
    def library_ids(self) -> List[int]:
        """Every library track's id."""
        ...

    @abstractmethod
    def existing(self, track_ids: Iterable[int]) -> List[int]:
        """The ids that are library tracks, once each, in order."""
        ...

    @abstractmethod
    def present_files(self, track_ids: Iterable[int]) -> List[Tuple[int, str]]:
        """``(track id, path)`` for tracks whose current file was found present."""
        ...

    @abstractmethod
    def file_is_present(self, track_id: int) -> Optional[bool]:
        """Whether the check found the current file present; None if unchecked."""
        ...

    @abstractmethod
    def accepted_candidate(self, track_id: int) -> Optional[Tuple[str, Optional[str]]]:
        """``(page, artwork URL)`` of a track's accepted match, if any."""
        ...

    @abstractmethod
    def accepted_tracks(self, track_ids: Iterable[int]) -> List[int]:
        """The tracks, in order, that have an accepted match."""
        ...

    @abstractmethod
    def record_embedded(self, records: Sequence["EmbeddedRecord"]) -> Set[int]:
        """Store what a scan read; return the tracks written."""
        ...

    @abstractmethod
    def refuse_embedded(self, track_id: int, embedded_hash: str, reason: str) -> bool:
        """Record that the guard refused a track's picture."""
        ...

    @abstractmethod
    def record_beatport(
        self,
        track_id: int,
        beatport_page: str,
        beatport_url: str,
        refused: Optional[str] = None,
    ) -> bool:
        """Store the image a Beatport page names for a track, "" for none."""
        ...


class IArtworkService(ABC):
    """Interface for reading, fetching and showing artwork (CLEAN-09, DEC-076)."""

    @abstractmethod
    def thumbnail(self, track_id: int, size: str) -> Optional[bytes]:
        """A track's artwork as a JPEG at a named size, or None."""
        ...

    @abstractmethod
    def beatport_image_thumbnail(self, artwork_url: str, size: str) -> Optional[bytes]:
        """A Beatport image (by its checked URL) as a JPEG at a named size, or None."""
        ...

    @abstractmethod
    def resolve(self, selection: "BatchSelection") -> List[int]:
        """The library tracks a selection names, refusing none."""
        ...

    @abstractmethod
    def library(self) -> List[int]:
        """Every library track."""
        ...

    @abstractmethod
    def scan(
        self,
        track_ids: Sequence[int],
        *,
        trigger: str = "request",
        fetch_beatport: bool = False,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "ArtworkScanResult":
        """Read each present file's picture, and optionally fetch Beatport's."""
        ...

    @abstractmethod
    def beatport_artwork_source(self, track_id: int) -> Tuple[str, Optional[str]]:
        """``(status, artwork URL)`` of a track's accepted match, fetching no image."""
        ...

    @abstractmethod
    def known_beatport_artwork(self, track_id: int) -> Tuple[str, Optional[str]]:
        """``(status, artwork URL)`` from what is already known, never the network.

        ``ready``, ``none`` or ``unknown`` (the accepted match's page never read).
        """
        ...

    @abstractmethod
    def embeddable_artwork(self, track_id: int) -> "EmbeddableArtwork":
        """Beatport's image for a track, fetched, guarded and re-encoded to embed."""
        ...


class IWaveformService(ABC):
    """Interface for analysing files into waveforms and answering from them (WAVE-02).

    Reads the library's paths and file checks and ``waveforms.db``; writes only
    the store. See ``services/waveform_service.py``.
    """

    @abstractmethod
    def decoder_available(self) -> bool:
        """True when there is a decoder to analyse with."""
        ...

    @abstractmethod
    def analyse(
        self,
        track_id: int,
        *,
        cancel: Optional[Callable[[], bool]] = None,
        force: bool = False,
        detail: bool = False,
    ) -> "AnalysisOutcome":
        """Analyse one track's file into the store; raise only for the store.

        With ``detail``, also make the track's zoomed waveform from the same decode.
        """
        ...

    @abstractmethod
    def states(self, track_ids: Iterable[int]) -> List["WaveformState"]:
        """Each track's waveform state, touching no file."""
        ...

    @abstractmethod
    def waveforms(self, track_ids: Iterable[int], width: int) -> List["WaveformAnswer"]:
        """Each track's picture at a width, or the state explaining its absence."""
        ...

    @abstractmethod
    def waveform(self, track_id: int, width: int) -> Optional["WaveformAnswer"]:
        """One track's picture at a width, or None when it is not a track."""
        ...

    @abstractmethod
    def detail(self, track_id: int) -> Optional["DetailAnswer"]:
        """One track's zoomed waveform or why not, or None when it is not a track."""
        ...


class IWaveformWorkRepository(ABC):
    """Interface for what the library analysis may open, and in which order (WAVE-03).

    Reads the library database only. See ``persistence/waveform_work_repository.py``.
    """

    @abstractmethod
    def present_files(self, *, ordered: bool = True) -> List["PresentFile"]:
        """Every track the last check found present, in the analysis's order."""
        ...

    @abstractmethod
    def library_paths(self) -> Set[str]:
        """Every path a library track has, present or not."""
        ...


class IWaveformAnalysisService(ABC):
    """Interface for analysing the whole library into waveforms (WAVE-03).

    Decides what a run analyses and in which order, runs it on its workers, and
    records it. Where it runs, and when, is ``engine/waveform_jobs.py``'s. See
    ``services/waveform_analysis_service.py``.
    """

    @abstractmethod
    def decoder_available(self) -> bool:
        """True when there is a decoder to analyse with."""
        ...

    @abstractmethod
    def plan(
        self,
        exclude: Iterable[str] = (),
        limit: int = 200,
        *,
        ordered: bool = True,
        track_ids: Optional[Iterable[int]] = None,
    ) -> "WorkPlan":
        """The library's present files against the store, and what to analyse next."""
        ...

    @abstractmethod
    def run(
        self,
        control: "AnalysisControl",
        *,
        trigger: str,
        on_progress: Optional[Callable[["RunProgress"], None]] = None,
        workers: Optional[int] = None,
    ) -> "AnalysisRunResult":
        """Run until the work, or the requests, run out, or ``control`` stops it."""
        ...

    @abstractmethod
    def prune(self) -> int:
        """Delete the store rows no track's path has; how many went."""
        ...

    @abstractmethod
    def record_run(self, result: "AnalysisRunResult") -> None:
        """Record one run in Activity, once."""
        ...

    @abstractmethod
    def store_bytes(self) -> int:
        """What ``waveforms.db`` takes on disk now; never opens it."""
        ...

    @abstractmethod
    def delete_data(self) -> "WaveformDataDeleted":
        """Empty the store, give its space back, and record it once (WAVE-05)."""
        ...


class IFileWriteRepository(ABC):
    """Interface for what a tag write reads and records (CLEAN-10, DEC-070).

    Reads each track's effective values and file check, and records every field
    written or restored before the file is touched. Never touches a file.
    """

    @abstractmethod
    def targets(self, track_ids: Iterable[int]) -> List["TagTarget"]:
        """Return the tracks that exist, with their effective values, in order."""
        ...

    @abstractmethod
    def get(self, write_id: int) -> Optional["FileWrite"]:
        """Return one row, or None."""
        ...

    @abstractmethod
    def for_job(self, job_id: str) -> List["FileWrite"]:
        """Every row a job recorded, in order."""
        ...

    @abstractmethod
    def for_track(self, track_id: int) -> List["FileWrite"]:
        """Every row recorded for a track, in order."""
        ...

    @abstractmethod
    def restorable(
        self, *, job_id: Optional[str] = None, track_id: Optional[int] = None
    ) -> List["FileWrite"]:
        """The writes of a job or a track not yet restored, newest first."""
        ...

    @abstractmethod
    def page(
        self,
        *,
        job_id: Optional[str] = None,
        track_id: Optional[int] = None,
        limit: int = 1000,
        offset: int = 0,
    ) -> List["FileWrite"]:
        """One page of a job's or a track's rows, in the order recorded."""
        ...

    @abstractmethod
    def counts(
        self, *, job_id: Optional[str] = None, track_id: Optional[int] = None
    ) -> Tuple[int, int]:
        """(rows, unconfirmed rows) a job or a track recorded."""
        ...

    @abstractmethod
    def restorable_counts(
        self, *, job_id: Optional[str] = None, track_id: Optional[int] = None
    ) -> Tuple[int, int]:
        """(writes a restore would undo, of those unconfirmed)."""
        ...

    @abstractmethod
    def record(self, rows: Sequence["FileWrite"]) -> List[int]:
        """Insert rows and return their ids, in order."""
        ...

    @abstractmethod
    def confirm(self, write_id: int, new_value_json: Optional[str]) -> bool:
        """Mark a pending row done, with the value read back."""
        ...

    @abstractmethod
    def fail(self, write_id: int, reason: str) -> bool:
        """Mark a pending row as not having happened."""
        ...

    @abstractmethod
    def pending_count(self) -> int:
        """How many rows may not have happened."""
        ...

    @abstractmethod
    def interrupted_jobs(self, job_types: Sequence[str]) -> List["InterruptedTagJob"]:
        """Tag jobs a stopped engine left recorded as running, with what they recorded."""
        ...


class ITagWriteService(ABC):
    """Interface for writing tags to files, with a record (CLEAN-10, DEC-070)."""

    @abstractmethod
    def resolve(self, selection: "BatchSelection") -> List[int]:
        """The library tracks a selection names, refusing none."""
        ...

    @abstractmethod
    def preview(
        self,
        track_ids: Sequence[int],
        options: "TagWriteOptions",
        *,
        preview_id: str,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
        overlay: Optional[Mapping[int, Mapping[str, Any]]] = None,
    ) -> "TagWritePreview":
        """Say what a write would change, reading every file and writing none.

        ``overlay`` lays a match's values over what tracks show, in memory only.
        """
        ...

    @abstractmethod
    def write(
        self,
        preview: "TagWritePreview",
        job_id: str,
        options: Optional["TagWriteOptions"] = None,
        *,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "TagWriteResult":
        """Write what a preview planned, or the part of it ``options`` choose.

        Recording each field before writing it.
        """
        ...

    @abstractmethod
    def written_fields(self, job_id: str) -> Dict[int, List[str]]:
        """The fields a write job actually put into each track's file."""
        ...

    @abstractmethod
    def restorable_count(
        self, *, job_id: Optional[str] = None, track_id: Optional[int] = None
    ) -> int:
        """How many recorded writes a restore would undo."""
        ...

    @abstractmethod
    def restore(
        self,
        restore_job_id: str,
        *,
        job_id: Optional[str] = None,
        track_id: Optional[int] = None,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "TagRestoreResult":
        """Write recorded old values back, newest write first."""
        ...


class IDuplicateRepository(ABC):
    """Interface for duplicate groups, their members and dismissals (CLEAN-08).

    Finds the path and Beatport groups by SQL, streams what the text signal
    reads, and writes one signal's groups at a time. Never writes a track.
    """

    @abstractmethod
    def path_groups(self) -> List["ScannedGroup"]:
        """Tracks sharing a normalized file path."""
        ...

    @abstractmethod
    def beatport_groups(self) -> List["ScannedGroup"]:
        """Tracks whose accepted candidates are one Beatport track."""
        ...

    @abstractmethod
    def text_rows(
        self,
    ) -> Iterator[Tuple[int, Optional[str], Optional[str], Optional[int]]]:
        """Every track's id, artist, title and length, streamed."""
        ...

    @abstractmethod
    def replace_signal(
        self, signal: str, groups: Sequence["ScannedGroup"], computed_at: str
    ) -> int:
        """Make one signal's stored groups the groups found, in the caller's transaction."""
        ...

    @abstractmethod
    def dismiss(self, dismissal: "DuplicateDismissal", group_id: int) -> None:
        """Store a dismissal and its fingerprint on the group."""
        ...

    @abstractmethod
    def undismiss(self, signal: str, group_key: str) -> bool:
        """Forget a dismissal; return whether there was one."""
        ...

    @abstractmethod
    def groups(
        self,
        signal: Optional[str] = None,
        *,
        include_dismissed: bool = False,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List["DuplicateGroupMembers"]:
        """Groups of two or more, dismissed ones only when asked, paged in SQL."""
        ...

    @abstractmethod
    def count_groups(
        self, signal: Optional[str] = None, *, include_dismissed: bool = False
    ) -> int:
        """How many groups :meth:`groups` would answer without a page (CLEAN-12)."""
        ...

    @abstractmethod
    def count_group_tracks(
        self, signal: Optional[str] = None, *, include_dismissed: bool = False
    ) -> int:
        """How many different tracks those groups hold (M155)."""
        ...

    @abstractmethod
    def group(self, group_id: int) -> Optional["DuplicateGroupMembers"]:
        """A group as it is now, or None."""
        ...

    @abstractmethod
    def dismissal(self, signal: str, group_key: str) -> Optional["DuplicateDismissal"]:
        """The dismissal for a signal and key, if any."""
        ...


class IDuplicateService(ABC):
    """Interface for finding possible duplicates and answering about them (DEC-074).

    Nothing here deletes or edits a track or opens a file.
    """

    @abstractmethod
    def scan(
        self,
        signals: Optional[Sequence[str]] = None,
        *,
        trigger: str = "request",
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "DuplicateScanResult":
        """Rebuild the stored groups, one transaction per signal."""
        ...

    @abstractmethod
    def groups(
        self,
        signal: Optional[str] = None,
        *,
        include_dismissed: bool = False,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List["DuplicateGroupMembers"]:
        """The stored groups of two or more, a page at a time when asked."""
        ...

    @abstractmethod
    def count_groups(
        self, signal: Optional[str] = None, *, include_dismissed: bool = False
    ) -> int:
        """How many groups :meth:`groups` would answer without a page (CLEAN-12)."""
        ...

    @abstractmethod
    def count_group_tracks(
        self, signal: Optional[str] = None, *, include_dismissed: bool = False
    ) -> int:
        """How many different tracks those groups hold (M155)."""
        ...

    @abstractmethod
    def dismiss(self, group_id: int) -> "DuplicateGroupMembers":
        """Mark a group "not duplicates" for the members it has now."""
        ...

    @abstractmethod
    def keep(self, group_id: int, track_id: int) -> "DuplicateGroupMembers":
        """Keep one track of a group: a non-destructive "not duplicates" (M153)."""
        ...

    @abstractmethod
    def restore(self, group_id: int) -> "DuplicateGroupMembers":
        """Take a dismissal back."""
        ...


class IHealthService(ABC):
    """Interface for Library Health: counts, each the count of a rule set (DEC-075).

    No score. Each count is answered by the same query path the Library browses
    with, and carries the rules that produced it, so the number shown and the
    tracks a click opens cannot disagree.
    """

    @abstractmethod
    def report(self) -> "HealthReport":
        """Count every Health rule over the library."""
        ...


class IMatchApplyService(ABC):
    """Interface for copying a decided match's values into CuePoint's layer.

    Applying is its own act (DEC-004): accepting a match writes nothing, and
    applying writes only the fields asked for, from the accepted candidate.
    """

    @abstractmethod
    def apply_match(
        self, track_id: int, fields: Iterable[str], batch_id: Optional[str] = None
    ) -> "TrackMetadata":
        """Apply the chosen fields from a track's accepted candidate."""
        ...

    @abstractmethod
    def apply_decided(
        self, track_id: int, fields: Sequence[str], batch_id: str, notation: str
    ) -> bool:
        """Batch form: apply what the accepted candidate has; True if changed."""
        ...

    @abstractmethod
    def would_change(
        self, track_ids: Sequence[int], fields: Sequence[str], notation: str
    ) -> Tuple[int, Dict[str, int]]:
        """Count the tracks, and per field, the batch form would change; writes nothing."""
        ...


class IMatchCorrectService(ABC):
    """Interface for accepting a match and copying ticked fields as one act.

    The Match area's Correct (C14): the accept (DEC-067) and the ticked fields
    (DEC-068) commit together under one batch id, so reverting that batch is
    Undo. DEC-004 kept the two acts apart; this is the one place they join.
    """

    @abstractmethod
    def correct(
        self,
        track_id: int,
        candidate_id: int,
        fields: Sequence[str],
        replace_key: bool = False,
        batch_id: Optional[str] = None,
    ) -> "CorrectOutcome":
        """Accept a candidate and copy the ticked fields, all or nothing."""
        ...

    @abstractmethod
    def correct_proposed(
        self,
        track_id: int,
        fields: Sequence[str],
        replace_key: bool,
        batch_id: str,
        notation: str,
    ) -> bool:
        """Batch form: accept what the track proposes and copy the fields."""
        ...


class ICollectionRepository(ABC):
    """Interface for CuePoint's own collection tree and membership (DEC-058/059).

    The editable counterpart to :class:`IPlaylistRepository`. That one mirrors
    Rekordbox and has no rename, move or reorder because DEC-031 made it
    read-only; this one is all of those, and is never rebuilt from an import.
    """

    @abstractmethod
    def get(self, node_id: int) -> Optional["Collection"]:
        """Return one node, or None."""
        ...

    @abstractmethod
    def tree(self) -> List["Collection"]:
        """Return every node, parents before children, siblings in order."""
        ...

    @abstractmethod
    def children_of(self, parent_id: Optional[int]) -> List["Collection"]:
        """Return a node's children, or the top level."""
        ...

    @abstractmethod
    def subtree_ids(self, node_id: int) -> List[int]:
        """Return the node's id and every descendant's."""
        ...

    @abstractmethod
    def subtree_summary(self, node_id: int) -> "SubtreeSummary":
        """Return what deleting this node would remove."""
        ...

    @abstractmethod
    def max_depth_in_subtree(self, node_id: int) -> int:
        """Return the deepest depth under and including this node."""
        ...

    @abstractmethod
    def count(self) -> int:
        """Return how many nodes exist, folders included."""
        ...

    @abstractmethod
    def create(self, node: "Collection") -> "Collection":
        """Insert a node at the end of its parent's children."""
        ...

    @abstractmethod
    def rename(self, node_id: int, name: str) -> Optional["Collection"]:
        """Rename a node."""
        ...

    @abstractmethod
    def set_rules(
        self,
        node_id: int,
        rules_json: Optional[str],
        sort_field: Optional[str] = None,
        sort_dir: Optional[str] = None,
    ) -> Optional["Collection"]:
        """Write a Smart Collection's saved rule set and sort."""
        ...

    @abstractmethod
    def move(
        self, node_id: int, parent_id: Optional[int], position: Optional[int] = None
    ) -> Optional["Collection"]:
        """Reparent a node, keeping both sibling lists contiguous."""
        ...

    @abstractmethod
    def reorder(self, node_id: int, position: int) -> Optional["Collection"]:
        """Move a node among its own siblings."""
        ...

    @abstractmethod
    def delete(self, node_id: int) -> bool:
        """Delete a node and its subtree. Deletes no tracks."""
        ...

    @abstractmethod
    def entries(
        self, collection_id: int, offset: int = 0, limit: Optional[int] = None
    ) -> List["CollectionEntry"]:
        """Return a Collection's entries in its own order."""
        ...

    @abstractmethod
    def track_ids(self, collection_id: int) -> List[int]:
        """Return the track ids in a Collection's order, repeats included."""
        ...

    @abstractmethod
    def all_counts(self) -> Dict[int, Tuple[int, int]]:
        """Return (entries, distinct tracks) for every Collection, in one query."""
        ...

    @abstractmethod
    def entry_count(self, collection_id: int) -> int:
        """Return how many rows a Collection holds, duplicates counted."""
        ...

    @abstractmethod
    def track_count(self, collection_id: int) -> int:
        """Return how many distinct tracks a Collection holds."""
        ...

    @abstractmethod
    def add(self, collection_id: int, track_ids: Iterable[int]) -> "AddResult":
        """Append tracks that are not already there; report what was skipped."""
        ...

    @abstractmethod
    def append(self, collection_id: int, track_ids: Iterable[int]) -> "AddResult":
        """Append tracks exactly as given, repeats included (PREP-02)."""
        ...

    @abstractmethod
    def insert_at(
        self,
        collection_id: int,
        track_id: int,
        position: int,
        chapter_id: Optional[int] = None,
    ) -> "CollectionEntry":
        """Put a track at a given place, duplicates allowed (DEC-058).

        In a Set, into the chapter named, or the one the position falls in.
        """
        ...

    @abstractmethod
    def remove_entries(self, entry_ids: Iterable[int]) -> int:
        """Remove specific entries and close the gaps they leave."""
        ...

    @abstractmethod
    def reorder_entry(
        self, entry_id: int, position: int, chapter_id: Optional[int] = None
    ) -> Optional["CollectionEntry"]:
        """Move one entry within its Collection, or its Set and chapter."""
        ...

    @abstractmethod
    def clear(self, collection_id: int) -> int:
        """Remove every entry from a Collection. Deletes no tracks."""
        ...

    @abstractmethod
    def collection_ids_for_track(self, track_id: int) -> List[int]:
        """Return the Collections a track is in."""
        ...

    @abstractmethod
    def references_for(
        self, track_ids: Iterable[int], kind: str = "collection"
    ) -> Tuple[List[int], List[int]]:
        """Return (node ids, referenced track ids) of one kind for these tracks."""
        ...

    @abstractmethod
    def set_details(self, set_id: int) -> Optional["SetDetails"]:
        """Return a Set's details row, or ``None`` for a node that is not one."""
        ...

    @abstractmethod
    def chapters(self, set_id: int) -> List["SetChapter"]:
        """Return a Set's chapters in their own order."""
        ...

    @abstractmethod
    def entry_plans(self, set_id: int) -> List["SetEntryPlan"]:
        """Return every entry's plan row, in the Set's entry order."""
        ...

    @abstractmethod
    def acknowledgements(self, set_id: int) -> List["SetAcknowledgement"]:
        """Return a Set's acknowledged transition warnings, oldest first."""
        ...

    @abstractmethod
    def duplicate_set(self, set_id: int, name: str) -> Optional["Collection"]:
        """Copy a Set whole beside the original, or ``None`` if it is not one."""
        ...

    @abstractmethod
    def move_chapter(self, chapter_id: int, position: int) -> Optional["SetChapter"]:
        """Move a chapter among its Set's chapters, its entries as one block."""
        ...


class ICollectionService(ABC):
    """Interface for editing the collection tree (DEC-006, DEC-058, DEC-059).

    Where the rules of the tree live: only a folder may be a parent, a node may
    not be moved into its own subtree, the tree has a maximum depth, and a
    Smart Collection holds a question rather than rows and so cannot be given
    membership.

    A Smart Collection's own operations (ORG-06, DEC-061) are here rather than
    in a service of their own, because every one of them is a node operation:
    saving one creates a node, duplicating one creates a node, and renaming,
    moving and deleting one are the methods above, unchanged. Only
    :meth:`freeze` reaches outside the tree, and what it reaches for is the
    library query it is about to store the answer to.
    """

    @abstractmethod
    def create_folder(self, name: str, parent_id: Optional[int] = None) -> "Collection":
        """Create a folder."""
        ...

    @abstractmethod
    def create_collection(
        self, name: str, parent_id: Optional[int] = None
    ) -> "Collection":
        """Create a Collection."""
        ...

    @abstractmethod
    def create_collection_from(
        self, name: str, parent_id: Optional[int], track_ids: Iterable[int]
    ) -> "NewCollectionResult":
        """Make a plain Collection holding these tracks in order, atomically."""
        ...

    @abstractmethod
    def rename(self, node_id: int, name: str) -> "Collection":
        """Rename a node."""
        ...

    @abstractmethod
    def move(
        self, node_id: int, parent_id: Optional[int], position: Optional[int] = None
    ) -> "Collection":
        """Reparent a node, refusing cycles and over-deep destinations."""
        ...

    @abstractmethod
    def reorder(self, node_id: int, position: int) -> "Collection":
        """Move a node among its siblings."""
        ...

    @abstractmethod
    def delete_preview(self, node_id: int) -> "SubtreeSummary":
        """Return what deleting this node would remove, before it happens."""
        ...

    @abstractmethod
    def delete(self, node_id: int) -> "SubtreeSummary":
        """Delete a node and its subtree, returning what went."""
        ...

    @abstractmethod
    def tree(self) -> List["Collection"]:
        """Return the whole tree in draw order."""
        ...

    @abstractmethod
    def get(self, node_id: int) -> Optional["Collection"]:
        """Return one node, or ``None``."""
        ...

    @abstractmethod
    def add_tracks(self, collection_id: int, track_ids: Iterable[int]) -> "AddResult":
        """Append tracks not already there, skipping and reporting the rest."""
        ...

    @abstractmethod
    def check_add(self, collection_id: int, track_ids: Iterable[int]) -> None:
        """Refuse, writing nothing, an add the node could not take (PREP-02)."""
        ...

    @abstractmethod
    def insert_track(
        self,
        collection_id: int,
        track_id: int,
        position: int,
        chapter_id: Optional[int] = None,
    ) -> "CollectionEntry":
        """Put a track at a position, deliberately allowing a duplicate.

        In a Set, into the chapter named, or the one the position falls in.
        """
        ...

    @abstractmethod
    def remove_entries(self, entry_ids: Iterable[int]) -> int:
        """Remove entries by their own ids."""
        ...

    @abstractmethod
    def reorder_entry(
        self, entry_id: int, position: int, chapter_id: Optional[int] = None
    ) -> "CollectionEntry":
        """Move one entry within its Collection, or its Set and chapter."""
        ...

    @abstractmethod
    def entries(
        self, collection_id: int, offset: int = 0, limit: Optional[int] = None
    ) -> List["CollectionEntry"]:
        """Return a Collection's entries in order."""
        ...

    @abstractmethod
    def all_counts(self) -> Dict[int, Tuple[int, int]]:
        """Return (entries, distinct tracks) for every Collection at once."""
        ...

    @abstractmethod
    def counts(self, collection_id: int) -> Tuple[int, int]:
        """Return ``(entry_count, distinct_track_count)`` for a Collection."""
        ...

    @abstractmethod
    def create_smart(
        self,
        name: str,
        rules: "RuleSet",
        parent_id: Optional[int] = None,
        sort: Optional[str] = None,
        direction: Optional[str] = None,
    ) -> "Collection":
        """Save a rule set as a Smart Collection, checking what it names."""
        ...

    @abstractmethod
    def update_rules(
        self,
        node_id: int,
        rules: "RuleSet",
        sort: Optional[str] = None,
        direction: Optional[str] = None,
    ) -> "Collection":
        """Replace a Smart Collection's saved question. Stores nothing else."""
        ...

    @abstractmethod
    def duplicate(self, node_id: int, name: Optional[str] = None) -> "Collection":
        """Copy a Smart Collection's rules and order, linked to nothing."""
        ...

    @abstractmethod
    def resolve(self, node_id: int) -> "SmartResolution":
        """Return the query a Smart Collection stands for, or why it cannot run."""
        ...

    @abstractmethod
    def freeze(self, node_id: int, name: Optional[str] = None) -> "FreezeResult":
        """Store a Smart Collection's current answer as a Collection (DEC-061)."""
        ...

    @abstractmethod
    def create_set(self, name: str, parent_id: Optional[int] = None) -> "Collection":
        """Create an empty Set with one unnamed chapter (DEC-102, DEC-103)."""
        ...

    @abstractmethod
    def create_set_from(
        self,
        source: "SetSource",
        name: Optional[str] = None,
        parent_id: Optional[int] = None,
    ) -> "NewSetResult":
        """Make a Set holding a copy of something else's tracks (DEC-104)."""
        ...

    @abstractmethod
    def duplicate_set(self, node_id: int, name: Optional[str] = None) -> "Collection":
        """Copy a Set whole, chapters, plan and acknowledgements included."""
        ...


class ISetRepository(ABC):
    """Interface for a Set's chapters, planned times and notes (PREP-03).

    Everything a user edits on a Set that does not move an entry. Moving
    entries, a whole chapter's included, is :class:`ICollectionRepository`'s,
    the only writer of entries (PREP-02).
    """

    @abstractmethod
    def chapter(self, chapter_id: int) -> Optional["SetChapter"]:
        """Return one chapter, or None."""
        ...

    @abstractmethod
    def entry_row(self, entry_id: int) -> Optional["SetEntryRow"]:
        """Return one Set entry with its plan and track length, or None."""
        ...

    @abstractmethod
    def entry_rows(self, set_id: int) -> List["SetEntryRow"]:
        """Return a Set's entries with their plans, in the Set's order."""
        ...

    @abstractmethod
    def first_entry_position(self, chapter_id: int) -> Optional[int]:
        """Return the position of a chapter's first entry, or None if empty."""
        ...

    @abstractmethod
    def chapter_count(self, set_id: int) -> int:
        """Return how many chapters a Set has."""
        ...

    @abstractmethod
    def insert_chapter(
        self, set_id: int, position: int, name: str = ""
    ) -> "SetChapter":
        """Insert an empty chapter at a place among the chapters."""
        ...

    @abstractmethod
    def update_chapter(self, chapter: "SetChapter") -> Optional["SetChapter"]:
        """Write a chapter's name, notes and targets."""
        ...

    @abstractmethod
    def delete_chapter(self, chapter_id: int) -> Optional[Tuple[int, int]]:
        """Delete a chapter into its neighbour; return (joined id, moved)."""
        ...

    @abstractmethod
    def split_chapter(self, entry_id: int, name: str = "") -> Optional["SetChapter"]:
        """Start a new chapter at an entry, taking the rest of its chapter."""
        ...

    @abstractmethod
    def update_entry_plan(self, plan: "SetEntryPlan") -> bool:
        """Write an entry's planned times and note."""
        ...

    @abstractmethod
    def set_notes(self, set_id: int, notes: Optional[str]) -> Optional["SetDetails"]:
        """Write a Set's notes, or return None if the node is not a Set."""
        ...

    @abstractmethod
    def entry_facts(self, set_id: int) -> List["EntryFactsRow"]:
        """Return a Set's entries as its checks read them, in order."""
        ...

    @abstractmethod
    def entry_tracks(self, set_id: int) -> List["EntryTrackRow"]:
        """Return each entry's track as a set list names it, in order."""
        ...

    @abstractmethod
    def acknowledge(
        self, acknowledgement: "SetAcknowledgement"
    ) -> "SetAcknowledgement":
        """Store an acknowledged transition warning, or bring it up to date."""
        ...

    @abstractmethod
    def unacknowledge(self, from_entry_id: int, to_entry_id: int, warning: str) -> bool:
        """Remove an acknowledgement; True if there was one."""
        ...


class ISetService(ABC):
    """Interface for editing a Set's chapters, times and notes (PREP-03).

    DEC-103's chapters and DEC-107's planned times. Adding and removing entries
    is :class:`ICollectionService`'s, as it is for a Collection.
    """

    @abstractmethod
    def create_chapter(
        self,
        set_id: int,
        name: str = "",
        *,
        position: Optional[int] = None,
        after_chapter_id: Optional[int] = None,
    ) -> "SetChapter":
        """Add an empty chapter at a place, after a chapter, or at the end."""
        ...

    @abstractmethod
    def rename_chapter(self, chapter_id: int, name: str) -> "SetChapter":
        """Rename a chapter; an empty name makes it unnamed."""
        ...

    @abstractmethod
    def set_chapter_notes(self, chapter_id: int, notes: Optional[str]) -> "SetChapter":
        """Write a chapter's notes; None or blank clears them."""
        ...

    @abstractmethod
    def set_chapter_targets(
        self,
        chapter_id: int,
        target_seconds: Optional[int] = None,
        bpm_min: Optional[float] = None,
        bpm_max: Optional[float] = None,
    ) -> "SetChapter":
        """Set a chapter's target length and BPM range; None clears each."""
        ...

    @abstractmethod
    def update_chapter(
        self, chapter_id: int, changes: Mapping[str, Any]
    ) -> "SetChapter":
        """Change any of a chapter's name, notes and targets, in one write."""
        ...

    @abstractmethod
    def move_chapter(self, chapter_id: int, position: int) -> "SetChapter":
        """Move a chapter, its entries moving with it as one block."""
        ...

    @abstractmethod
    def delete_chapter(self, chapter_id: int) -> "SetChapter":
        """Delete a chapter; its entries join a neighbour, which is returned."""
        ...

    @abstractmethod
    def split_chapter_at(self, entry_id: int, name: str = "") -> "SetChapter":
        """Start a chapter at an entry: it and the rest of its chapter move."""
        ...

    @abstractmethod
    def move_entry(
        self, entry_id: int, position: int, chapter_id: Optional[int] = None
    ) -> "CollectionEntry":
        """Move one entry of a Set, by PREP-02's chapter rule."""
        ...

    @abstractmethod
    def set_entry_times(
        self, entry_id: int, in_text: Optional[str], out_text: Optional[str]
    ) -> "SetEntryPlan":
        """Plan an entry's in and out times, typed as m:ss or h:mm:ss."""
        ...

    @abstractmethod
    def set_entry_note(self, entry_id: int, note: Optional[str]) -> "SetEntryPlan":
        """Write an entry's note; None or blank clears it."""
        ...

    @abstractmethod
    def set_notes(self, set_id: int, notes: Optional[str]) -> "SetDetails":
        """Write a Set's notes; None or blank clears them."""
        ...

    @abstractmethod
    def plan(self, set_id: int) -> "SetPlan":
        """A Set's chapters, entries, planned times and running times."""
        ...


class ISetAnalysisService(ABC):
    """Interface for a Set's warnings and acknowledgements (PREP-05, DEC-106)."""

    @abstractmethod
    def analyse(self, set_id: int) -> "SetAnalysisReport":
        """Check every transition, entry and chapter of a Set."""
        ...

    @abstractmethod
    def acknowledge(
        self, from_entry_id: int, to_entry_id: int, warning: str
    ) -> "SetAcknowledgement":
        """Accept a transition warning that is there now."""
        ...

    @abstractmethod
    def unacknowledge(self, from_entry_id: int, to_entry_id: int, warning: str) -> bool:
        """Withdraw an acknowledgement; True if there was one."""
        ...


class ISetListService(ABC):
    """Interface for a Set's set lists: text, CSV and M3U8 (PREP-06, DEC-110)."""

    @abstractmethod
    def set_list(self, set_id: int) -> "SetList":
        """A Set as its set list is written."""
        ...

    @abstractmethod
    def text(self, set_id: int) -> str:
        """The plain-text set list, for the clipboard."""
        ...

    @abstractmethod
    def save(self, set_id: int, path: str) -> "SetListSaved":
        """Write a set list file in the form its extension names."""
        ...


class ISetSuggestionService(ABC):
    """Interface for what fits at a point in a Set (PREP-04, DEC-105)."""

    @abstractmethod
    def suggest(
        self,
        set_id: int,
        *,
        before_entry_id: Optional[int] = None,
        after_entry_id: Optional[int] = None,
        pool: Optional["BrowseQuery"] = None,
        chapter_id: Optional[int] = None,
        against: Optional[str] = None,
        limit: int = 50,
    ) -> "SetSuggestions":
        """What fits between two adjacent entries, best first, per-side reasons."""
        ...


class ITagRepository(ABC):
    """Interface for the tag vocabulary and its assignments (DEC-015).

    Flat and user-defined, with an optional category *label* per tag. There is
    deliberately no parent, no child and no category entity: DEC-015 chose that
    over a hierarchy, and an interface that cannot express a tree is what keeps
    the decision from eroding one convenience method at a time.
    """

    @abstractmethod
    def get(self, tag_id: int) -> Optional["Tag"]:
        """Return one tag, or None."""
        ...

    @abstractmethod
    def find_by_name(self, name: str) -> Optional["Tag"]:
        """Return the tag with this name, ignoring case, or None."""
        ...

    @abstractmethod
    def list_all(self) -> List["TagUsage"]:
        """Return every tag with how many tracks carry it."""
        ...

    @abstractmethod
    def usage_count(self, tag_id: int) -> int:
        """Return how many tracks carry this tag."""
        ...

    @abstractmethod
    def categories_in_use(self) -> List[str]:
        """Return the category labels currently written on tags."""
        ...

    @abstractmethod
    def tags_for_track(self, track_id: int) -> List["Tag"]:
        """Return the tags on one track."""
        ...

    @abstractmethod
    def tags_for_tracks(self, track_ids: Iterable[int]) -> Dict[int, List["Tag"]]:
        """Return the tags on each track that has any, keyed by track id."""
        ...

    @abstractmethod
    def tracks_with_tag(
        self, tag_id: int, track_ids: Optional[Iterable[int]] = None
    ) -> List[int]:
        """Return which tracks carry this tag, optionally within a given set."""
        ...

    @abstractmethod
    def create(self, tag: "Tag") -> "Tag":
        """Insert a tag and return it with its assigned id."""
        ...

    @abstractmethod
    def rename(self, tag_id: int, name: str) -> Optional["Tag"]:
        """Rename a tag, leaving its assignments alone."""
        ...

    @abstractmethod
    def set_category(self, tag_id: int, category: Optional[str]) -> Optional["Tag"]:
        """Set or clear a tag's category label."""
        ...

    @abstractmethod
    def set_colour(self, tag_id: int, colour: Optional[str]) -> Optional["Tag"]:
        """Set or clear a tag's colour token."""
        ...

    @abstractmethod
    def delete(self, tag_id: int) -> bool:
        """Delete a tag and its assignments. Deletes no tracks."""
        ...

    @abstractmethod
    def merge(self, source_id: int, target_id: int) -> int:
        """Move every assignment to another tag and delete the source."""
        ...

    @abstractmethod
    def assign(self, track_ids: Iterable[int], tag_id: int) -> List[int]:
        """Put a tag on tracks; return the ones that did not have it."""
        ...

    @abstractmethod
    def unassign(self, track_ids: Iterable[int], tag_id: int) -> List[int]:
        """Take a tag off tracks; return the ones that had it."""
        ...


class ITagService(ABC):
    """Interface for building and applying the tag vocabulary (DEC-015, DEC-008).

    The layer that turns a tag change into a change *plus* its history, and that
    knows the difference between the vocabulary and the tracks: renaming a tag
    is a change to the vocabulary and writes no track history, while putting one
    on a track is a change to that track and does.
    """

    @abstractmethod
    def create_or_get(
        self,
        name: str,
        category: Optional[str] = None,
        colour: Optional[str] = None,
    ) -> "Tag":
        """Return the tag with this name, creating it if it does not exist."""
        ...

    @abstractmethod
    def rename(self, tag_id: int, name: str) -> "Tag":
        """Rename a tag."""
        ...

    @abstractmethod
    def set_category(self, tag_id: int, category: Optional[str]) -> "Tag":
        """Set or clear a tag's category label."""
        ...

    @abstractmethod
    def set_colour(self, tag_id: int, colour: Optional[str]) -> "Tag":
        """Set or clear a tag's colour token."""
        ...

    @abstractmethod
    def delete(self, tag_id: int, batch_id: Optional[str] = None) -> int:
        """Delete a tag, recording its removal from every track that had it."""
        ...

    @abstractmethod
    def merge(
        self, source_id: int, target_id: int, batch_id: Optional[str] = None
    ) -> int:
        """Merge one tag into another, recording what changed per track."""
        ...

    @abstractmethod
    def assign(
        self, track_ids: Iterable[int], tag_id: int, batch_id: Optional[str] = None
    ) -> List[int]:
        """Put a tag on tracks and record it; return the ones that changed."""
        ...

    @abstractmethod
    def unassign(
        self, track_ids: Iterable[int], tag_id: int, batch_id: Optional[str] = None
    ) -> List[int]:
        """Take a tag off tracks and record it; return the ones that changed."""
        ...

    @abstractmethod
    def list_all(self) -> List["TagUsage"]:
        """Return every tag with its usage count."""
        ...

    @abstractmethod
    def categories_in_use(self) -> List[str]:
        """Return the category labels currently in use."""
        ...

    @abstractmethod
    def tags_for_track(self, track_id: int) -> List["Tag"]:
        """Return the tags on one track."""
        ...

    @abstractmethod
    def tags_for_tracks(self, track_ids: Iterable[int]) -> Dict[int, List["Tag"]]:
        """Return the tags on each track that has any."""
        ...


class IMetadataService(ABC):
    """Interface for editing CuePoint's own track metadata (DEC-057, DEC-008).

    The layer that turns a write into a write *plus* its history entry. Every
    method here is a user's edit, and DEC-008 chose per-field history over an
    undo stack precisely so those edits can be looked at and taken back one at
    a time.
    """

    @abstractmethod
    def get(self, track_id: int) -> Optional["TrackMetadata"]:
        """Return one track's CuePoint metadata, or None."""
        ...

    @abstractmethod
    def get_many(self, track_ids: Iterable[int]) -> Dict[int, "TrackMetadata"]:
        """Return metadata for many tracks, keyed by track id."""
        ...

    @abstractmethod
    def effective_rating_for(self, track_id: int) -> Optional[int]:
        """Return the rating to show for a track, resolving both layers."""
        ...

    @abstractmethod
    def set_rating(
        self, track_id: int, rating: Optional[int], batch_id: Optional[str] = None
    ) -> "TrackMetadata":
        """Set or clear the CuePoint rating and record the change."""
        ...

    @abstractmethod
    def set_favorite(
        self, track_id: int, favorite: bool, batch_id: Optional[str] = None
    ) -> "TrackMetadata":
        """Set the favorite flag and record the change."""
        ...

    @abstractmethod
    def set_notes(
        self, track_id: int, notes: Optional[str], batch_id: Optional[str] = None
    ) -> "TrackMetadata":
        """Set or clear the note and record the change."""
        ...

    @abstractmethod
    def clear(self, track_id: int, batch_id: Optional[str] = None) -> bool:
        """Forget everything CuePoint knows about a track, recording each loss."""
        ...

    @abstractmethod
    def set_override(
        self,
        track_id: int,
        field: str,
        value: Any,
        source: str = "cuepoint",
        batch_id: Optional[str] = None,
        notation: Optional[str] = None,
    ) -> "TrackMetadata":
        """Set or clear an override, recording who supplied it (DEC-068, DEC-069)."""
        ...

    @abstractmethod
    def set_overrides(
        self,
        track_id: int,
        values: Dict[str, Any],
        source: str = "cuepoint",
        batch_id: Optional[str] = None,
    ) -> "TrackMetadata":
        """Set or clear several of one track's overrides in one transaction."""
        ...

    @abstractmethod
    def key_notation(self) -> str:
        """The key notation overrides are stored in: the library's own."""
        ...


class IBatchService(ABC):
    """Interface for applying one operation to a whole selection (ORG-07).

    The entry point DEC-063 describes: one vocabulary of operations, a
    selection that is either ids or the query naming them (DEC-045), and a
    result whose counts are what a toast and an activity event both read.

    Nothing about ratings, tags or Collections is decided here — those services
    own their rules, and a batch calls them. What this interface promises is
    the part they do not have: the selection is resolved once, the work is
    applied in committed chunks so a cancel can be honoured, and every field
    change it causes carries one shared batch id.
    """

    @abstractmethod
    def resolve(self, selection: "BatchSelection") -> List[int]:
        """Return the ids a selection names, once, deduplicated."""
        ...

    @abstractmethod
    def check(
        self,
        operation: "BatchOperation",
        track_ids: Optional[Sequence[int]] = None,
    ) -> str:
        """Refuse an operation that cannot be applied, and name what it targets."""
        ...

    @abstractmethod
    def apply_batch(
        self,
        selection: "BatchSelection",
        operation: "BatchOperation",
        *,
        on_progress: Optional["BatchProgressCallback"] = None,
        should_cancel: Optional["BatchCancelCallback"] = None,
    ) -> "BatchResult":
        """Apply one operation to every track a selection names."""
        ...


class IPlaylistRepository(ABC):
    """Interface for the mirrored Rekordbox playlist tree (DEC-031).

    Read-only source data: the only write is a wholesale replacement from an
    export. There is deliberately no rename, move, add-track or remove-track —
    a Phase 6 Collection is a different, editable concept in different tables,
    and an edit landing here would be destroyed by the next refresh.
    """

    @abstractmethod
    def replace_tree(
        self, nodes: Iterable["RekordboxPlaylist"]
    ) -> "PlaylistTreeWriteResult":
        """Replace the whole mirror; nodes must arrive parents-first."""
        ...

    @abstractmethod
    def clear(self) -> None:
        """Remove the whole mirror."""
        ...

    @abstractmethod
    def get(self, playlist_id: int) -> Optional["RekordboxPlaylist"]:
        """Return a node by primary key, or None."""
        ...

    @abstractmethod
    def find_by_path(self, rekordbox_path: str) -> Optional["RekordboxPlaylist"]:
        """Return the node at this path, or None; the path is not unique."""
        ...

    @abstractmethod
    def list_all(self) -> List["RekordboxPlaylist"]:
        """Return every node, parents before children, siblings in order."""
        ...

    @abstractmethod
    def children_of(self, playlist_id: Optional[int]) -> List["RekordboxPlaylist"]:
        """Return a node's direct children, or the roots for None."""
        ...

    @abstractmethod
    def track_ids_for(self, playlist_id: int) -> List[int]:
        """Return the library track ids in a playlist, in Rekordbox's order."""
        ...

    @abstractmethod
    def playlist_ids_for_track(self, track_id: int) -> List[int]:
        """Return the playlists a track appears in."""
        ...

    @abstractmethod
    def count(self) -> int:
        """Return the number of nodes, folders included."""
        ...

    @abstractmethod
    def count_playlists(self) -> int:
        """Return the number of playlists: no folders, and not Rekordbox's ROOT."""
        ...

    @abstractmethod
    def count_entries(self) -> int:
        """Return the number of stored track references."""
        ...


class ILibrarySourceRepository(ABC):
    """Interface for the DEC-035 record of the file a library was imported from.

    One row: the library is singular. The write path enforces that rather than
    the schema, so a later release can grow an import history without a
    migration that moves data.
    """

    @abstractmethod
    def replace(self, source: "LibrarySource") -> "LibrarySource":
        """Make this the library's only source record."""
        ...

    @abstractmethod
    def get(self) -> Optional["LibrarySource"]:
        """Return the current source record, or None if nothing was imported."""
        ...

    @abstractmethod
    def clear(self) -> None:
        """Forget where the library came from."""
        ...


class ITrackMarksRepository(ABC):
    """Interface for each track's cue points and beat grid (WAVE-04, DEC-118).

    Copies of Rekordbox's marks, replaced whole by an import, a refresh apply
    and the backfill, and never edited.
    """

    @abstractmethod
    def replace_many(
        self,
        entries: Iterable[Tuple[int, Sequence[Any], Sequence[Any]]],
    ) -> Tuple[int, int]:
        """Replace each ``(track_id, cues, grid)``'s marks, joining a transaction."""
        ...

    @abstractmethod
    def mark_read(self, read_at: str) -> None:
        """Record ``library.marks_read``, joining a transaction."""
        ...

    @abstractmethod
    def get(self, track_id: int) -> "TrackMarks":
        """One track's marks, in order."""
        ...

    @abstractmethod
    def get_many(self, track_ids: Iterable[int]) -> Dict[int, "TrackMarks"]:
        """Each track's marks, keyed by id, in two queries per chunk."""
        ...

    @abstractmethod
    def fingerprints(self) -> Dict[int, bytes]:
        """Every track with marks, to the digest of its marks."""
        ...

    @abstractmethod
    def is_read(self) -> bool:
        """True when this version of the reader has read the library's marks."""
        ...


class IPlayHistoryRepository(ABC):
    """Interface for the record of each read and the play counts it stored (STATS-01).

    Written by an import and a refresh inside their transaction, never edited.
    """

    @abstractmethod
    def has_reads(self) -> bool:
        """True when any import, refresh or seed has been recorded."""
        ...

    @abstractmethod
    def start_read(self, kind: str, read_at: str) -> int:
        """Insert a read with nothing counted yet, joining a transaction."""
        ...

    @abstractmethod
    def finish_read(self, read_id: int, *, tracks: int, changed: int) -> None:
        """Record the library's size and the counts stored, joining a transaction."""
        ...


class IStatisticsRepository(ABC):
    """Interface for the grouped reads the Statistics page is answered from (STATS-02).

    Every read takes a scope as a rule set (empty for the whole library) and,
    for plays since a point, the first read to count from. ``None`` is all time.
    """

    @abstractmethod
    def reads(self) -> List[Tuple[int, str]]:
        """Every read as ``(id, read_at)``, oldest first."""
        ...

    @abstractmethod
    def top_tracks(
        self, scope: "RuleSet", limit: int, from_read: Optional[int]
    ) -> List["PlayedTrack"]:
        """The most played tracks, ties by title and then id."""
        ...

    @abstractmethod
    def top_artists(
        self, scope: "RuleSet", limit: int, from_read: Optional[int]
    ) -> List["PlayedName"]:
        """The artists with the most plays, over artist and remixer credits."""
        ...

    @abstractmethod
    def top_labels(
        self, scope: "RuleSet", limit: int, from_read: Optional[int]
    ) -> List["PlayedName"]:
        """The labels with the most plays, by effective label."""
        ...

    @abstractmethod
    def top_genres(
        self, scope: "RuleSet", limit: int, from_read: Optional[int]
    ) -> List["PlayedName"]:
        """The genres with the most plays, by effective genre."""
        ...

    @abstractmethod
    def top_artists_by_tracks(self, scope: "RuleSet", limit: int) -> List["PlayedName"]:
        """The artists with the most tracks in the scope."""
        ...

    @abstractmethod
    def top_labels_by_tracks(self, scope: "RuleSet", limit: int) -> List["PlayedName"]:
        """The labels with the most tracks in the scope."""
        ...

    @abstractmethod
    def library_totals(self, scope: "RuleSet") -> Tuple[int, int, Optional[float]]:
        """``(total seconds, tracks with a length, average BPM)`` over the scope."""
        ...

    @abstractmethod
    def unplayed(self, scope: "RuleSet") -> Tuple[int, int]:
        """``(never played, unknown)`` among the scope's tracks."""
        ...

    @abstractmethod
    def total(self, scope: "RuleSet") -> int:
        """How many tracks the scope holds (STATS-03)."""
        ...

    @abstractmethod
    def genre_spread(self, scope: "RuleSet") -> Tuple[List[Tuple[str, int]], int]:
        """``(genres, none)``: each effective genre, commonest first, and those with none."""
        ...

    @abstractmethod
    def tempo_spread(self, scope: "RuleSet") -> Tuple[List[Tuple[int, int]], int, int]:
        """``(buckets, none, not_positive)`` by ``floor(bpm + 0.5)``, ascending."""
        ...

    @abstractmethod
    def year_spread(self, scope: "RuleSet") -> Tuple[List[Tuple[int, int]], int, int]:
        """``(buckets, none, not_positive)`` by effective year, ascending."""
        ...

    @abstractmethod
    def rating_spread(self, scope: "RuleSet") -> Tuple[List[Tuple[int, int]], int]:
        """``(stars, unrated)`` by effective rating, ascending."""
        ...

    @abstractmethod
    def month_spread(self, scope: "RuleSet") -> Tuple[List[Tuple[str, int]], int]:
        """``(months, unknown)`` by the month whose text range holds the date."""
        ...

    @abstractmethod
    def present_files(self, scope: "RuleSet") -> List[Tuple[int, str, Optional[int]]]:
        """``(track id, path, size)`` of each scope track the last check found present."""
        ...

    @abstractmethod
    def snapshot(self) -> ContextManager[None]:
        """Run the reads inside it against one snapshot of the library."""
        ...

    @abstractmethod
    def file_states(self, scope: "RuleSet") -> Dict[str, int]:
        """Each file state the scope's tracks are in and how many."""
        ...

    @abstractmethod
    def match_states(self, scope: "RuleSet") -> Dict[str, int]:
        """Each Beatport match state the scope's tracks are in and how many."""
        ...

    @abstractmethod
    def last_checked(self, scope: "RuleSet") -> Optional[str]:
        """When the most recent file check of a scope track's present path was made."""
        ...


class IStatisticsService(ABC):
    """Interface for the numbers behind the Statistics page (STATS-02).

    Each answer carries the rule sets that open what it counted, so a number
    and the Library it opens are one statement.
    """

    @abstractmethod
    def scope_rules(self, scope: "PlaysScope") -> "RuleSet":
        """The rules a scope stands for, or raise if it names nothing."""
        ...

    @abstractmethod
    def plays(
        self,
        *,
        limit: int = 10,
        since: Optional[date] = None,
        utc_offset: Optional[timedelta] = None,
        since_read: Optional[int] = None,
        scope: Optional["PlaysScope"] = None,
    ) -> "PlaysReport":
        """The top tracks, artists and labels, with never played and unknown."""
        ...

    @abstractmethod
    def spreads(self, scope: Optional["PlaysScope"] = None) -> "SpreadsReport":
        """How the scope's tracks spread by genre, tempo, year, date added, rating, loudness."""
        ...

    @abstractmethod
    def health(self, scope: Optional["PlaysScope"] = None) -> "StatisticsHealth":
        """The scope's tracks by file state, Beatport match and analysis."""
        ...


class IMarksBackfillService(ABC):
    """Interface for reading a pre-WAVE-04 library's marks from its source, once."""

    @abstractmethod
    def needed(self) -> bool:
        """True when the marks are unread and the source is unchanged."""
        ...

    @abstractmethod
    def backfill(
        self,
        on_progress: Optional[Callable[[int, int], None]] = None,
        should_cancel: Optional[Callable[[], bool]] = None,
    ) -> "MarksBackfillResult":
        """Read every track's marks from the unchanged source."""
        ...


# The same shapes ``library_import_service`` declares: progress is
# ``(done, total, message)`` and a cancel check answers "stop now?".
LibraryImportProgress = Callable[[int, int, str], None]
LibraryImportCancelCheck = Callable[[], bool]


class ILibraryImportService(ABC):
    """Interface for importing a Rekordbox export into the library.

    Separate from :class:`ILibraryService`, which reads the library: an import
    needs the parser, the playlist mirror and the activity feed, and a search
    endpoint needs none of them.
    """

    @abstractmethod
    def import_rekordbox_xml(
        self,
        xml_path: str,
        on_progress: Optional[LibraryImportProgress] = None,
        should_cancel: Optional[LibraryImportCancelCheck] = None,
    ) -> "ImportSummary":
        """Import an export, returning what the import did."""
        ...

    @abstractmethod
    def current_source(self) -> Optional["LibrarySource"]:
        """Return the file the library was imported from, or None."""
        ...

    @abstractmethod
    def compute_refresh_diff(
        self,
        xml_path: Optional[str] = None,
        detail_limit: int = DEFAULT_DETAIL_LIMIT,
        should_cancel: Optional[LibraryImportCancelCheck] = None,
        force: bool = False,
    ) -> "RefreshDiff":
        """Return what a refresh would change, having changed nothing (DEC-032).

        Answers from the file's recorded state when the export demonstrably has
        not moved since the import; implementations take a ``force`` argument to
        read it anyway.
        """
        ...

    @abstractmethod
    def apply_refresh(
        self,
        diff: "RefreshDiff",
        confirm_references: bool = False,
        on_progress: Optional[LibraryImportProgress] = None,
        should_cancel: Optional[LibraryImportCancelCheck] = None,
    ) -> "RefreshSummary":
        """Apply a previewed diff, deleting what the export dropped (DEC-003)."""
        ...


class IMigrationRunner(ABC):
    """Interface for applying library database schema migrations."""

    @property
    @abstractmethod
    def target_version(self) -> int:
        """Schema version this build of CuePoint expects."""
        ...

    @abstractmethod
    def current_version(self) -> int:
        """Return the database's schema version (0 if no migration applied)."""
        ...

    @abstractmethod
    def pending_migrations(self) -> List["Migration"]:
        """Return migrations not yet applied, in order."""
        ...

    @abstractmethod
    def migrate(self) -> List["Migration"]:
        """Apply all pending migrations, returning those applied."""
        ...


class IPrivacyService(ABC):
    """Interface for privacy preferences and privacy actions (Step 8.4)."""

    @abstractmethod
    def get_preferences(self) -> "PrivacyPreferences":
        """Return the currently persisted privacy preferences."""
        ...

    @abstractmethod
    def set_preferences(self, prefs: "PrivacyPreferences") -> None:
        """Persist the given privacy preferences."""
        ...

    @abstractmethod
    def set_clear_cache_on_exit(self, enabled: bool) -> None:
        """Enable/disable clearing the cache when the application exits."""
        ...

    @abstractmethod
    def set_clear_logs_on_exit(self, enabled: bool) -> None:
        """Enable/disable clearing logs when the application exits."""
        ...

    @abstractmethod
    def apply_exit_policies(self) -> None:
        """Apply configured privacy policies on exit (best-effort; never raises)."""
        ...


class IOnboardingService(ABC):
    """Interface for onboarding state and first-run detection (Step 9.4)."""

    @abstractmethod
    def get_state(self) -> "OnboardingState":
        """Get current persisted onboarding state."""
        ...

    @abstractmethod
    def is_first_run(self) -> bool:
        """Return True if onboarding has never been completed."""
        ...

    @abstractmethod
    def should_show_onboarding(self) -> bool:
        """Return True if onboarding should be shown now."""
        ...

    @abstractmethod
    def mark_first_run_complete(
        self, *, onboarding_version: Optional[str] = None
    ) -> None:
        """Mark onboarding as completed (does not set dismissed)."""
        ...

    @abstractmethod
    def dismiss_onboarding(self, *, dont_show_again: bool) -> None:
        """Dismiss onboarding, optionally never show again."""
        ...

    @abstractmethod
    def reset_onboarding(self) -> None:
        """Reset onboarding state."""
        ...


class ISecurityService(ABC):
    """Interface for security checks and invariants (Step 8.1-8.3)."""

    @abstractmethod
    def validate_https_url(self, url: str) -> "SecurityCheckResult":
        """Validate that the given URL uses HTTPS."""
        ...

    @abstractmethod
    def validate_system_ssl(self) -> "SecurityCheckResult":
        """Check that a default SSL context can be created."""
        ...


class ICheckpointService(ABC):
    """Interface for run checkpointing and resume (Design 5.27, 5.29, 5.30)."""

    @abstractmethod
    def checkpoint_path(self) -> Path:
        """Return the path of the checkpoint file."""
        ...

    @abstractmethod
    def save(
        self,
        run_id: str,
        playlist: str,
        xml_path: str,
        xml_hash: str,
        last_track_index: int,
        last_track_id: str,
        output_paths: Dict[str, str],
    ) -> None:
        """Write checkpoint to disk (atomic write via temp file)."""
        ...

    @abstractmethod
    def load(self) -> Optional["CheckpointData"]:
        """Load checkpoint from disk. Returns None if missing or invalid."""
        ...

    @abstractmethod
    def can_resume(self, checkpoint: "CheckpointData", xml_path: str) -> bool:
        """Return True if the checkpoint is valid for the given XML."""
        ...

    @abstractmethod
    def validate_and_load(self, xml_path: str) -> Optional["CheckpointData"]:
        """Load a checkpoint only if it is resumable for the given XML."""
        ...

    @abstractmethod
    def discard(self) -> None:
        """Delete the checkpoint file."""
        ...

    @abstractmethod
    def exists(self) -> bool:
        """Return True if a checkpoint file exists."""
        ...


class IMatchStatusRepository(ABC):
    """Interface for where playlists stand with matching and saving (G4 2.1, 2.2).

    Reads only: counts of match states and of values not yet in the files.
    """

    @abstractmethod
    def snapshot(self) -> ContextManager[None]:
        """Read everything inside the ``with`` block as of one moment."""
        ...

    @abstractmethod
    def tree(self) -> List["PlaylistNode"]:
        """Return every folder and playlist, for naming the way to each."""
        ...

    @abstractmethod
    def counts(self) -> Tuple[Dict[int, "StatusCounts"], "StatusCounts"]:
        """Return the counts of each playlist that holds a track (by id), and the library's."""
        ...

    @abstractmethod
    def unsaved_value_count(self) -> int:
        """Return how many values (a track and a field each) are not in the files yet."""
        ...

    @abstractmethod
    def last_written(self) -> Dict[int, str]:
        """Return, per playlist, when a value of its tracks last went into a file (ISO)."""
        ...

    @abstractmethod
    def running(
        self, job_id: str
    ) -> Tuple[Dict[int, Tuple[int, int]], Tuple[int, int]]:
        """Return a job's ``(done, total)`` per playlist, and over the library."""
        ...


class IMatchStatusService(ABC):
    """Interface for the playlist list and the Save bar's count (G4 2.1, 2.2)."""

    @abstractmethod
    def playlists(
        self,
        running_job_id: Optional[str] = None,
        scope_playlist_ids: Optional[Sequence[int]] = None,
    ) -> "PlaylistStatuses":
        """Return every playlist's status, and the whole library's.

        Args:
            running_job_id: The active match job, if any.
            scope_playlist_ids: The playlists the job was started for, in the
                order the job works them (the tree order); None or empty when it
                was started for the whole library or for something else. Only
                these are reported as running (the first not finished) or
                queued (the rest), and the whole library is reported as
                running only when there are none.
        """
        ...

    @abstractmethod
    def in_tree_order(self, playlist_ids: Sequence[int]) -> Tuple[int, ...]:
        """Return these playlists in the order the tree lists them, once each."""
        ...
