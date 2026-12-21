#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Configuration model classes for Step 5.8.

Structured configuration models using dataclasses for type safety and validation.
These models work alongside the existing SETTINGS dictionary for backward compatibility.
"""

import dataclasses
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


_logger = logging.getLogger(__name__)


@dataclass
class BeatportConfig:
    """Beatport API configuration."""

    base_url: str = "https://www.beatport.com"
    timeout: int = 30
    max_retries: int = 3
    rate_limit_delay: float = 1.0
    connect_timeout: int = 3
    read_timeout: int = 8


@dataclass
class CacheConfig:
    """Cache configuration."""

    enabled: bool = True
    max_size: int = 1000
    ttl_default: int = 3600
    ttl_search: int = 3600
    ttl_track: int = 86400


@dataclass
class ProcessingConfig:
    """Processing configuration."""

    max_concurrent: int = 5
    timeout_per_track: int = 60
    min_confidence: float = 0.0
    max_candidates: int = 10
    track_workers: int = 12
    candidate_workers: int = 15
    per_track_time_budget_sec: int = 45
    max_search_results: int = 50


@dataclass
class ExportConfig:
    """Export configuration."""

    default_format: str = "csv"
    default_directory: Optional[Path] = None
    include_candidates: bool = False


@dataclass
class LoggingConfig:
    """Logging configuration."""

    level: str = "INFO"
    file_enabled: bool = True
    console_enabled: bool = True
    log_dir: Optional[Path] = None
    max_file_size: int = 10 * 1024 * 1024  # 10 MB
    backup_count: int = 5
    verbose: bool = False
    trace: bool = False


@dataclass
class UIConfig:
    """UI configuration."""

    theme: str = "default"
    font_size: int = 10
    window_width: int = 1200
    window_height: int = 800
    remember_window_size: bool = True


@dataclass
class ProductConfig:
    """Product configuration."""

    onboarding_seen: bool = False
    onboarding_dismissed: bool = False
    onboarding_version: Optional[str] = None
    preflight_enabled: bool = False
    preflight_warnings_only: bool = False
    preflight_network_check: bool = True  # Design 5.2: Block if offline
    last_xml_path: str = ""
    last_output_dir: str = ""
    default_playlist: str = ""
    redact_paths_in_logs: bool = True
    # Design 4.48, 4.115: Secure defaults (enforced in update code)
    verify_updates: bool = True
    enforce_https: bool = True


@dataclass
class DatabaseConfig:
    """CuePoint library database configuration.

    The library database is the persistent store for tracks, playlists, match
    decisions and CuePoint-owned metadata.
    """

    # None = use the platform default (~/.cuepoint/cuepoint.db)
    path: Optional[str] = None
    # Seconds SQLite waits for a lock before raising "database is locked".
    busy_timeout_seconds: float = 5.0


@dataclass
class BackupConfig:
    """Library database backup configuration (DEC-009)."""

    # Back up on launch when the database changed since the last backup.
    enabled: bool = True
    # How many backups to retain; older ones are pruned oldest-first.
    keep: int = 5
    # None = <database directory>/backups
    directory: Optional[str] = None


@dataclass
class PrivacyConfig:
    """Privacy preferences (Step 8.4).

    Persisted via ConfigService (``~/.cuepoint/config.yaml``). These control
    optional data deletion performed when the application exits.
    """

    clear_cache_on_exit: bool = False
    clear_logs_on_exit: bool = False


@dataclass
class WaveformsConfig:
    """The library's waveform analysis (WAVE-03, DEC-116).

    ``analysis_paused`` is set by Pause, and by the status strip's Stop, and
    cleared by Resume. It persists, so a paused analysis stays paused across a
    restart; a requested track is still analysed while it is set.
    """

    analysis_paused: bool = False


@dataclass
class RunSummaryConfig:
    """Run summary configuration."""

    write_json: bool = False
    json_path: str = ""


@dataclass
class MatchingConfig:
    """Matching and scoring configuration."""

    min_accept_score: float = 70.0
    early_exit_score: float = 90.0
    early_exit_min_queries: int = 8
    title_weight: float = 0.55
    artist_weight: float = 0.45


@dataclass
class IntegrityConfig:
    """Data integrity and auditability configuration (Design 9)."""

    schema_version: int = 1
    checksums: bool = True
    audit_log: bool = True
    backups: bool = False
    review_only: bool = False


@dataclass
class ReliabilityConfig:
    """Reliability and resilience configuration (Design 5.50, 5.91)."""

    max_retries: int = 3
    timeout_connect: int = 5
    timeout_read: int = 30
    checkpoint_every: int = 50
    resume_enabled: bool = True


@dataclass
class PerformanceConfig:
    """Performance and scalability configuration (Design 6.45, 6.165)."""

    max_workers: int = 8
    max_queries_per_track: int = 6
    cache_max_mb: int = 500
    runtime_max_minutes: int = 120
    progress_throttle_ms: int = 200
    eta_update_every_tracks: int = 50


@dataclass
class TelemetryConfig:
    """Analytics, monitoring, and telemetry configuration (Step 14)."""

    enabled: bool = False  # Opt-in only, default OFF
    endpoint: Optional[str] = None  # HTTPS endpoint for events (None = local only)
    sample_rate: float = 1.0  # 0.0-1.0, fraction of events to send (1.0 = all)


@dataclass
class IncrateConfig:
    """The Beatport token and Discover's defaults, under their historical name.

    The section kept inCrate's name when inCrate retired into Discover
    (DISCOVER-12): renaming it would be a config-key change, and nothing asks
    for one. Discover reads the token, the API settings, the two discovery
    defaults and the playlist name format. The inventory, enrichment and
    browser-login keys are read by nothing any more; they are still accepted,
    so an existing ``config.yaml`` loads, and a user may delete them (DEC-098).
    """

    # Read by nothing since DISCOVER-12 (inCrate's inventory and enrichment).
    inventory_db_path: Optional[str] = None
    enrich_on_first_import: bool = True
    enrichment_delay_seconds: float = 0.5
    # The Beatport API client (DISCOVER-01; DEC-098)
    beatport_api_base_url: str = "https://api.beatport.com/v4"
    beatport_access_token: str = ""
    beatport_api_timeout: int = 30
    # A Discover run's defaults (DISCOVER-05)
    new_releases_days: int = 30
    discovery_genre_ids: List[int] = field(default_factory=list)
    # A Beatport playlist's default name (DISCOVER-06)
    playlist_name_format: str = "short"  # "short" | "iso"
    # Read by nothing since DISCOVER-12: they fed the browser login DEC-099
    # removed.
    beatport_username: str = ""
    beatport_password: str = ""


@dataclass
class AppConfig:
    """Main application configuration.

    This is the root configuration model that contains all sub-configurations.
    It supports loading from multiple sources (file, environment, CLI) with proper precedence.
    """

    beatport: BeatportConfig = field(default_factory=BeatportConfig)
    incrate: IncrateConfig = field(default_factory=IncrateConfig)
    cache: CacheConfig = field(default_factory=CacheConfig)
    processing: ProcessingConfig = field(default_factory=ProcessingConfig)
    export: ExportConfig = field(default_factory=ExportConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    product: ProductConfig = field(default_factory=ProductConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    backup: BackupConfig = field(default_factory=BackupConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    waveforms: WaveformsConfig = field(default_factory=WaveformsConfig)
    run_summary: RunSummaryConfig = field(default_factory=RunSummaryConfig)
    matching: MatchingConfig = field(default_factory=MatchingConfig)
    reliability: ReliabilityConfig = field(default_factory=ReliabilityConfig)
    integrity: IntegrityConfig = field(default_factory=IntegrityConfig)
    performance: PerformanceConfig = field(default_factory=PerformanceConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)

    @classmethod
    def default(cls) -> "AppConfig":
        """Create default configuration.

        Returns:
            AppConfig instance with all default values.
        """
        return cls()

    def to_dict(self) -> Dict[str, Any]:
        """Convert configuration to dictionary.

        Returns:
            Dictionary representation of configuration.
        """
        return {
            "beatport": {
                "base_url": self.beatport.base_url,
                "timeout": self.beatport.timeout,
                "max_retries": self.beatport.max_retries,
                "rate_limit_delay": self.beatport.rate_limit_delay,
                "connect_timeout": self.beatport.connect_timeout,
                "read_timeout": self.beatport.read_timeout,
            },
            "cache": {
                "enabled": self.cache.enabled,
                "max_size": self.cache.max_size,
                "ttl_default": self.cache.ttl_default,
                "ttl_search": self.cache.ttl_search,
                "ttl_track": self.cache.ttl_track,
            },
            "processing": {
                "max_concurrent": self.processing.max_concurrent,
                "timeout_per_track": self.processing.timeout_per_track,
                "min_confidence": self.processing.min_confidence,
                "max_candidates": self.processing.max_candidates,
                "track_workers": self.processing.track_workers,
                "candidate_workers": self.processing.candidate_workers,
                "per_track_time_budget_sec": self.processing.per_track_time_budget_sec,
                "max_search_results": self.processing.max_search_results,
            },
            "export": {
                "default_format": self.export.default_format,
                "default_directory": str(self.export.default_directory)
                if self.export.default_directory
                else None,
                "include_candidates": self.export.include_candidates,
            },
            "logging": {
                "level": self.logging.level,
                "file_enabled": self.logging.file_enabled,
                "console_enabled": self.logging.console_enabled,
                "log_dir": str(self.logging.log_dir) if self.logging.log_dir else None,
                "max_file_size": self.logging.max_file_size,
                "backup_count": self.logging.backup_count,
                "verbose": self.logging.verbose,
                "trace": self.logging.trace,
            },
            "ui": {
                "theme": self.ui.theme,
                "font_size": self.ui.font_size,
                "window_width": self.ui.window_width,
                "window_height": self.ui.window_height,
                "remember_window_size": self.ui.remember_window_size,
            },
            "product": {
                "onboarding_seen": self.product.onboarding_seen,
                "onboarding_dismissed": self.product.onboarding_dismissed,
                "onboarding_version": self.product.onboarding_version,
                "preflight_enabled": self.product.preflight_enabled,
                "preflight_warnings_only": self.product.preflight_warnings_only,
                "preflight_network_check": self.product.preflight_network_check,
                "last_xml_path": self.product.last_xml_path,
                "last_output_dir": self.product.last_output_dir,
                "default_playlist": self.product.default_playlist,
                "redact_paths_in_logs": self.product.redact_paths_in_logs,
                "verify_updates": self.product.verify_updates,
                "enforce_https": self.product.enforce_https,
            },
            "database": {
                "path": self.database.path,
                "busy_timeout_seconds": self.database.busy_timeout_seconds,
            },
            "backup": {
                "enabled": self.backup.enabled,
                "keep": self.backup.keep,
                "directory": self.backup.directory,
            },
            "privacy": {
                "clear_cache_on_exit": self.privacy.clear_cache_on_exit,
                "clear_logs_on_exit": self.privacy.clear_logs_on_exit,
            },
            "waveforms": {
                "analysis_paused": self.waveforms.analysis_paused,
            },
            "run_summary": {
                "write_json": self.run_summary.write_json,
                "json_path": self.run_summary.json_path,
            },
            "matching": {
                "min_accept_score": self.matching.min_accept_score,
                "early_exit_score": self.matching.early_exit_score,
                "early_exit_min_queries": self.matching.early_exit_min_queries,
                "title_weight": self.matching.title_weight,
                "artist_weight": self.matching.artist_weight,
            },
            "reliability": {
                "max_retries": self.reliability.max_retries,
                "timeout_connect": self.reliability.timeout_connect,
                "timeout_read": self.reliability.timeout_read,
                "checkpoint_every": self.reliability.checkpoint_every,
                "resume_enabled": self.reliability.resume_enabled,
            },
            "integrity": {
                "schema_version": self.integrity.schema_version,
                "checksums": self.integrity.checksums,
                "audit_log": self.integrity.audit_log,
                "backups": self.integrity.backups,
                "review_only": self.integrity.review_only,
            },
            "performance": {
                "max_workers": self.performance.max_workers,
                "max_queries_per_track": self.performance.max_queries_per_track,
                "cache_max_mb": self.performance.cache_max_mb,
                "runtime_max_minutes": self.performance.runtime_max_minutes,
                "progress_throttle_ms": self.performance.progress_throttle_ms,
                "eta_update_every_tracks": self.performance.eta_update_every_tracks,
            },
            "telemetry": {
                "enabled": self.telemetry.enabled,
                "endpoint": self.telemetry.endpoint,
                "sample_rate": self.telemetry.sample_rate,
            },
            "incrate": {
                "inventory_db_path": self.incrate.inventory_db_path,
                "enrich_on_first_import": self.incrate.enrich_on_first_import,
                "enrichment_delay_seconds": self.incrate.enrichment_delay_seconds,
                "beatport_api_base_url": self.incrate.beatport_api_base_url,
                "beatport_access_token": self.incrate.beatport_access_token,
                "beatport_api_timeout": self.incrate.beatport_api_timeout,
                "new_releases_days": self.incrate.new_releases_days,
                "discovery_genre_ids": list(self.incrate.discovery_genre_ids),
                "playlist_name_format": self.incrate.playlist_name_format,
                "beatport_username": self.incrate.beatport_username,
                "beatport_password": self.incrate.beatport_password,
            },
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        """Create configuration from a dictionary, one key at a time.

        A key whose value has the wrong type keeps its default; every other key,
        in that section and in the others, is still read. Use
        :meth:`from_dict_with_skipped` to learn what was left out.
        """
        return cls.from_dict_with_skipped(data)[0]

    @classmethod
    def from_dict_with_skipped(
        cls, data: Dict[str, Any]
    ) -> Tuple["AppConfig", Dict[str, Any]]:
        """Like :meth:`from_dict`, and also report what could not be read.

        Returns ``(config, skipped)``. ``skipped`` maps a section name to a dict
        of the keys skipped in it (with the user's original raw values), or to
        the raw section itself when the whole section is not a mapping. An empty
        section (``None``) holds nothing to lose and is not reported.
        """
        config = cls.default()
        skipped: Dict[str, Any] = {}
        if not isinstance(data, dict):
            return config, skipped
        field_names = {f.name for f in dataclasses.fields(cls)}
        for name, section in data.items():
            if not isinstance(name, str) or name not in field_names:
                continue
            try:
                loaded = cls._from_dict_strict({name: section})
            except Exception as error:  # noqa: BLE001 - skip only what is bad
                _logger.warning("Ignoring part of config section %r: %s", name, error)
                if section is None:
                    continue
                if not isinstance(section, dict):
                    skipped[name] = section
                    continue
                good: Dict[Any, Any] = {}
                bad: Dict[Any, Any] = {}
                for key, value in section.items():
                    try:
                        cls._from_dict_strict({name: {key: value}})
                    except Exception as key_error:  # noqa: BLE001
                        _logger.warning(
                            "Ignoring config key %s.%s: %s", name, key, key_error
                        )
                        bad[key] = value
                    else:
                        good[key] = value
                try:
                    loaded = cls._from_dict_strict({name: good})
                except Exception:  # noqa: BLE001 - keys read alone but not together
                    skipped[name] = section
                    continue
                if bad:
                    skipped[name] = bad
            setattr(config, name, getattr(loaded, name))
        return config, skipped

    @classmethod
    def _from_dict_strict(cls, data: Dict[str, Any]) -> "AppConfig":
        """Create configuration from dictionary (raises on a malformed section).

        Args:
            data: Dictionary with configuration values.

        Returns:
            AppConfig instance created from dictionary.
        """
        config = cls.default()

        if "beatport" in data:
            beatport_data = data["beatport"]
            config.beatport = BeatportConfig(
                base_url=beatport_data.get("base_url", config.beatport.base_url),
                timeout=beatport_data.get("timeout", config.beatport.timeout),
                max_retries=beatport_data.get(
                    "max_retries", config.beatport.max_retries
                ),
                rate_limit_delay=beatport_data.get(
                    "rate_limit_delay", config.beatport.rate_limit_delay
                ),
                connect_timeout=beatport_data.get(
                    "connect_timeout", config.beatport.connect_timeout
                ),
                read_timeout=beatport_data.get(
                    "read_timeout", config.beatport.read_timeout
                ),
            )

        if "cache" in data:
            cache_data = data["cache"]
            config.cache = CacheConfig(
                enabled=cache_data.get("enabled", config.cache.enabled),
                max_size=cache_data.get("max_size", config.cache.max_size),
                ttl_default=cache_data.get("ttl_default", config.cache.ttl_default),
                ttl_search=cache_data.get("ttl_search", config.cache.ttl_search),
                ttl_track=cache_data.get("ttl_track", config.cache.ttl_track),
            )

        if "processing" in data:
            processing_data = data["processing"]
            config.processing = ProcessingConfig(
                max_concurrent=processing_data.get(
                    "max_concurrent", config.processing.max_concurrent
                ),
                timeout_per_track=processing_data.get(
                    "timeout_per_track", config.processing.timeout_per_track
                ),
                min_confidence=processing_data.get(
                    "min_confidence", config.processing.min_confidence
                ),
                max_candidates=processing_data.get(
                    "max_candidates", config.processing.max_candidates
                ),
                track_workers=processing_data.get(
                    "track_workers", config.processing.track_workers
                ),
                candidate_workers=processing_data.get(
                    "candidate_workers", config.processing.candidate_workers
                ),
                per_track_time_budget_sec=processing_data.get(
                    "per_track_time_budget_sec",
                    config.processing.per_track_time_budget_sec,
                ),
                max_search_results=processing_data.get(
                    "max_search_results", config.processing.max_search_results
                ),
            )

        if "export" in data:
            export_data = data["export"]
            default_dir = export_data.get("default_directory")
            config.export = ExportConfig(
                default_format=export_data.get(
                    "default_format", config.export.default_format
                ),
                default_directory=Path(default_dir) if default_dir else None,
                include_candidates=export_data.get(
                    "include_candidates", config.export.include_candidates
                ),
            )

        if "logging" in data:
            logging_data = data["logging"]
            log_dir = logging_data.get("log_dir")
            config.logging = LoggingConfig(
                level=logging_data.get("level", config.logging.level),
                file_enabled=logging_data.get(
                    "file_enabled", config.logging.file_enabled
                ),
                console_enabled=logging_data.get(
                    "console_enabled", config.logging.console_enabled
                ),
                log_dir=Path(log_dir) if log_dir else None,
                max_file_size=logging_data.get(
                    "max_file_size", config.logging.max_file_size
                ),
                backup_count=logging_data.get(
                    "backup_count", config.logging.backup_count
                ),
                verbose=logging_data.get("verbose", config.logging.verbose),
                trace=logging_data.get("trace", config.logging.trace),
            )

        if "ui" in data:
            ui_data = data["ui"]
            config.ui = UIConfig(
                theme=ui_data.get("theme", config.ui.theme),
                font_size=ui_data.get("font_size", config.ui.font_size),
                window_width=ui_data.get("window_width", config.ui.window_width),
                window_height=ui_data.get("window_height", config.ui.window_height),
                remember_window_size=ui_data.get(
                    "remember_window_size", config.ui.remember_window_size
                ),
            )

        if "product" in data:
            product_data = data["product"]
            config.product = ProductConfig(
                onboarding_seen=product_data.get(
                    "onboarding_seen", config.product.onboarding_seen
                ),
                onboarding_dismissed=product_data.get(
                    "onboarding_dismissed", config.product.onboarding_dismissed
                ),
                onboarding_version=product_data.get(
                    "onboarding_version", config.product.onboarding_version
                ),
                preflight_enabled=product_data.get(
                    "preflight_enabled", config.product.preflight_enabled
                ),
                preflight_warnings_only=product_data.get(
                    "preflight_warnings_only", config.product.preflight_warnings_only
                ),
                preflight_network_check=product_data.get(
                    "preflight_network_check", config.product.preflight_network_check
                ),
                last_xml_path=product_data.get(
                    "last_xml_path", config.product.last_xml_path
                ),
                last_output_dir=product_data.get(
                    "last_output_dir", config.product.last_output_dir
                ),
                default_playlist=product_data.get(
                    "default_playlist", config.product.default_playlist
                ),
                redact_paths_in_logs=product_data.get(
                    "redact_paths_in_logs", config.product.redact_paths_in_logs
                ),
                verify_updates=product_data.get(
                    "verify_updates", config.product.verify_updates
                ),
                enforce_https=product_data.get(
                    "enforce_https", config.product.enforce_https
                ),
            )

        if "database" in data:
            database_data = data["database"]
            config.database = DatabaseConfig(
                path=database_data.get("path", config.database.path),
                busy_timeout_seconds=float(
                    database_data.get(
                        "busy_timeout_seconds", config.database.busy_timeout_seconds
                    )
                ),
            )

        if "backup" in data:
            backup_data = data["backup"]
            config.backup = BackupConfig(
                enabled=backup_data.get("enabled", config.backup.enabled),
                keep=int(backup_data.get("keep", config.backup.keep)),
                directory=backup_data.get("directory", config.backup.directory),
            )

        if "privacy" in data:
            privacy_data = data["privacy"]
            config.privacy = PrivacyConfig(
                clear_cache_on_exit=privacy_data.get(
                    "clear_cache_on_exit", config.privacy.clear_cache_on_exit
                ),
                clear_logs_on_exit=privacy_data.get(
                    "clear_logs_on_exit", config.privacy.clear_logs_on_exit
                ),
            )

        if "waveforms" in data:
            waveforms_data = data["waveforms"] or {}
            config.waveforms = WaveformsConfig(
                analysis_paused=bool(
                    waveforms_data.get(
                        "analysis_paused", config.waveforms.analysis_paused
                    )
                ),
            )

        if "run_summary" in data:
            run_summary_data = data["run_summary"]
            config.run_summary = RunSummaryConfig(
                write_json=run_summary_data.get(
                    "write_json", config.run_summary.write_json
                ),
                json_path=run_summary_data.get(
                    "json_path", config.run_summary.json_path
                ),
            )

        if "matching" in data:
            matching_data = data["matching"]
            config.matching = MatchingConfig(
                min_accept_score=matching_data.get(
                    "min_accept_score", config.matching.min_accept_score
                ),
                early_exit_score=matching_data.get(
                    "early_exit_score", config.matching.early_exit_score
                ),
                early_exit_min_queries=matching_data.get(
                    "early_exit_min_queries", config.matching.early_exit_min_queries
                ),
                title_weight=matching_data.get(
                    "title_weight", config.matching.title_weight
                ),
                artist_weight=matching_data.get(
                    "artist_weight", config.matching.artist_weight
                ),
            )

        if "reliability" in data:
            rel_data = data["reliability"]
            config.reliability = ReliabilityConfig(
                max_retries=rel_data.get("max_retries", config.reliability.max_retries),
                timeout_connect=rel_data.get(
                    "timeout_connect", config.reliability.timeout_connect
                ),
                timeout_read=rel_data.get(
                    "timeout_read", config.reliability.timeout_read
                ),
                checkpoint_every=rel_data.get(
                    "checkpoint_every", config.reliability.checkpoint_every
                ),
                resume_enabled=rel_data.get(
                    "resume_enabled", config.reliability.resume_enabled
                ),
            )

        if "integrity" in data:
            int_data = data["integrity"]
            config.integrity = IntegrityConfig(
                schema_version=int_data.get(
                    "schema_version", config.integrity.schema_version
                ),
                checksums=int_data.get("checksums", config.integrity.checksums),
                audit_log=int_data.get("audit_log", config.integrity.audit_log),
                backups=int_data.get("backups", config.integrity.backups),
                review_only=int_data.get("review_only", config.integrity.review_only),
            )

        if "performance" in data:
            perf_data = data["performance"]
            config.performance = PerformanceConfig(
                max_workers=perf_data.get(
                    "max_workers", config.performance.max_workers
                ),
                max_queries_per_track=perf_data.get(
                    "max_queries_per_track", config.performance.max_queries_per_track
                ),
                cache_max_mb=perf_data.get(
                    "cache_max_mb", config.performance.cache_max_mb
                ),
                runtime_max_minutes=perf_data.get(
                    "runtime_max_minutes", config.performance.runtime_max_minutes
                ),
                progress_throttle_ms=perf_data.get(
                    "progress_throttle_ms", config.performance.progress_throttle_ms
                ),
                eta_update_every_tracks=perf_data.get(
                    "eta_update_every_tracks",
                    config.performance.eta_update_every_tracks,
                ),
            )

        if "telemetry" in data:
            tel_data = data["telemetry"]
            config.telemetry = TelemetryConfig(
                enabled=tel_data.get("enabled", config.telemetry.enabled),
                endpoint=tel_data.get("endpoint", config.telemetry.endpoint),
                sample_rate=float(
                    tel_data.get("sample_rate", config.telemetry.sample_rate)
                ),
            )

        if "incrate" in data:
            inc_data = data["incrate"]
            config.incrate = IncrateConfig(
                inventory_db_path=inc_data.get(
                    "inventory_db_path", config.incrate.inventory_db_path
                ),
                enrich_on_first_import=inc_data.get(
                    "enrich_on_first_import", config.incrate.enrich_on_first_import
                ),
                enrichment_delay_seconds=float(
                    inc_data.get(
                        "enrichment_delay_seconds",
                        config.incrate.enrichment_delay_seconds,
                    )
                ),
                beatport_api_base_url=inc_data.get(
                    "beatport_api_base_url", config.incrate.beatport_api_base_url
                ),
                beatport_access_token=inc_data.get(
                    "beatport_access_token", config.incrate.beatport_access_token
                ),
                beatport_api_timeout=int(
                    inc_data.get(
                        "beatport_api_timeout", config.incrate.beatport_api_timeout
                    )
                ),
                new_releases_days=int(
                    inc_data.get("new_releases_days", config.incrate.new_releases_days)
                ),
                discovery_genre_ids=[
                    int(x)
                    for x in (
                        inc_data.get(
                            "discovery_genre_ids", config.incrate.discovery_genre_ids
                        )
                        or []
                    )
                    if x is not None
                ],
                playlist_name_format=str(
                    inc_data.get(
                        "playlist_name_format", config.incrate.playlist_name_format
                    )
                    or "short"
                ).strip()
                or "short",
                beatport_username=str(
                    inc_data.get("beatport_username", config.incrate.beatport_username)
                    or ""
                ).strip(),
                beatport_password=str(
                    inc_data.get("beatport_password", config.incrate.beatport_password)
                    or ""
                ).strip(),
            )

        return config
