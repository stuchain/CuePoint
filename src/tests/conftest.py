"""Pytest configuration and shared fixtures."""

import logging
import os
import sys

# Disable update system during tests - avoids timers and network calls that can hang
# on Windows (Design: test stability). PYTEST_CURRENT_TEST is set by pytest, but
# this ensures coverage even when running tests via other entry points.
os.environ.setdefault("CUEPOINT_SKIP_UPDATE_CHECK", "1")

# Add src directory to Python path before any cuepoint imports
# This ensures pytest can find the cuepoint module
_test_dir = os.path.dirname(os.path.abspath(__file__))
_src_dir = os.path.dirname(_test_dir)
if _src_dir not in sys.path:
    sys.path.insert(0, _src_dir)

from typing import Generator  # noqa: E402
from unittest.mock import Mock  # noqa: E402

import pytest  # noqa: E402
from hypothesis import settings  # noqa: E402

from cuepoint.models.beatport_candidate import BeatportCandidate  # noqa: E402
from cuepoint.models.result import TrackResult  # noqa: E402
from cuepoint.models.track import Track  # noqa: E402
from cuepoint.services.interfaces import (  # noqa: E402
    IBeatportService,
    ICacheService,
    IConfigService,
    ILoggingService,
    IMatcherService,
)
from cuepoint.utils.di_container import DIContainer, reset_container  # noqa: E402

# Hypothesis's per-example deadline (200 ms) times the first call too, which pays
# for imports and warm caches: a property test failed on a CI runner at 262 ms
# for its first example and 0.03 ms for the same one again. What the code costs
# is checked by the tests that measure it, not by this default.
settings.register_profile("cuepoint", deadline=None)
settings.load_profile("cuepoint")


@pytest.fixture(autouse=True)
def _fresh_platform_info():
    """Start every test with the platform read from this machine, not cached by another test.

    ``get_platform_info()`` caches its answer for the process. A test that read it while
    ``sys.platform`` was patched left that answer behind, and every later test in the same
    process saw the patched system: off Windows a Windows-only test passed by luck, and on
    Windows the parallel run (DEC-310) failed `is_restricted_location` for Program Files.
    """
    import cuepoint.utils.platform as platform_module

    platform_module._platform_info = None
    yield
    platform_module._platform_info = None


@pytest.fixture(autouse=True)
def _restore_global_settings():
    """Undo any change a test makes to the shared SETTINGS dict.

    ConfigService writes legacy keys straight into ``cuepoint.models.config
    .SETTINGS`` so the matching engine actually sees them. That dict is
    process-wide, so without this a test that sets TRACK_WORKERS or
    EARLY_EXIT_SCORE would silently retune the matcher for every test that runs
    after it — and the resulting failures would land somewhere unrelated.
    """
    from cuepoint.models.config import SETTINGS

    snapshot = dict(SETTINGS)
    yield
    if SETTINGS != snapshot:
        SETTINGS.clear()
        SETTINGS.update(snapshot)


@pytest.fixture(autouse=True)
def _restore_cuepoint_logger():
    """Undo what a test's ``LoggingService`` does to the ``cuepoint`` logger.

    ``LoggingService`` replaces that logger's handlers, sets its level and turns
    its propagation off, all process-wide. Every test that ran after one then had
    ``cuepoint.*`` records stop short of the root logger, where ``caplog``
    listens, so a test asserting a warning failed or passed depending on what
    ran before it.
    """
    logger = logging.getLogger("cuepoint")
    handlers = list(logger.handlers)
    level = logger.level
    propagate = logger.propagate
    yield
    logger.handlers[:] = handlers
    logger.setLevel(level)
    logger.propagate = propagate


@pytest.fixture(autouse=True)
def _forget_search_cooldowns():
    """Start every test with every Beatport search backend up.

    ``data.search_health`` remembers, process-wide, that a backend just failed
    so the next queries skip it. A test that provokes a 403 would otherwise make
    every later test's search fail without asking.
    """
    from cuepoint.data import catalog_search, search_health

    search_health.reset()
    catalog_search.set_provider(None)
    catalog_search.clear_prefetched()
    from cuepoint.services.beatport_token import set_session_token

    set_session_token(None)
    yield
    search_health.reset()
    catalog_search.set_provider(None)
    catalog_search.clear_prefetched()
    search_health.set_clock(__import__("time").monotonic)


@pytest.fixture(scope="session")
def _cuepoint_home_sandbox(tmp_path_factory):
    """One temp directory standing in for the user's real ~/.cuepoint."""
    return tmp_path_factory.mktemp("cuepoint-home")


@pytest.fixture(autouse=True)
def _sandbox_cuepoint_home(_cuepoint_home_sandbox, monkeypatch):
    """Redirect ``CUEPOINT_HOME`` so **subprocesses** are sandboxed too.

    The other two guards monkeypatch functions, which a test that runs the CLI
    with ``subprocess.run`` cannot inherit — and those tests write configuration
    back. A full suite run was leaving ``--max-retries 2``,
    ``--checkpoint-every 25`` and a pytest temporary directory in the real
    ``~/.cuepoint/config.yaml`` of whoever ran it.

    An environment variable is the only seam that crosses a process boundary, so
    this is the half of the guard that the in-process patches structurally
    cannot cover. Subprocesses inherit ``os.environ`` unless a test passes an
    explicit ``env=``; those must build it at call time rather than snapshotting
    ``os.environ`` at import, which happens before any fixture runs.
    """
    monkeypatch.setenv("CUEPOINT_HOME", str(_cuepoint_home_sandbox))
    yield


@pytest.fixture(scope="session")
def _windows_appdata_sandbox(tmp_path_factory):
    """Temp folders standing in for the user's real %APPDATA% and %LOCALAPPDATA%."""
    root = tmp_path_factory.mktemp("appdata")
    return root / "Roaming", root / "Local"


@pytest.fixture(autouse=True)
def _never_touch_the_real_appdata(_windows_appdata_sandbox, monkeypatch):
    """Point %APPDATA% and %LOCALAPPDATA% at temp folders for every test.

    ``CUEPOINT_HOME`` covers ``~/.cuepoint``, but on Windows the cache, the
    artwork thumbnails and the old cache folders live under %LOCALAPPDATA%.
    A test that called Clear cache without redirecting them deleted a real
    user's thumbnails. Tests that need other values still set their own.
    """
    roaming, local = _windows_appdata_sandbox
    roaming.mkdir(parents=True, exist_ok=True)
    local.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    yield


@pytest.fixture(scope="session")
def _user_config_sandbox(tmp_path_factory):
    """One temp location standing in for the user's real config.yaml."""
    return tmp_path_factory.mktemp("cuepoint-config") / "config.yaml"


@pytest.fixture(autouse=True)
def _never_read_the_real_user_config(_user_config_sandbox, monkeypatch):
    """Keep the developer's own configuration out of the test suite.

    ``ConfigService`` defaults to ``~/.cuepoint/config.yaml``, so without this
    every test that builds one reads whatever the person running them happens to
    have configured — matching tuning, privacy flags, paths. Two consequences,
    both of which have bitten:

    - Tests behave differently on a developer's machine than in CI, where no
      such file exists, and the difference is invisible.
    - ``database.path`` set there takes precedence over
      ``default_database_path()``, which is the *only* thing
      :func:`_never_touch_the_real_library_database` redirects — so that guard
      was silently bypassed and the whole suite ran against the user's real
      library database.

    Tests that pass an explicit ``config_file`` are unaffected.
    """
    from cuepoint.services import config_service

    monkeypatch.setattr(
        config_service, "default_config_file", lambda: _user_config_sandbox
    )
    yield


@pytest.fixture(scope="session")
def _library_database_sandbox(tmp_path_factory):
    """One temp location standing in for the user's real database directory.

    Session-scoped deliberately. Creating a directory per test meant thousands
    of them per run, which is pure filesystem churn on Windows and starves the
    handful of tests that spawn subprocesses.
    """
    return tmp_path_factory.mktemp("cuepoint-db") / "cuepoint.db"


@pytest.fixture(autouse=True)
def _never_touch_the_real_library_database(_library_database_sandbox, monkeypatch):
    """Point the default library database away from the user's for every test.

    The database holds the user's library, tags, ratings and match decisions.
    A test that resolves services from the DI container without overriding
    ``database.path`` would otherwise open ``~/.cuepoint/cuepoint.db`` and write
    to it — which has happened, so this is a guard rather than a precaution.

    Tests that pass an explicit path are unaffected, and tests needing an empty
    database of their own should pass one rather than relying on this sandbox.

    This redirects the *default* only. A ``database.path`` in configuration
    still wins, which is why :func:`_never_read_the_real_user_config` keeps the
    user's real configuration out of the suite as well — the two are one guard
    in two halves, and it was incomplete with only this one.
    """
    from cuepoint.services import database_service

    monkeypatch.setattr(
        database_service, "default_database_path", lambda: _library_database_sandbox
    )
    yield


@pytest.fixture(scope="function")
def di_container() -> Generator[DIContainer, None, None]:
    """Create a fresh DI container for each test."""
    reset_container()
    from cuepoint.utils.di_container import get_container

    container = get_container()
    yield container
    reset_container()


@pytest.fixture
def mock_beatport_service() -> Mock:
    """Create a mock Beatport service."""
    mock = Mock(spec=IBeatportService)
    mock.search_tracks.return_value = []
    mock.fetch_track_data.return_value = None
    return mock


@pytest.fixture
def mock_cache_service() -> Mock:
    """Create a mock cache service."""
    mock = Mock(spec=ICacheService)
    mock.get.return_value = None
    mock.set.return_value = None
    mock.clear.return_value = None
    return mock


@pytest.fixture
def mock_logging_service() -> Mock:
    """Create a mock logging service."""
    mock = Mock(spec=ILoggingService)
    return mock


@pytest.fixture
def mock_config_service() -> Mock:
    """Create a mock config service."""
    mock = Mock(spec=IConfigService)
    mock.get.return_value = None
    mock.set.return_value = None
    return mock


@pytest.fixture
def mock_matcher_service() -> Mock:
    """Create a mock matcher service."""
    mock = Mock(spec=IMatcherService)
    mock.find_best_match.return_value = (None, [], [], 0)
    return mock


@pytest.fixture
def sample_track() -> Track:
    """Create a sample Track for testing."""
    return Track(track_id="12345", title="Test Track", artist="Test Artist")


@pytest.fixture
def sample_track_with_remix() -> Track:
    """Create a sample track with remix in title."""
    return Track(
        track_id="12346", title="Test Track (Remixer Remix)", artist="Test Artist"
    )


@pytest.fixture
def sample_beatport_candidate() -> BeatportCandidate:
    """Create a sample Beatport candidate for testing."""
    return BeatportCandidate(
        url="https://www.beatport.com/track/test-track/123456",
        title="Test Track",
        artists="Test Artist",
        key="E Major",
        release_year=2023,
        bpm="128",
        label="Test Label",
        genre="House",  # Note: new model uses "genre" instead of "genres"
        release_name="Test Release",
        release_date="2023-01-01",
        score=95.0,
        title_sim=95,
        artist_sim=100,
        query_index=1,
        query_text="Test Track Test Artist",
        candidate_index=1,
        base_score=90.0,
        bonus_year=2,
        bonus_key=2,
        guard_ok=True,
        reject_reason="",
        elapsed_ms=100,
        is_winner=False,
    )


@pytest.fixture
def sample_beatport_data() -> dict:
    """Create sample Beatport data for testing."""
    return {
        "title": "Test Track",
        "artists": "Test Artist",
        "key": "E Major",
        "year": 2023,
        "bpm": "128",
        "label": "Test Label",
        "genres": "House",
        "release_name": "Test Release",
        "release_date": "2023-01-01",
    }


@pytest.fixture
def sample_track_result() -> TrackResult:
    """Create a sample TrackResult for testing."""
    return TrackResult(
        playlist_index=0,
        title="Test Track",
        artist="Test Artist",
        matched=True,
        beatport_url="https://www.beatport.com/track/test-track/123456",
        beatport_title="Test Track",
        beatport_artists="Test Artist",
        beatport_key="E Major",
        beatport_key_camelot="12B",
        beatport_year="2023",
        beatport_bpm="128",
        beatport_label="Test Label",
        beatport_genres="House",
        candidates=[],  # New model requires candidates field (list of BeatportCandidate)
        candidates_data=[],  # Dict format for backward compatibility
        queries_data=[],  # Dict format for backward compatibility
        match_score=95.0,
        title_sim=95.0,
        artist_sim=100.0,
        confidence="high",
    )


@pytest.fixture
def sample_track_result_unmatched() -> TrackResult:
    """Create a sample unmatched TrackResult for testing."""
    return TrackResult(
        playlist_index=0, title="Unknown Track", artist="Unknown Artist", matched=False
    )


@pytest.fixture
def sample_playlist() -> list[Track]:
    """Create a sample playlist of tracks."""
    return [
        Track(track_id="1", title="Track 1", artist="Artist 1"),
        Track(track_id="2", title="Track 2", artist="Artist 2"),
        Track(track_id="3", title="Track 3", artist="Artist 3"),
    ]


# ============================================================================
# File System Fixtures (Step 7.1)
# ============================================================================

import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402


@pytest.fixture
def temp_dir() -> Generator[Path, None, None]:
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def temp_file(temp_dir: Path) -> Generator[Path, None, None]:
    """Create a temporary file path."""
    file_path = temp_dir / "test_file.txt"
    yield file_path
    if file_path.exists():
        file_path.unlink()


# ============================================================================
# XML Fixtures (Step 7.2)
# ============================================================================


@pytest.fixture
def sample_rekordbox_xml(temp_dir: Path) -> Path:
    """Create a sample Rekordbox XML file."""
    xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
    <PRODUCT Name="rekordbox" Version="6.7.0"/>
    <COLLECTION>
        <TRACK TrackID="1" Name="Test Track 1" Artist="Test Artist 1" BPM="128.0" Key="Am" Genre="House" Year="2024"/>
        <TRACK TrackID="2" Name="Test Track 2" Artist="Test Artist 2" BPM="130.0" Key="C" Genre="Techno" Year="2023"/>
        <TRACK TrackID="3" Name="Test Track 3" Artist="Test Artist 3" BPM="125.0" Key="Dm" Genre="Deep House" Year="2024"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist">
                <TRACK Key="1"/>
                <TRACK Key="2"/>
                <TRACK Key="3"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

    xml_path = temp_dir / "rekordbox.xml"
    xml_path.write_text(xml_content, encoding="utf-8")
    return xml_path


# ============================================================================
# Network Mocking Fixtures (Step 7.1)
# ============================================================================


@pytest.fixture
def mock_beatport_response():
    """Mock Beatport API response."""
    return {
        "tracks": [
            {
                "title": "Test Track",
                "artist": "Test Artist",
                "label": "Test Label",
                "bpm": 128.0,
            }
        ]
    }


@pytest.fixture
def mock_requests_get(mock_beatport_response):
    """Mock requests.get for network tests."""
    from unittest.mock import patch

    with patch("requests.get") as mock_get:
        mock_response = Mock()
        mock_response.json.return_value = mock_beatport_response
        mock_response.status_code = 200
        mock_response.text = "<html>Mock HTML</html>"
        mock_get.return_value = mock_response
        yield mock_get


@pytest.fixture(autouse=True)
def _forget_beatport_genres_failure():
    """Forget a cached Beatport genres failure between tests.

    The cache is process-wide (a minute of "Beatport is down" is meant to
    outlive one Discover request), and every test signs in with the same
    token, so a failure one test provoked would be answered to the next.
    """
    from cuepoint.services.beatport_api import forget_genres_failure

    forget_genres_failure()
    yield
    forget_genres_failure()


@pytest.fixture(autouse=True)
def _forget_discover_picture_misses():
    """Discover's "no picture for this card" memory is per process and keyed by
    run id, which every test database starts again from 1: it must not outlive a test."""
    from cuepoint.services import discovery_service

    discovery_service._ART_MISSES.clear()
    yield
    discovery_service._ART_MISSES.clear()


@pytest.fixture(autouse=True)
def _forget_library_state():
    """The engine's library state is per process (HARDEN-03): one test's must not reach the next.

    It is worked out once and kept, and it holds a hook that watches the database service for
    damage and one that holds the migrations back; a test that provoked either would leave
    them set for every test after it.
    """
    from cuepoint.engine import library_state
    from cuepoint.services import backup_service

    library_state.reset()
    backup_service.LAST_LAUNCH_SKIP = None
    yield
    library_state.reset()
    backup_service.LAST_LAUNCH_SKIP = None
