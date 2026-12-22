#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Output Writer Module - CSV file writing functions

This module handles all CSV file writing, separating I/O from business logic.
All functions take TrackResult objects as input and write CSV files.

Design 6.30, 6.31: Disk I/O optimization - buffered writes, batched writes,
precompute row strings, avoid frequent fsync.
Design 9: Data integrity - schema versioning, run_id, checksums, audit log, backups.
"""

import csv
import gzip
import json
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Set

from cuepoint.models.result import TrackResult
from cuepoint.services.integrity_service import (
    SCHEMA_VERSION,
    compute_sha256,
    create_backup,
    generate_diff_report,
    generate_run_id,
    get_csv_header_lines,
    write_audit_log,
    write_checksum_file,
    write_summary_report,
)
from cuepoint.utils.atomic_write import atomic_file
from cuepoint.utils.spreadsheet_text import csv_safe, csv_text
from cuepoint.utils.utils import with_timestamp

# Design 6.30: Buffer size for large outputs (1MB)
WRITE_BUFFER_SIZE = 1024 * 1024
# Design 6.31: Batch size for precomputed rows
WRITE_BATCH_THRESHOLD = 50


def read_csv_skip_comments(filepath: str, delimiter: str = ",") -> tuple:
    """Read CSV file, skipping # comment lines (Design 9 headers). Returns (fieldnames, rows)."""
    with open(filepath, "r", newline="", encoding="utf-8") as f:
        lines = [line for line in f if not line.strip().startswith("#")]
    if not lines:
        return [], []
    reader = csv.DictReader(lines, delimiter=delimiter)
    return list(reader.fieldnames or []), list(reader)


def _safe_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """A CSV row with formula-like text stored as text; numbers are left alone."""
    return {
        key: value if _is_number(value) else csv_safe(value)
        for key, value in row.items()
    }


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def load_processed_track_keys(csv_path: str) -> Set[tuple]:
    """Load set of (playlist_index, title, artist) from previous run CSV.

    Design 6: Incremental processing - identify already-processed tracks.

    Args:
        csv_path: Path to main results CSV from previous run.

    Returns:
        Set of (playlist_index, original_title, original_artists) tuples.
    """
    keys: Set[tuple] = set()
    path = os.path.abspath(csv_path)
    if not os.path.exists(path) or not os.path.isfile(path):
        return keys
    try:
        _, rows = read_csv_skip_comments(path)
        for row in rows:
            idx = row.get("playlist_index", "")
            title = csv_text(row.get("original_title", ""))
            artist = csv_text(row.get("original_artists", ""))
            try:
                keys.add((int(idx) if idx else 0, title or "", artist or ""))
            except ValueError:
                pass
    except (OSError, csv.Error):
        pass
    return keys


# Try to import openpyxl for Excel export
try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    OPENPYXL_AVAILABLE = True
except ImportError:
    OPENPYXL_AVAILABLE = False


def write_csv_files(
    results: List[TrackResult],
    base_filename: str,
    output_dir: str = "output",
    delimiter: str = ",",
    include_metadata: bool = True,
    file_timestamp: Optional[str] = None,
    run_id: Optional[str] = None,
    run_status: str = "complete",
    checksums: bool = True,
    audit_log: bool = True,
    backups: bool = False,
    summary_report: bool = True,
    diff_report: bool = True,
    review_only: bool = False,
) -> Dict[str, str]:
    """
    Write CSV files with custom delimiter.

    Design 9: Adds schema_version, run_id headers, optional checksums, audit log, backups.

    Args:
        results: List of TrackResult objects
        base_filename: Base filename (timestamp will be added unless file_timestamp provided)
        output_dir: Output directory (default: "output")
        delimiter: CSV delimiter character (default: ",")
        include_metadata: Include metadata columns
        file_timestamp: Optional fixed timestamp for filenames (Design 5.8 checkpointing)
        run_id: Optional run ID for traceability (Design 9.15)
        run_status: complete or partial (Design 9.49)
        checksums: Write SHA256 checksum files (Design 9.18)
        audit_log: Write audit.jsonl with match rationale (Design 9.22)
        backups: Create .bak backup before overwrite (Design 9.17)
        summary_report: Write summary report with confidence distribution (Design 9)
        diff_report: Write diff report comparing input vs output (Design 9)
        review_only: Export only low-confidence tracks (review mode) (Design 9)

    Returns:
        Dictionary mapping file type to file path.

    Raises:
        ValueError: If invalid delimiter provided
    """
    # Validate delimiter
    if delimiter not in [",", ";", "\t", "|"]:
        raise ValueError(f"Invalid delimiter: {delimiter!r}. Must be one of: , ; \\t |")

    # Ensure output_dir is absolute
    output_dir = os.path.abspath(output_dir)
    os.makedirs(output_dir, exist_ok=True)

    # Design 9: Generate or use run_id for traceability
    effective_run_id = run_id or generate_run_id()

    output_files = {}

    # Add timestamp to base filename (fixed for checkpoint resume if file_timestamp provided)
    if file_timestamp:
        base_no_ext = base_filename
        if base_no_ext.endswith((".csv", ".tsv", ".psv")):
            base_no_ext = os.path.splitext(base_no_ext)[0]
        timestamped_filename = f"{base_no_ext}_{file_timestamp}"
    else:
        timestamped_filename = with_timestamp(base_filename)

    # Determine file extension based on delimiter
    ext_map = {",": ".csv", ";": ".csv", "\t": ".tsv", "|": ".psv"}
    extension = ext_map.get(delimiter, ".csv")

    # Remove existing extension if present and add correct one
    if timestamped_filename.endswith((".csv", ".tsv", ".psv")):
        timestamped_filename = os.path.splitext(timestamped_filename)[0]
    timestamped_filename = timestamped_filename + extension

    # Design 9: Create backup before overwrite if requested
    base_path = os.path.join(output_dir, timestamped_filename)
    if backups and os.path.exists(base_path):
        create_backup(base_path)

    # Design 9: Review-only mode - export only low-confidence tracks
    if review_only:
        review_indices = _get_review_indices(results)
        if review_indices:
            review_path = write_review_csv(
                results,
                review_indices,
                timestamped_filename,
                output_dir,
                delimiter=delimiter,
                include_metadata=include_metadata,
            )
            if review_path:
                output_files["review"] = review_path
        if summary_report and results:
            base_no_ext = os.path.splitext(timestamped_filename)[0]
            summary_path = os.path.join(output_dir, f"{base_no_ext}_summary.json")
            write_summary_report(results, summary_path, effective_run_id, output_files)
            output_files["summary"] = summary_path
        return output_files

    # Write main results CSV (with schema headers)
    main_path = write_main_csv(
        results,
        timestamped_filename,
        output_dir,
        delimiter=delimiter,
        include_metadata=include_metadata,
        run_id=effective_run_id,
        run_status=run_status,
    )
    if main_path:
        output_files["main"] = main_path
        # Design 9: Write checksum for main output
        if checksums and results:
            checksum = compute_sha256(main_path)
            write_checksum_file(main_path, checksum)

    # Write candidates CSV (with same delimiter)
    candidates_path = write_candidates_csv(
        results, timestamped_filename, output_dir, delimiter=delimiter
    )
    if candidates_path:
        output_files["candidates"] = candidates_path

    # Write queries CSV (with same delimiter)
    queries_path = write_queries_csv(
        results, timestamped_filename, output_dir, delimiter=delimiter
    )
    if queries_path:
        output_files["queries"] = queries_path

    # Write review CSV (if there are tracks needing review)
    review_indices = _get_review_indices(results)
    if review_indices:
        review_path = write_review_csv(
            results,
            review_indices,
            timestamped_filename,
            output_dir,
            delimiter=delimiter,
            include_metadata=include_metadata,
        )
        if review_path:
            output_files["review"] = review_path

    # Design 9: Write audit log with match rationale per track
    if audit_log and results:
        base_no_ext = os.path.splitext(timestamped_filename)[0]
        audit_path = os.path.join(output_dir, f"{base_no_ext}_audit.jsonl")
        audit_file = write_audit_log(
            results, audit_path, effective_run_id, run_status=run_status
        )
        if audit_file:
            output_files["audit"] = audit_file

    # Design 9: Summary report with confidence distribution and unmatched handling
    if summary_report and results:
        base_no_ext = os.path.splitext(timestamped_filename)[0]
        summary_path = os.path.join(output_dir, f"{base_no_ext}_summary.json")
        write_summary_report(results, summary_path, effective_run_id, output_files)
        output_files["summary"] = summary_path

    # Design 9: Diff report comparing input vs output metadata
    if diff_report and results:
        base_no_ext = os.path.splitext(timestamped_filename)[0]
        diff_path = os.path.join(output_dir, f"{base_no_ext}_diff.json")
        generate_diff_report(results, diff_path, effective_run_id)
        output_files["diff"] = diff_path

    return output_files


def preview_csv_output_paths(
    base_filename: str,
    output_dir: str = "output",
    delimiter: str = ",",
    results: Optional[List[TrackResult]] = None,
    file_timestamp: Optional[str] = None,
) -> Dict[str, str]:
    """
    Preview output file paths without writing (Step 8 - Design 8.9).

    Returns the same structure as write_csv_files but with paths only.
    Used for "preview outputs" step before writing.
    """
    output_dir = os.path.abspath(output_dir)
    ext_map = {",": ".csv", ";": ".csv", "\t": ".tsv", "|": ".psv"}
    extension = ext_map.get(delimiter, ".csv")

    if file_timestamp:
        base_no_ext = base_filename
        if base_no_ext.endswith((".csv", ".tsv", ".psv")):
            base_no_ext = os.path.splitext(base_no_ext)[0]
        timestamped = f"{base_no_ext}_{file_timestamp}"
    else:
        timestamped = with_timestamp(base_filename)
    if timestamped.endswith((".csv", ".tsv", ".psv")):
        timestamped = os.path.splitext(timestamped)[0]
    timestamped = timestamped + extension

    paths = {}
    paths["main"] = os.path.join(output_dir, timestamped)
    paths["candidates"] = os.path.join(
        output_dir, timestamped.replace(extension, f"_candidates{extension}")
    )
    paths["queries"] = os.path.join(
        output_dir, timestamped.replace(extension, f"_queries{extension}")
    )
    if results and _get_review_indices(results):
        paths["review"] = os.path.join(
            output_dir, timestamped.replace(extension, f"_review{extension}")
        )
    # Design 9: Audit log path
    paths["audit"] = os.path.join(
        output_dir, timestamped.replace(extension, "").rstrip(".") + "_audit.jsonl"
    )
    return paths


def write_main_csv(
    results: List[TrackResult],
    base_filename: str,
    output_dir: str = "output",
    delimiter: str = ",",
    include_metadata: bool = True,
    run_id: Optional[str] = None,
    run_status: str = "complete",
) -> Optional[str]:
    """
    Write main results CSV file (one row per track) with custom delimiter.

    Design 9: Adds schema_version, run_id, run_status header lines.

    Args:
        results: List of TrackResult objects
        base_filename: Base filename with timestamp
        output_dir: Output directory
        delimiter: CSV delimiter character (default: ",")
        include_metadata: Include metadata columns
        run_id: Run ID for traceability (Design 9.15)
        run_status: complete or partial (Design 9.49)

    Returns:
        Path to written file, or None if no results

    Raises:
        OSError: If file cannot be written
        ValueError: If invalid delimiter provided
    """
    if not results:
        return None

    # Validate delimiter
    if delimiter not in [",", ";", "\t", "|"]:
        raise ValueError(f"Invalid delimiter: {delimiter!r}. Must be one of: , ; \\t |")

    export_start_time = time.time()

    try:
        # Ensure output directory exists
        output_dir = os.path.abspath(output_dir)
        os.makedirs(output_dir, exist_ok=True)

        filepath = os.path.join(output_dir, base_filename)
        filepath = os.path.abspath(filepath)  # Ensure absolute path
        # Design 5.10 / HARDEN-04: atomic write - temp file beside it, fsync, replace

        fieldnames = _main_csv_fieldnames(include_metadata)

        # Design 9: Schema headers (must be first lines)
        effective_run_id = run_id or generate_run_id()
        header_lines = get_csv_header_lines(
            SCHEMA_VERSION, effective_run_id, run_status
        )

        # Design 6.31: Precompute all rows for batched write
        all_rows = []
        for result in results:
            row_dict = result.to_dict()
            filtered_row = {k: row_dict.get(k, "") for k in fieldnames}
            all_rows.append(_safe_row(filtered_row))

        # Design 6.30: Use larger buffer for large outputs
        buffer_size = WRITE_BUFFER_SIZE if len(results) >= WRITE_BATCH_THRESHOLD else -1

        # Write file and ensure it's fully closed before returning
        try:
            with atomic_file(
                filepath,
                "w",
                newline="",
                encoding="utf-8",
                buffering=buffer_size,
            ) as f:
                # Design 9: Write schema header lines first
                for line in header_lines:
                    f.write(line + "\n")
                writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
                writer.writeheader()
                writer.writerows(all_rows)

            # Verify file actually exists and has content
            if not os.path.exists(filepath):
                return None

            file_size = os.path.getsize(filepath)
            if file_size == 0:
                return None

            # Track performance
            export_duration = time.time() - export_start_time

            # Record export metrics (if performance tracking enabled)
            try:
                from cuepoint.utils.performance import performance_collector

                if hasattr(performance_collector, "record_export"):
                    performance_collector.record_export(
                        format="csv",
                        compressed=False,
                        file_size=file_size,
                        duration=export_duration,
                        track_count=len(results),
                    )
            except (ImportError, AttributeError):
                # Performance tracking not available or method doesn't exist
                pass

            return filepath
        except OSError as e:
            raise OSError(f"Failed to write CSV file: {e}")
    except Exception as e:
        raise RuntimeError(f"CSV export failed: {e}") from e


def _main_csv_fieldnames(include_metadata: bool) -> List[str]:
    """Fieldnames for main CSV (shared by write_main_csv and append_rows_to_main_csv)."""
    fieldnames = [
        "playlist_index",
        "original_title",
        "original_artists",
        "beatport_title",
        "beatport_artists",
        "beatport_key",
        "beatport_key_camelot",
        "beatport_year",
        "beatport_bpm",
        "beatport_url",
        "title_sim",
        "artist_sim",
        "match_score",
        "confidence",
        "search_query_index",
        "search_stop_query_index",
        "candidate_index",
    ]
    if include_metadata:
        fieldnames.extend(
            [
                "beatport_label",
                "beatport_genres",
                "beatport_release",
                "beatport_release_date",
                "beatport_track_id",
            ]
        )
    # Optional: set when source is M3U/M3U8 so sync-from-history can use path-based write
    fieldnames.append("file_path")
    return fieldnames


def append_rows_to_main_csv(
    results: List[TrackResult],
    filepath: str,
    delimiter: str = ",",
    include_metadata: bool = True,
    fsync: bool = True,
) -> Optional[str]:
    """Append result rows to an existing main CSV (Design 5.75, resume). No header written.

    Design 6.30: fsync=False for checkpoint appends to avoid frequent fsync.
    """
    if not results:
        return None
    if delimiter not in [",", ";", "\t", "|"]:
        raise ValueError(f"Invalid delimiter: {delimiter!r}. Must be one of: , ; \\t |")
    path = os.path.abspath(filepath)
    if not os.path.exists(path):
        return None
    fieldnames = _main_csv_fieldnames(include_metadata)
    buffer_size = WRITE_BUFFER_SIZE if len(results) >= WRITE_BATCH_THRESHOLD else -1
    try:
        with open(path, "a", newline="", encoding="utf-8", buffering=buffer_size) as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
            all_rows = []
            for result in results:
                row_dict = result.to_dict()
                filtered_row = {k: row_dict.get(k, "") for k in fieldnames}
                all_rows.append(_safe_row(filtered_row))
            writer.writerows(all_rows)
            f.flush()
            if fsync:
                os.fsync(f.fileno())
        return path
    except OSError:
        return None


def write_candidates_csv(
    results: List[TrackResult],
    base_filename: str,
    output_dir: str = "output",
    delimiter: str = ",",
) -> Optional[str]:
    """
    Write candidates CSV file (all candidates evaluated for all tracks).

    Args:
        results: List of TrackResult objects
        base_filename: Base filename with timestamp
        output_dir: Output directory
        delimiter: CSV delimiter character (default: ",")

    Returns:
        Path to written file, or None if no candidates
    """
    # Collect all candidates from all tracks
    all_candidates = []
    for result in results:
        all_candidates.extend(
            result.candidates_data
        )  # Use candidates_data for dict format

    if not all_candidates:
        return None

    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    # Determine extension based on delimiter
    ext_map = {",": ".csv", ";": ".csv", "\t": ".tsv", "|": ".psv"}
    extension = ext_map.get(delimiter, ".csv")

    # Remove existing extension and add _candidates with correct extension
    base = os.path.splitext(base_filename)[0]
    filepath = os.path.join(output_dir, f"{base}_candidates{extension}")

    # Get fieldnames from first candidate
    fieldnames = list(all_candidates[0].keys())

    with atomic_file(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(map(_safe_row, all_candidates))

    return filepath


def write_queries_csv(
    results: List[TrackResult],
    base_filename: str,
    output_dir: str = "output",
    delimiter: str = ",",
) -> Optional[str]:
    """
    Write queries CSV file (all queries executed for all tracks).

    Args:
        results: List of TrackResult objects
        base_filename: Base filename with timestamp
        output_dir: Output directory
        delimiter: CSV delimiter character (default: ",")

    Returns:
        Path to written file, or None if no queries
    """
    # Collect all queries from all tracks
    all_queries = []
    for result in results:
        all_queries.extend(result.queries_data)  # Use queries_data for dict format

    if not all_queries:
        return None

    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    # Determine extension based on delimiter
    ext_map = {",": ".csv", ";": ".csv", "\t": ".tsv", "|": ".psv"}
    extension = ext_map.get(delimiter, ".csv")

    # Remove existing extension and add _queries with correct extension
    base = os.path.splitext(base_filename)[0]
    filepath = os.path.join(output_dir, f"{base}_queries{extension}")

    # Get fieldnames from first query
    fieldnames = list(all_queries[0].keys())

    with atomic_file(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(map(_safe_row, all_queries))

    return filepath


def write_review_csv(
    results: List[TrackResult],
    review_indices: Set[int],
    base_filename: str,
    output_dir: str = "output",
    delimiter: str = ",",
    include_metadata: bool = True,
) -> Optional[str]:
    """
    Write review CSV file (tracks needing manual review).

    Args:
        results: List of TrackResult objects
        review_indices: Set of playlist indices that need review
        base_filename: Base filename with timestamp
        output_dir: Output directory
        delimiter: CSV delimiter character (default: ",")
        include_metadata: Include metadata columns

    Returns:
        Path to written file, or None if no review tracks
    """
    review_results = [r for r in results if r.playlist_index in review_indices]
    if not review_results:
        return None

    # Determine extension based on delimiter
    ext_map = {",": ".csv", ";": ".csv", "\t": ".tsv", "|": ".psv"}
    extension = ext_map.get(delimiter, ".csv")

    # Remove existing extension and add _review with correct extension
    base = os.path.splitext(base_filename)[0]
    filepath = os.path.join(output_dir, f"{base}_review{extension}")

    # Use same format as main CSV
    fieldnames = [
        "playlist_index",
        "original_title",
        "original_artists",
        "beatport_title",
        "beatport_artists",
        "beatport_key",
        "beatport_key_camelot",
        "beatport_year",
        "beatport_bpm",
        "beatport_url",
        "title_sim",
        "artist_sim",
        "match_score",
        "confidence",
        "search_query_index",
        "search_stop_query_index",
        "candidate_index",
    ]

    # Add metadata columns if requested
    if include_metadata:
        fieldnames.extend(
            [
                "beatport_label",
                "beatport_genres",
                "beatport_release",
                "beatport_release_date",
                "beatport_track_id",
            ]
        )

    with atomic_file(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        for result in review_results:
            row_dict = result.to_dict()
            # Filter to only include requested columns
            filtered_row = {k: row_dict.get(k, "") for k in fieldnames}
            writer.writerow(_safe_row(filtered_row))

    return filepath


def write_review_candidates_csv(
    results: List[TrackResult],
    review_indices: Set[int],
    base_filename: str,
    output_dir: str = "output",
) -> Optional[str]:
    """Write candidates CSV for review tracks only"""
    review_results = [r for r in results if r.playlist_index in review_indices]
    if not review_results:
        return None

    all_candidates = []
    for result in review_results:
        all_candidates.extend(
            result.candidates_data
        )  # Use candidates_data for dict format

    if not all_candidates:
        return None

    base = (
        base_filename.replace(".csv", "")
        if base_filename.endswith(".csv")
        else base_filename
    )
    filepath = os.path.join(output_dir, f"{base}_review_candidates.csv")

    fieldnames = list(all_candidates[0].keys())

    with atomic_file(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(map(_safe_row, all_candidates))

    return filepath


def write_review_queries_csv(
    results: List[TrackResult],
    review_indices: Set[int],
    base_filename: str,
    output_dir: str = "output",
) -> Optional[str]:
    """Write queries CSV for review tracks only"""
    review_results = [r for r in results if r.playlist_index in review_indices]
    if not review_results:
        return None

    all_queries = []
    for result in review_results:
        all_queries.extend(result.queries_data)  # Use queries_data for dict format

    if not all_queries:
        return None

    base = (
        base_filename.replace(".csv", "")
        if base_filename.endswith(".csv")
        else base_filename
    )
    filepath = os.path.join(output_dir, f"{base}_review_queries.csv")

    fieldnames = list(all_queries[0].keys())

    with atomic_file(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(map(_safe_row, all_queries))

    return filepath


def _get_review_indices(results: List[TrackResult]) -> Set[int]:
    """
    Determine which tracks need review based on score and match quality.

    Review criteria (from old code):
    - Score < 70
    - Artist similarity < 50 (if artists present)
    - No match found
    """
    review_indices = set()

    for result in results:
        needs_review = False

        # Check score
        if result.match_score is not None and result.match_score < 70:
            needs_review = True

        # Held by the matcher for a person to look at (score capped under auto-accept)
        reason = getattr(result.best_match, "reject_reason", "") or ""
        if reason.startswith("review_"):
            needs_review = True

        # Check artist similarity (if artists present)
        if result.artist and result.artist.strip():
            if result.artist_sim is not None and result.artist_sim < 50:
                needs_review = True

        # Check if no match
        if not result.matched or not (result.beatport_url or "").strip():
            needs_review = True

        if needs_review:
            review_indices.add(result.playlist_index)

    return review_indices


def write_json_file(
    results: List[TrackResult],
    file_path: str,
    playlist_name: str = "",
    include_candidates: bool = False,
    include_queries: bool = False,
    include_metadata: bool = True,
    include_processing_info: bool = False,
    compress: bool = False,
    settings: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Write results to JSON file with enhanced options.

    Args:
        results: List of TrackResult objects
        file_path: Full path to output JSON file
        playlist_name: Name of playlist (for metadata)
        include_candidates: Whether to include candidates data
        include_queries: Whether to include queries data
        include_metadata: Include full metadata (genres, labels, etc.)
        include_processing_info: Include processing information
        compress: Compress output using gzip
        settings: Processing settings to include (if include_processing_info is True)

    Returns:
        Path to written file

    Raises:
        OSError: If file cannot be written (permissions, disk full, etc.)
        ValueError: If invalid parameters provided
    """
    # Start performance tracking
    export_start_time = time.time()

    try:
        # Determine if compression is needed based on file extension
        if file_path.endswith(".gz"):
            compress = True
            # Remove .gz extension for base filename
            if file_path.endswith(".json.gz"):
                base_file_path = file_path[:-3]  # Remove .gz
            else:
                base_file_path = file_path[:-3]
        else:
            base_file_path = file_path

        # Ensure directory exists
        output_dir = (
            os.path.dirname(base_file_path) if os.path.dirname(base_file_path) else "."
        )
        os.makedirs(output_dir, exist_ok=True)

        # Build JSON structure
        json_data = {
            "version": "1.0",
            "generated": datetime.now().isoformat(),
            "total_tracks": len(results),
            "matched_tracks": sum(1 for r in results if r.matched),
            "tracks": [],
        }

        # Add processing info if requested
        if include_processing_info:
            json_data["processing_info"] = {
                "timestamp": datetime.now().isoformat(),
                "settings": settings or {},
                "export_format": "json",
                "compressed": compress,
            }

        # Add track data
        for result in results:
            track_data = {
                "playlist_index": result.playlist_index,
                "title": result.title,
                "artist": result.artist or "",
                "matched": result.matched,
            }

            if result.matched and result.beatport_url:
                track_data["match"] = {
                    "beatport_title": result.beatport_title or "",
                    "beatport_artists": result.beatport_artists or "",
                    "beatport_url": result.beatport_url,
                    "match_score": (
                        float(result.match_score)
                        if result.match_score is not None
                        else None
                    ),
                    "confidence": result.confidence or "unknown",
                    "key": result.beatport_key or "",
                    "bpm": (
                        int(result.beatport_bpm)
                        if result.beatport_bpm and result.beatport_bpm.isdigit()
                        else None
                    ),
                    "year": (
                        int(result.beatport_year)
                        if result.beatport_year and result.beatport_year.isdigit()
                        else None
                    ),
                }

                # Include full metadata if requested
                if include_metadata:
                    track_data["match"]["metadata"] = {
                        "label": result.beatport_label or "",
                        "genres": [
                            g.strip()
                            for g in (result.beatport_genres or "").split(",")
                            if g.strip()
                        ],
                        "release": result.beatport_release or "",
                        "release_date": result.beatport_release_date or "",
                        "key_camelot": result.beatport_key_camelot or "",
                        "beatport_track_id": result.beatport_track_id or "",
                    }
                    # Also include scores in metadata section
                    track_data["match"]["scores"] = {
                        "match_score": (
                            float(result.match_score)
                            if result.match_score is not None
                            else None
                        ),
                        "title_sim": (
                            float(result.title_sim)
                            if result.title_sim is not None
                            else None
                        ),
                        "artist_sim": (
                            float(result.artist_sim)
                            if result.artist_sim is not None
                            else None
                        ),
                    }

            # Add candidates if available.
            # Only dict-shaped candidates are readable here; results from the
            # matching pipeline hold BeatportCandidate objects in .candidates
            # (their dict form lives in .candidates_data under different keys),
            # and calling .get() on those raised AttributeError.
            if include_candidates and result.candidates:
                track_data["candidates"] = [
                    {
                        "title": c.get("beatport_title", ""),
                        "artists": c.get("beatport_artists", ""),
                        "url": c.get("beatport_url", ""),
                        "score": c.get("match_score", 0),
                    }
                    for c in result.candidates[:10]  # Top 10 candidates
                    if isinstance(c, dict)
                ]

            # Add queries if requested
            if include_queries and result.queries:
                track_data["queries"] = result.queries

            json_data["tracks"].append(track_data)

        # Determine final filename
        final_filepath = file_path
        if compress and not final_filepath.endswith(".gz"):
            final_filepath = final_filepath + ".gz"

        # Serialize to JSON
        json_str = json.dumps(json_data, indent=2, ensure_ascii=False)

        # Write to file (with compression if requested)
        try:
            if compress:
                with atomic_file(final_filepath, "wb") as raw:
                    with gzip.GzipFile(fileobj=raw, mode="wb") as zipped:
                        zipped.write(json_str.encode("utf-8"))
            else:
                with atomic_file(final_filepath, "w", encoding="utf-8") as f:
                    f.write(json_str)
        except OSError as e:
            raise OSError(f"Failed to write export file: {e}")

        # Track performance
        export_duration = time.time() - export_start_time
        file_size = os.path.getsize(final_filepath)

        # Record export metrics (if performance tracking enabled)
        try:
            from cuepoint.utils.performance import performance_collector

            if hasattr(performance_collector, "record_export"):
                performance_collector.record_export(
                    format="json",
                    compressed=compress,
                    file_size=file_size,
                    duration=export_duration,
                    track_count=len(results),
                )
        except (ImportError, AttributeError):
            # Performance tracking not available or method doesn't exist
            pass

        return final_filepath

    except Exception as e:
        # Log error and re-raise with context
        raise RuntimeError(f"JSON export failed: {e}") from e


def write_excel_file(
    results: List[TrackResult], file_path: str, playlist_name: str = ""
) -> str:
    """
    Write results to Excel file (.xlsx).

    Args:
        results: List of TrackResult objects
        file_path: Full path to output Excel file
        playlist_name: Name of playlist (for sheet name)

    Returns:
        Path to written file

    Raises:
        ImportError: If openpyxl is not installed
    """
    if not OPENPYXL_AVAILABLE:
        raise ImportError(
            "openpyxl is required for Excel export. "
            "Install it with: pip install openpyxl"
        )

    os.makedirs(
        os.path.dirname(file_path) if os.path.dirname(file_path) else ".", exist_ok=True
    )

    # Create workbook
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = (
        playlist_name[:31] if playlist_name else "Results"
    )  # Excel sheet name limit

    # Define headers
    headers = [
        "Index",
        "Title",
        "Artist",
        "Matched",
        "Beatport Title",
        "Beatport Artist",
        "Score",
        "Confidence",
        "Key",
        "BPM",
        "Year",
        "Label",
        "Genres",
        "Release",
        "URL",
    ]

    # Write headers with styling
    header_fill = PatternFill(
        start_color="366092", end_color="366092", fill_type="solid"
    )
    header_font = Font(bold=True, color="FFFFFF")

    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # Write data rows
    for row_idx, result in enumerate(results, start=2):
        ws.cell(row=row_idx, column=1, value=result.playlist_index)
        ws.cell(row=row_idx, column=2, value=result.title)
        ws.cell(row=row_idx, column=3, value=result.artist or "")
        ws.cell(row=row_idx, column=4, value="Yes" if result.matched else "No")
        ws.cell(row=row_idx, column=5, value=result.beatport_title or "")
        ws.cell(row=row_idx, column=6, value=result.beatport_artists or "")
        ws.cell(
            row=row_idx,
            column=7,
            value=float(result.match_score) if result.match_score is not None else None,
        )
        ws.cell(row=row_idx, column=8, value=result.confidence or "")
        ws.cell(
            row=row_idx,
            column=9,
            value=result.beatport_key_camelot or result.beatport_key or "",
        )
        ws.cell(
            row=row_idx,
            column=10,
            value=(
                int(result.beatport_bpm)
                if result.beatport_bpm and result.beatport_bpm.isdigit()
                else None
            ),
        )
        ws.cell(
            row=row_idx,
            column=11,
            value=(
                int(result.beatport_year)
                if result.beatport_year and result.beatport_year.isdigit()
                else None
            ),
        )
        ws.cell(row=row_idx, column=12, value=result.beatport_label or "")
        ws.cell(row=row_idx, column=13, value=result.beatport_genres or "")
        ws.cell(row=row_idx, column=14, value=result.beatport_release or "")
        ws.cell(row=row_idx, column=15, value=result.beatport_url or "")

        # Color code matched/unmatched rows
        if result.matched:
            fill = PatternFill(
                start_color="E8F5E9", end_color="E8F5E9", fill_type="solid"
            )
        else:
            fill = PatternFill(
                start_color="FFEBEE", end_color="FFEBEE", fill_type="solid"
            )

        for col_idx in range(1, len(headers) + 1):
            ws.cell(row=row_idx, column=col_idx).fill = fill

    # Auto-adjust column widths
    for col_idx, header in enumerate(headers, start=1):
        column_letter = get_column_letter(col_idx)
        max_length = len(header)
        for row_idx in range(2, len(results) + 2):
            cell_value = ws.cell(row=row_idx, column=col_idx).value
            if cell_value:
                max_length = max(max_length, len(str(cell_value)))
        ws.column_dimensions[column_letter].width = min(max_length + 2, 50)

    # Save workbook
    try:
        with atomic_file(file_path, "wb") as handle:
            wb.save(handle)
    except Exception as e:
        raise OSError(f"Failed to write Excel file: {e}") from e
    finally:
        try:
            wb.close()
        except Exception:
            pass

    return file_path


def write_performance_report(
    stats, base_filename: str, output_dir: str = "output"
) -> str:
    """
    Generate and save performance report to file

    Args:
        stats: PerformanceStats object
        base_filename: Base filename for the report
        output_dir: Output directory (default: "output")

    Returns:
        Path to the generated report file
    """
    from collections import defaultdict

    # Ensure output directory exists
    os.makedirs(output_dir, exist_ok=True)

    # Generate report text
    report_lines = []
    report_lines.append("=" * 80)
    report_lines.append("CuePoint Performance Analysis Report")
    report_lines.append("=" * 80)
    report_lines.append(f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    report_lines.append("")

    # Overall Statistics
    report_lines.append("Overall Performance:")
    report_lines.append(f"  Total tracks processed: {stats.total_tracks}")
    report_lines.append(
        f"  Matched tracks: {stats.matched_tracks} ({stats.match_rate():.1f}%)"
    )
    report_lines.append(f"  Unmatched tracks: {stats.unmatched_tracks}")
    report_lines.append(
        f"  Total processing time: {_format_time_for_report(stats.total_time)}"
    )
    report_lines.append(
        f"  Average time per track: {_format_time_for_report(stats.average_time_per_track())}"
    )
    report_lines.append("")

    # Query Statistics
    report_lines.append("Query Performance:")
    report_lines.append(f"  Total queries executed: {len(stats.query_metrics)}")
    report_lines.append(
        f"  Average time per query: {_format_time_for_report(stats.average_time_per_query())}"
    )
    report_lines.append("")

    # Query Type Breakdown
    by_type = defaultdict(
        lambda: {"count": 0, "total_time": 0.0, "total_candidates": 0}
    )
    for query in stats.query_metrics:
        qtype = query.query_type
        by_type[qtype]["count"] += 1
        by_type[qtype]["total_time"] += query.execution_time
        by_type[qtype]["total_candidates"] += query.candidates_found

    report_lines.append("Query Performance by Type:")
    for qtype, data in sorted(by_type.items()):
        avg_time = data["total_time"] / data["count"] if data["count"] > 0 else 0.0
        avg_candidates = (
            data["total_candidates"] / data["count"] if data["count"] > 0 else 0.0
        )
        report_lines.append(f"  {qtype.replace('_', ' ').title()}:")
        report_lines.append(f"    Count: {data['count']}")
        report_lines.append(f"    Avg time: {_format_time_for_report(avg_time)}")
        report_lines.append(f"    Avg candidates: {avg_candidates:.1f}")
    report_lines.append("")

    # Cache Statistics
    report_lines.append("Cache Performance:")
    report_lines.append(f"  Cache hits: {stats.cache_stats['hits']}")
    report_lines.append(f"  Cache misses: {stats.cache_stats['misses']}")
    report_lines.append(f"  Hit rate: {stats.cache_hit_rate():.1f}%")
    report_lines.append("")

    # Slowest Tracks
    slowest = sorted(stats.track_metrics, key=lambda t: t.total_time, reverse=True)[:10]
    report_lines.append("Slowest Tracks (Top 10):")
    for track in slowest:
        title_preview = track.track_title[:60]
        time_str = _format_time_for_report(track.total_time)
        report_lines.append(
            f"  {title_preview}: {time_str} ({track.total_queries} queries)"
        )
    report_lines.append("")

    # Bottleneck Analysis
    bottlenecks = _identify_bottlenecks(stats)
    if bottlenecks:
        report_lines.append("Performance Bottlenecks:")
        for bottleneck in bottlenecks:
            report_lines.append(f"  • {bottleneck}")
        report_lines.append("")

    # Write to file
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{base_filename}_performance_{timestamp}.txt"
    filepath = os.path.join(output_dir, filename)

    with atomic_file(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))

    return filepath


def _format_time_for_report(seconds: float) -> str:
    """Format time in seconds to human-readable string for reports"""
    if seconds < 1.0:
        return f"{seconds * 1000:.0f}ms"
    elif seconds < 60.0:
        return f"{seconds:.2f}s"
    else:
        minutes = int(seconds // 60)
        secs = seconds % 60
        return f"{minutes}m {secs:.1f}s"


def _identify_bottlenecks(stats) -> List[str]:
    """Identify performance bottlenecks"""
    bottlenecks = []

    # Check query times
    avg_query_time = stats.average_time_per_query()
    if avg_query_time > 5.0:
        bottlenecks.append(f"Slow queries (avg {avg_query_time:.1f}s per query)")

    # Check cache hit rate
    hit_rate = stats.cache_hit_rate()
    if hit_rate < 30.0 and stats.cache_stats["misses"] > 10:
        bottlenecks.append(f"Low cache hit rate ({hit_rate:.1f}%)")

    # Check track processing time
    avg_track_time = stats.average_time_per_track()
    if avg_track_time > 60.0:
        bottlenecks.append(
            f"Slow track processing (avg {avg_track_time:.1f}s per track)"
        )

    # Check match rate
    match_rate = stats.match_rate()
    if match_rate < 50.0 and stats.total_tracks > 10:
        bottlenecks.append(f"Low match rate ({match_rate:.1f}%)")

    return bottlenecks
