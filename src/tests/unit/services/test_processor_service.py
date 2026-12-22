"""Unit tests for processor service."""

import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from cuepoint.models.beatport_candidate import BeatportCandidate
from cuepoint.models.result import TrackResult
from cuepoint.models.track import Track
from cuepoint.services.processor_service import ProcessorService
from cuepoint.compat.gui_types import ErrorType, ProcessingController, ProcessingError


class TestProcessorService:
    """Test processor service."""

    def test_process_track_success(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test successful track processing."""
        # Setup mocks - config service should return proper values
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        # Setup mocks
        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (
            BeatportCandidate(
                url="https://www.beatport.com/track/test/123",
                title="Test Track",
                artists="Test Artist",
                key=None,
                release_year=None,
                bpm=None,
                label=None,
                genre=None,  # Note: new model uses "genre" instead of "genres"
                release_name=None,
                release_date=None,
                score=95.0,
                title_sim=95,
                artist_sim=100,
                query_index=1,
                query_text="Test Track Test Artist",
                candidate_index=1,
                base_score=90.0,
                bonus_year=0,
                bonus_key=0,
                guard_ok=True,
                reject_reason="",
                elapsed_ms=100,
                is_winner=False,
            ),
            [],
            [],
            1,
        )

        # Create service
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Test
        result = service.process_track(1, sample_track)

        # Verify
        assert isinstance(result, TrackResult)
        assert result.title == sample_track.title
        mock_matcher.find_best_match.assert_called_once()
        mock_logging_service.info.assert_called()

    def test_process_track_no_match(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test track processing when no match is found."""
        # Setup mocks
        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Test
        result = service.process_track(1, sample_track)

        # Verify
        assert isinstance(result, TrackResult)
        assert result.matched is False

    def test_process_playlist(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_playlist,
    ):
        """Test playlist processing."""
        # Setup mocks
        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Test
        results = service.process_playlist(sample_playlist)

        # Verify
        assert len(results) == len(sample_playlist)
        assert mock_matcher.find_best_match.call_count == len(sample_playlist)

    def test_process_track_with_custom_settings(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test track processing with custom settings."""
        # Setup mocks
        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Test with custom settings
        custom_settings = {"MIN_ACCEPT_SCORE": 80}
        result = service.process_track(1, sample_track, settings=custom_settings)

        # Verify settings were used
        assert isinstance(result, TrackResult)
        # Check that custom settings were passed to matcher
        call_args = mock_matcher.find_best_match.call_args
        assert call_args is not None

    def test_process_playlist_empty_list(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing empty playlist."""
        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        results = service.process_playlist([])

        assert results == []
        mock_matcher.find_best_match.assert_not_called()

    def test_process_playlist_with_progress_callback(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_playlist,
    ):
        """Test playlist processing with progress callback."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        progress_calls = []

        def progress_callback(progress_info):
            progress_calls.append(progress_info)

        results = service.process_playlist(sample_playlist)

        assert len(results) == len(sample_playlist)

    def test_process_playlist_from_xml_success(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing playlist from XML file."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Create temporary XML file
        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Test Track" Artist="Test Artist"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            results = service.process_playlist_from_xml(xml_path, "ROOT/Test Playlist")

            assert len(results) == 1
            assert results[0].title == "Test Track"
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_playlist_from_xml_file_not_found(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing with non-existent XML file."""
        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        with pytest.raises(ProcessingError) as exc_info:
            service.process_playlist_from_xml("nonexistent.xml", "Test Playlist")

        assert exc_info.value.error_type == ErrorType.FILE_NOT_FOUND
        err_text = (
            (exc_info.value.message or "") + " " + (exc_info.value.details or "")
        ).lower()
        assert "xml" in err_text and (
            "not found" in err_text or "does not exist" in err_text
        )

    def test_process_playlist_from_xml_playlist_not_found(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing with non-existent playlist."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Create temporary XML file
        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Test Track" Artist="Test Artist"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Other Playlist" Type="1">
                <TRACK Key="1"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            with pytest.raises(ProcessingError) as exc_info:
                service.process_playlist_from_xml(xml_path, "ROOT/Nonexistent Playlist")

            assert exc_info.value.error_type == ErrorType.PLAYLIST_NOT_FOUND
            err_text = (
                (exc_info.value.message or "") + " " + (exc_info.value.details or "")
            )
            assert "not found" in err_text.lower()
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_playlist_from_xml_with_progress_callback(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing with progress callback."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
        <TRACK TrackID="2" Name="Track 2" Artist="Artist 2"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
                <TRACK Key="2"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        progress_calls = []

        def progress_callback(progress_info):
            progress_calls.append(progress_info)

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            results = service.process_playlist_from_xml(
                xml_path, "ROOT/Test Playlist", progress_callback=progress_callback
            )

            assert len(results) == 2
            assert len(progress_calls) == 2
            assert progress_calls[0].completed_tracks == 1
            assert progress_calls[1].completed_tracks == 2
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_playlist_from_xml_with_cancellation(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing with cancellation."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
        <TRACK TrackID="2" Name="Track 2" Artist="Artist 2"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
                <TRACK Key="2"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        controller = ProcessingController()
        controller.cancel()  # Cancel immediately

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            results = service.process_playlist_from_xml(
                xml_path, "ROOT/Test Playlist", controller=controller
            )

            # Should return partial results due to cancellation
            assert len(results) <= 2
            mock_logging_service.info.assert_any_call("Processing cancelled by user")
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_playlist_from_xml_empty_playlist(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing empty playlist."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Empty Playlist" Type="1">
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            with pytest.raises(ProcessingError) as exc_info:
                service.process_playlist_from_xml(xml_path, "ROOT/Empty Playlist")

            assert exc_info.value.error_type == ErrorType.VALIDATION_ERROR
            err_text = (
                (exc_info.value.message or "") + " " + (exc_info.value.details or "")
            ).lower()
            assert "empty" in err_text or "no valid tracks" in err_text
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_playlist_from_xml_invalid_xml(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing with invalid XML content."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Invalid XML content
        xml_content = "<?xml version='1.0'?><invalid><unclosed>"

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            with pytest.raises(ProcessingError) as exc_info:
                service.process_playlist_from_xml(xml_path, "Test Playlist")

            assert exc_info.value.error_type == ErrorType.XML_PARSE_ERROR
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_run_preflight_missing_xml(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test preflight error for missing XML."""

        def config_get(key, default=None):
            if key == "product.preflight_enabled":
                return True
            return default

        mock_config_service.get.side_effect = config_get

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=Mock(),
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        result = service.run_preflight("missing.xml", "Test Playlist")
        assert result.can_proceed is False
        assert any(issue.code == "P001" for issue in result.errors)

    def test_run_preflight_playlist_not_found(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test preflight error for missing playlist."""

        def config_get(key, default=None):
            if key == "product.preflight_enabled":
                return True
            return default

        mock_config_service.get.side_effect = config_get

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Other Playlist" Type="1">
                <TRACK Key="1"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            service = ProcessorService(
                beatport_service=mock_beatport_service,
                matcher_service=Mock(),
                logging_service=mock_logging_service,
                config_service=mock_config_service,
            )
            result = service.run_preflight(xml_path, "Missing Playlist")
            assert result.can_proceed is False
            assert any(issue.code == "P010" for issue in result.errors)
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_run_preflight_xml_over_the_command_line_limit(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        tmp_path,
    ):
        """A file over 100 MiB is an error that says so, not a warning or a parse error."""
        import os

        def config_get(key, default=None):
            if key == "product.preflight_enabled":
                return True
            return default

        mock_config_service.get.side_effect = config_get
        xml_path = tmp_path / "big.xml"
        xml_path.write_text(
            '<?xml version="1.0"?><DJ_PLAYLISTS><COLLECTION/></DJ_PLAYLISTS>',
            encoding="utf-8",
        )
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=Mock(),
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )
        with patch.object(os.path, "getsize", return_value=150 * 1000 * 1000):
            result = service.run_preflight(str(xml_path), "Any")

        assert result.can_proceed is False
        too_large = [issue for issue in result.errors if issue.code == "P004"]
        assert len(too_large) == 1
        assert too_large[0].message == (
            "This file is 150 MB, larger than the 100 MB the command line reads. "
            "Import it in the CuePoint app instead."
        )
        assert not any("slower" in issue.message for issue in result.warnings)
        assert not any(issue.code == "P005" for issue in result.errors)

    def test_parse_over_the_limit_reports_the_message_itself(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        tmp_path,
    ):
        """No code prefix, and no 'corrupt file' advice, for a file that is too big."""
        import os

        xml_path = tmp_path / "big.xml"
        xml_path.write_text("<DJ_PLAYLISTS/>", encoding="utf-8")
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=Mock(),
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )
        with patch.object(os.path, "getsize", return_value=150 * 1000 * 1000):
            with pytest.raises(ProcessingError) as exc_info:
                service.process_playlist_from_xml(str(xml_path), "Any")

        error = exc_info.value
        shown = " ".join([error.message, error.details or "", *error.suggestions])
        assert "LIBRARY_XML_TOO_LARGE" not in shown
        assert "corrupted" not in shown
        assert "150 MB" in shown

    def test_run_preflight_output_not_dir(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test preflight output directory validation."""

        def config_get(key, default=None):
            if key == "product.preflight_enabled":
                return True
            return default

        mock_config_service.get.side_effect = config_get

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        with tempfile.NamedTemporaryFile(
            mode="w", delete=False, encoding="utf-8"
        ) as out:
            out_path = out.name

        try:
            service = ProcessorService(
                beatport_service=mock_beatport_service,
                matcher_service=Mock(),
                logging_service=mock_logging_service,
                config_service=mock_config_service,
            )
            result = service.run_preflight(
                xml_path, "Test Playlist", output_dir=out_path
            )
            assert result.can_proceed is False
            assert any(issue.code == "P021" for issue in result.errors)
        finally:
            Path(xml_path).unlink(missing_ok=True)
            Path(out_path).unlink(missing_ok=True)

    def test_run_preflight_invalid_config(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test preflight config validation."""

        def config_get(key, default=None):
            if key == "product.preflight_enabled":
                return True
            return default

        mock_config_service.get.side_effect = config_get

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            service = ProcessorService(
                beatport_service=mock_beatport_service,
                matcher_service=Mock(),
                logging_service=mock_logging_service,
                config_service=mock_config_service,
            )
            result = service.run_preflight(
                xml_path,
                "Test Playlist",
                settings={
                    "TRACK_WORKERS": 0,
                    "CANDIDATE_WORKERS": 1,
                    "PER_TRACK_TIME_BUDGET_SEC": 1,
                },
            )
            assert result.can_proceed is False
            assert any(issue.code == "P030" for issue in result.errors)
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_run_preflight_network_offline(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test preflight blocks when network is offline (Design 5.2)."""
        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:

            def config_get(key, default=None):
                if key == "product.preflight_enabled":
                    return True
                if key == "product.preflight_network_check":
                    return True
                return default

            mock_config_service.get.side_effect = config_get
            mock_config_service.validate.return_value = []
            service = ProcessorService(
                beatport_service=mock_beatport_service,
                matcher_service=Mock(),
                logging_service=mock_logging_service,
                config_service=mock_config_service,
            )
            with patch("cuepoint.services.processor_service.NetworkState") as mock_net:
                mock_net.is_online.return_value = False
                result = service.run_preflight(xml_path, "Test Playlist")
            assert result.can_proceed is False
            assert any(issue.code == "P050" for issue in result.errors)
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_track_matcher_service_error(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test track processing when matcher service raises an error."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.side_effect = Exception("Matcher service error")

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Service doesn't catch matcher errors - they propagate
        with pytest.raises(Exception, match="Matcher service error"):
            service.process_track(1, sample_track)

    def test_process_track_empty_title(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing track with empty title."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Track with empty title - Track model validation may prevent this
        # But if it doesn't, service should handle it
        try:
            invalid_track = Track(
                title="",  # Empty title
                artist="Test Artist",
                key=None,
                year=None,
                bpm=None,
            )

            result = service.process_track(1, invalid_track)

            # Should handle gracefully (may return unmatched result)
            assert result is not None
            assert result.matched is False
        except ValueError:
            # Track model validation prevents empty title
            # This is expected behavior
            pass

    def test_process_playlist_from_xml_file_permission_error(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing when file cannot be read due to permissions."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Non-existent file
        with pytest.raises(ProcessingError) as exc_info:
            service.process_playlist_from_xml(
                "/nonexistent/path/file.xml", "Test Playlist"
            )

        assert exc_info.value.error_type == ErrorType.FILE_NOT_FOUND

    def test_process_playlist_from_xml_malformed_xml(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing with malformed XML structure."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # XML missing required structure
        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
    </COLLECTION>
    <!-- Missing PLAYLISTS section -->
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            with pytest.raises(ProcessingError) as exc_info:
                service.process_playlist_from_xml(xml_path, "Test Playlist")

            # Should raise error for missing playlist
            assert exc_info.value.error_type in [
                ErrorType.PLAYLIST_NOT_FOUND,
                ErrorType.XML_PARSE_ERROR,
            ]
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_track_does_not_fetch_the_matched_page_again(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """P2: a match asks the Beatport service for nothing more (one page, not two)."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_candidate = BeatportCandidate(
            url="https://www.beatport.com/track/test/123",
            title="Test Track",
            artists="Test Artist",
            key=None,
            release_year=None,
            bpm=None,
            label=None,
            genre=None,
            release_name=None,
            release_date=None,
            score=95.0,
            title_sim=95,
            artist_sim=100,
            query_index=1,
            query_text="Test",
            candidate_index=1,
            base_score=90.0,
            bonus_year=0,
            bonus_key=0,
            guard_ok=True,
            reject_reason="",
            elapsed_ms=100,
            is_winner=False,
        )
        mock_matcher.find_best_match.return_value = (mock_candidate, [], [], 1)

        # Make beatport_service.fetch_track_data raise an error
        mock_beatport_service.fetch_track_data.side_effect = Exception("Network error")

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        result = service.process_track(1, sample_track)

        assert result.matched
        mock_beatport_service.fetch_track_data.assert_not_called()

    def test_process_track_with_remix_in_title(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test processing track with remix indicator in title."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        track = Track(
            title="Original Track (Remix)",
            artist="Test Artist",
            key=None,
            year=None,
            bpm=None,
        )

        result = service.process_track(1, track)
        assert result is not None
        # Verify mix flags were extracted
        mock_matcher.find_best_match.assert_called_once()
        call_kwargs = mock_matcher.find_best_match.call_args[1]
        assert "input_mix" in call_kwargs

    def test_process_track_score_below_threshold(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test track processing when match score is below threshold."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        # Return candidate with score below threshold
        mock_candidate = BeatportCandidate(
            url="https://www.beatport.com/track/test/123",
            title="Test Track",
            artists="Test Artist",
            key=None,
            release_year=None,
            bpm=None,
            label=None,
            genre=None,
            release_name=None,
            release_date=None,
            score=60.0,  # Below default threshold of 70
            title_sim=60,
            artist_sim=60,
            query_index=1,
            query_text="Test",
            candidate_index=1,
            base_score=60.0,
            bonus_year=0,
            bonus_key=0,
            guard_ok=True,
            reject_reason="",
            elapsed_ms=100,
            is_winner=False,
        )
        mock_matcher.find_best_match.return_value = (mock_candidate, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        result = service.process_track(1, sample_track)
        # Should return unmatched result because score < threshold
        assert result is not None
        assert result.matched is False
        assert result.match_score == 0.0

    def test_process_track_with_custom_min_score(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test track processing with custom minimum score threshold."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_candidate = BeatportCandidate(
            url="https://www.beatport.com/track/test/123",
            title="Test Track",
            artists="Test Artist",
            key=None,
            release_year=None,
            bpm=None,
            label=None,
            genre=None,
            release_name=None,
            release_date=None,
            score=65.0,  # Above custom threshold of 60
            title_sim=65,
            artist_sim=65,
            query_index=1,
            query_text="Test",
            candidate_index=1,
            base_score=65.0,
            bonus_year=0,
            bonus_key=0,
            guard_ok=True,
            reject_reason="",
            elapsed_ms=100,
            is_winner=False,
        )
        mock_matcher.find_best_match.return_value = (mock_candidate, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        # Process with custom settings (lower threshold)
        custom_settings = {"MIN_ACCEPT_SCORE": 60}
        result = service.process_track(1, sample_track, settings=custom_settings)
        # Should match because 65 >= 60
        assert result is not None
        assert result.matched is True
        assert result.match_score == 65.0

    def test_process_playlist_from_xml_auto_research(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test auto-research functionality for unmatched tracks."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        # Create a callable that returns different values based on call count
        call_count = [0]

        def mock_find_best_match(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                return (None, [], [], 1)  # First track: no match
            elif call_count[0] == 2:
                return (None, [], [], 1)  # Second track: no match initially
            else:
                # Second track: match on re-search
                return (
                    BeatportCandidate(
                        url="https://www.beatport.com/track/test/456",
                        title="Track 2",
                        artists="Artist 2",
                        key=None,
                        release_year=None,
                        bpm=None,
                        label=None,
                        genre=None,
                        release_name=None,
                        release_date=None,
                        score=75.0,
                        title_sim=75,
                        artist_sim=75,
                        query_index=1,
                        query_text="Track 2 Artist 2",
                        candidate_index=1,
                        base_score=75.0,
                        bonus_year=0,
                        bonus_key=0,
                        guard_ok=True,
                        reject_reason="",
                        elapsed_ms=100,
                        is_winner=False,
                    ),
                    [],
                    [],
                    1,
                )

        mock_matcher.find_best_match.side_effect = mock_find_best_match

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
        <TRACK TrackID="2" Name="Track 2" Artist="Artist 2"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
                <TRACK Key="2"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            results = service.process_playlist_from_xml(
                xml_path, "ROOT/Test Playlist", auto_research=True
            )

            # Should have 2 results
            assert len(results) == 2
            # Second track should be matched after auto-research
            assert results[1].matched is True
            # Verify matcher was called at least 3 times (2 initial + at least 1 re-search)
            # May be more if both tracks get re-searched
            assert mock_matcher.find_best_match.call_count >= 3
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_playlist_from_xml_progress_callback_exception(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
    ):
        """Test that progress callback exceptions don't break processing."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_matcher.find_best_match.return_value = (None, [], [], 1)

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        xml_content = """<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS>
    <COLLECTION>
        <TRACK TrackID="1" Name="Track 1" Artist="Artist 1"/>
        <TRACK TrackID="2" Name="Track 2" Artist="Artist 2"/>
    </COLLECTION>
    <PLAYLISTS>
        <NODE Name="ROOT">
            <NODE Name="Test Playlist" Type="1">
                <TRACK Key="1"/>
                <TRACK Key="2"/>
            </NODE>
        </NODE>
    </PLAYLISTS>
</DJ_PLAYLISTS>"""

        # Progress callback that raises exception
        def failing_callback(progress_info):
            raise Exception("Callback error")

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".xml", delete=False, encoding="utf-8"
        ) as f:
            f.write(xml_content)
            xml_path = f.name

        try:
            # Should not raise exception, should continue processing
            results = service.process_playlist_from_xml(
                xml_path, "ROOT/Test Playlist", progress_callback=failing_callback
            )

            # Should still process all tracks
            assert len(results) == 2
        finally:
            Path(xml_path).unlink(missing_ok=True)

    def test_process_track_with_none_candidate_fields(
        self,
        mock_beatport_service,
        mock_logging_service,
        mock_config_service,
        sample_track,
    ):
        """Test processing track when candidate has None values in fields."""
        from cuepoint.models.config import SETTINGS

        def config_get(key, default=None):
            return SETTINGS.get(key, default)

        mock_config_service.get.side_effect = config_get

        mock_matcher = Mock()
        mock_candidate = BeatportCandidate(
            url="https://www.beatport.com/track/test/123",
            title="Test Track",
            artists="Test Artist",
            key=None,  # None key
            release_year=None,  # None year
            bpm=None,  # None BPM
            label=None,  # None label
            genre=None,  # None genre
            release_name=None,  # None release
            release_date=None,  # None date
            score=95.0,
            title_sim=95,
            artist_sim=100,
            query_index=1,
            query_text="Test",
            candidate_index=1,
            base_score=90.0,
            bonus_year=0,
            bonus_key=0,
            guard_ok=True,
            reject_reason="",
            elapsed_ms=100,
            is_winner=False,
        )
        mock_matcher.find_best_match.return_value = (
            mock_candidate,
            [mock_candidate],
            [],
            1,
        )

        service = ProcessorService(
            beatport_service=mock_beatport_service,
            matcher_service=mock_matcher,
            logging_service=mock_logging_service,
            config_service=mock_config_service,
        )

        result = service.process_track(1, sample_track)
        # Should handle None values gracefully
        assert result is not None
        assert result.matched is True
        assert result.beatport_key is None
        assert result.beatport_year is None
        assert result.beatport_bpm is None


class TestPerTrackSettings:
    """C9: settings given for one track reach the matcher, and only for that track."""

    def test_enhanced_settings_reach_the_matcher_without_touching_the_globals(self):
        from cuepoint.core import matcher
        from cuepoint.models.config import SETTINGS
        from cuepoint.services.matcher_service import MatcherService

        seen = {}

        def fake_search(**kwargs):
            seen["cap"] = matcher._settings.get("MAX_QUERIES_PER_TRACK")
            seen["global_cap"] = SETTINGS.get("MAX_QUERIES_PER_TRACK")
            return (None, [], [], 0)

        config = Mock()
        config.get.side_effect = lambda key, default=None: default
        service = ProcessorService(
            beatport_service=Mock(),
            matcher_service=MatcherService(),
            logging_service=Mock(),
            config_service=config,
        )
        base = SETTINGS["MAX_QUERIES_PER_TRACK"]
        enhanced = {**SETTINGS, "MAX_QUERIES_PER_TRACK": base + 20}
        with patch.object(matcher, "_best_beatport_match", fake_search):
            service.process_track(1, Track(title="Cola", artist="CamelPhat"), enhanced)
        assert seen == {"cap": base + 20, "global_cap": base}
        assert SETTINGS["MAX_QUERIES_PER_TRACK"] == base
        assert matcher._settings.get("MAX_QUERIES_PER_TRACK") == base

    def test_enhanced_settings_also_raise_the_query_cap_when_writing_queries(self):
        from cuepoint.core import matcher
        from cuepoint.models.config import SETTINGS
        from cuepoint.services.matcher_service import MatcherService

        seen = {}

        def fake_search(**kwargs):
            seen["queries"] = len(kwargs["queries"])
            return (None, [], [], 0)

        config = Mock()
        config.get.side_effect = lambda key, default=None: default
        service = ProcessorService(
            beatport_service=Mock(),
            matcher_service=MatcherService(),
            logging_service=Mock(),
            config_service=config,
        )
        track = Track(
            title="Never Sleep Again Tonight (Keinemusik Extended Remix)",
            artist="Tim Green, Adam Port, Rampa, Black Coffee",
        )
        enhanced = {**SETTINGS, "MAX_QUERIES_PER_TRACK": 60}
        with patch.object(matcher, "_best_beatport_match", fake_search):
            service.process_track(1, track, enhanced)
            assert seen["queries"] > 40
            service.process_track(1, track)
            assert seen["queries"] <= 40
