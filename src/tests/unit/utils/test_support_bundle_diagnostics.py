"""S1: a sanitized bundle's diagnostics.json carries no home path or user name."""

from __future__ import annotations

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
