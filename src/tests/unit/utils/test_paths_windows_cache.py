"""Windows: "Clear cache" must not reach the logs folder (S3)."""

from __future__ import annotations

from cuepoint.utils import paths as paths_mod
from cuepoint.utils.paths import AppPaths
from cuepoint.utils.privacy import DataDeletionManager


def test_windows_cache_dir_is_below_the_data_dir_and_clear_cache_keeps_logs(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(paths_mod, "is_windows", lambda: True)
    monkeypatch.setattr(paths_mod, "is_macos", lambda: False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.delenv("CUEPOINT_HOME", raising=False)
    assert AppPaths.cache_dir() == AppPaths.data_dir() / "cache"
    log = AppPaths.logs_dir() / "cuepoint.log"
    log.write_text("keep", encoding="utf-8")
    DataDeletionManager.clear_cache()
    assert log.exists()
