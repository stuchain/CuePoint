"""Regression: a test's Clear cache deleted real thumbnails under %LOCALAPPDATA%.

``test_logs_clear_and_cache_clear`` redirected ``cache_dir`` but not the old
Windows cache folders, so on a Windows PC it emptied the real
``%LOCALAPPDATA%\\CuePoint\\artwork``. Every test now runs with %APPDATA% and
%LOCALAPPDATA% in a temp folder.
"""

import os
import tempfile
from pathlib import Path

from cuepoint.utils import paths as paths_mod
from cuepoint.utils.paths import AppPaths


def _inside_temp(value: str) -> bool:
    temp = Path(tempfile.gettempdir()).resolve()
    return Path(value).resolve().is_relative_to(temp)


def test_appdata_folders_point_at_temp_during_tests():
    assert _inside_temp(os.environ["APPDATA"])
    assert _inside_temp(os.environ["LOCALAPPDATA"])


def test_windows_old_cache_folders_resolve_inside_temp(monkeypatch):
    monkeypatch.setattr(paths_mod, "is_windows", lambda: True)
    monkeypatch.setattr(paths_mod, "is_macos", lambda: False)
    for folder in AppPaths.legacy_cache_dirs():
        assert _inside_temp(str(folder)), folder
