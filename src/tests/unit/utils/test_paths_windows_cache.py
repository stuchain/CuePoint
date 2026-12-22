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


def test_windows_clear_cache_also_removes_the_old_cache_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "is_windows", lambda: True)
    monkeypatch.setattr(paths_mod, "is_macos", lambda: False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.delenv("CUEPOINT_HOME", raising=False)
    data = AppPaths.data_dir()
    old = [data / name for name in ("artwork", "http_cache", "temp")]
    kept = [data / name for name in ("Logs", "checkpoints", "something-else")]
    for folder in old + kept:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "file.bin").write_bytes(b"x")
    DataDeletionManager.clear_cache()
    assert not any(folder.exists() for folder in old)
    assert all((folder / "file.bin").exists() for folder in kept)
