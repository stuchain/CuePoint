"""S1: a sanitized bundle's diagnostics.json carries no home path or user name."""

from __future__ import annotations

from pathlib import Path

import pytest

from cuepoint.utils.support_bundle import SupportBundleGenerator


def test_every_string_in_diagnostics_is_cleaned(monkeypatch, tmp_path):
    home = tmp_path / "home" / "alice"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    diagnostics = {
        "logs": {
            "log_directory": f"{home}/Logs",
            "recent_logs": [f"2026 [INFO    ] matched {home}/Music/A - B.mp3"],
        },
        "errors": [{"preview": f"Traceback\n  File {home}/x.py"}],
        "python_executable": f"{home}/venv/bin/python",
        "nested": {"deep": [{"p": "C:\\Users\\Bob\\AppData\\x"}, "/Users/carol/Music"]},
        "count": 3,
    }
    out = SupportBundleGenerator._sanitize_diagnostics(diagnostics)
    text = repr(out)
    assert str(home) not in text
    assert "alice" not in text
    assert "Bob" not in text
    assert "carol" not in text
    assert out["count"] == 3


def test_user_names_after_users_prefix_are_removed():
    out = SupportBundleGenerator._sanitize_log_content(
        "open /Users/dave/Music/a.flac and C:\\Users\\Eve\\Music\\b.flac"
    )
    assert "dave" not in out and "Eve" not in out


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        ("C:\\Users\\John Smith\\Music\\a.flac", "Smith"),
        ("C:/Users/John Smith/Music/a.flac", "Smith"),
        ("/media/alice/USB/a.flac", "alice"),
        ("/run/media/alice/USB/a.flac", "alice"),
        ("/home/bob/Music/a.flac", "bob"),
    ],
)
def test_user_names_with_spaces_slashes_and_linux_mounts_are_removed(raw, secret):
    out = SupportBundleGenerator._sanitize_log_content(f"open {raw} ok")
    assert secret not in out and "John" not in out
    assert out.startswith("open ~")


def test_home_prefix_only_replaces_whole_path_components(monkeypatch):
    # The home as this system spells it: on Windows Path("/srv/zed") is "\\srv\\zed".
    home = str(Path("/srv/zed"))
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: Path(home)))
    monkeypatch.delenv("USERPROFILE", raising=False)
    out = SupportBundleGenerator._sanitize_log_content(f"{home}/a and {home}d/b")
    assert out == f"~/a and {home}d/b"
