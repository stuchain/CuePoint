"""Bughunt U: one malformed section in config.yaml discards every setting, and
the next save (Beatport sign-in, waveform Pause) overwrites the user's file
with defaults.

A YAML section left with no keys (``export:`` after its only key is commented
out) loads as ``None``; ``AppConfig.from_dict`` calls ``.get`` on it, raises,
and ``ConfigService.load`` falls back to ``AppConfig.default()`` for the whole
file. ``waveforms`` alone is guarded with ``or {}``.
"""

from __future__ import annotations

import yaml

from cuepoint.services.config_service import ConfigService

USER_FILE = """\
backup:
  enabled: false
  keep: 12
processing:
  max_concurrent: 2
export:
#  default_format: xlsx
"""


def test_an_empty_section_does_not_discard_the_other_settings(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(USER_FILE, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})

    assert service.config.backup.enabled is False
    assert service.config.backup.keep == 12


def test_a_save_after_a_failed_load_keeps_the_users_settings(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(USER_FILE, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})
    # What set_beatport_token / waveform Pause do.
    service.save()

    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert saved["backup"]["keep"] == 12
    assert saved["backup"]["enabled"] is False


def test_an_unreadable_file_is_kept_and_never_overwritten(tmp_path):
    path = tmp_path / "config.yaml"
    broken = "backup:\n\tkeep: 12\n  enabled: [\n"
    path.write_text(broken, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})
    service.save()

    assert path.read_text(encoding="utf-8") == broken
    assert (tmp_path / "config.yaml.bad").read_text(encoding="utf-8") == broken


def test_a_mistyped_value_skips_only_its_section(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(
        "backup:\n  keep: many\nprivacy:\n  clear_logs_on_exit: true\n",
        encoding="utf-8",
    )

    service = ConfigService(config_file=path, settings={})

    assert service.config.privacy.clear_logs_on_exit is True
