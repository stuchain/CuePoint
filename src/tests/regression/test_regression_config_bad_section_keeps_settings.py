"""Bughunt U: one malformed section in config.yaml discards every setting, and
the next save (Beatport sign-in, waveform Pause) overwrites the user's file
with defaults.

A YAML section left with no keys (``export:`` after its only key is commented
out) loads as ``None``; ``AppConfig.from_dict`` calls ``.get`` on it, raises,
and ``ConfigService.load`` falls back to ``AppConfig.default()`` for the whole
file. ``waveforms`` alone is guarded with ``or {}``.
"""

from __future__ import annotations

import pytest
import yaml

from cuepoint.exceptions.cuepoint_exceptions import ConfigurationError
from cuepoint.models.config_models import AppConfig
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
    with pytest.raises(ConfigurationError, match="could not be read"):
        service.save()

    assert path.read_text(encoding="utf-8") == broken
    assert (tmp_path / "config.yaml.bad").read_text(encoding="utf-8") == broken


MISTYPED = """\
database:
  path: /music/lib.db
  busy_timeout_seconds: five
incrate:
  beatport_access_token: SECRET
  new_releases_days: 7d
privacy:
  clear_logs_on_exit: true
"""


def test_a_mistyped_value_skips_only_its_key(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(MISTYPED, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})

    assert service.config.privacy.clear_logs_on_exit is True
    assert str(service.config.database.path) == "/music/lib.db"
    assert service.config.incrate.beatport_access_token == "SECRET"
    # The bad keys keep their defaults.
    assert service.config.database.busy_timeout_seconds == (
        AppConfig.default().database.busy_timeout_seconds
    )
    assert (
        service.config.incrate.new_releases_days
        == AppConfig.default().incrate.new_releases_days
    )


def test_a_save_keeps_the_other_keys_and_the_bad_raw_values(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(MISTYPED, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})
    service.set("backup.keep", 9)
    service.save()

    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert saved["database"]["path"] == "/music/lib.db"
    assert saved["database"]["busy_timeout_seconds"] == "five"
    assert saved["incrate"]["beatport_access_token"] == "SECRET"
    assert saved["incrate"]["new_releases_days"] == "7d"
    assert saved["privacy"]["clear_logs_on_exit"] is True
    assert saved["backup"]["keep"] == 9
    # A copy of the file as the user wrote it is kept.
    assert (tmp_path / "config.yaml.bad").read_text(encoding="utf-8") == MISTYPED


def test_a_value_set_after_load_replaces_the_bad_raw_value(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(MISTYPED, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})
    service.set("incrate.new_releases_days", 14)
    service.save()

    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert saved["incrate"]["new_releases_days"] == 14
    assert saved["database"]["busy_timeout_seconds"] == "five"


def test_from_dict_with_skipped_reports_what_it_left_out():
    config, skipped = AppConfig.from_dict_with_skipped(
        {"backup": {"keep": "many", "enabled": False}, "ui": "dark", "export": None}
    )

    assert config.backup.enabled is False
    assert skipped == {"backup": {"keep": "many"}, "ui": "dark"}


def test_from_dict_ignores_names_that_are_not_sections():
    config = AppConfig.from_dict({"to_dict": {"x": 1}, "default": 3})

    assert config == AppConfig.default()


@pytest.mark.parametrize("text", ["just a string\n", "- a\n- b\n", "42\n"])
def test_a_file_that_is_not_a_mapping_counts_as_a_failed_load(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")

    service = ConfigService(config_file=path, settings={})
    with pytest.raises(ConfigurationError):
        service.save()

    assert path.read_text(encoding="utf-8") == text
    assert (tmp_path / "config.yaml.bad").exists()


def test_the_save_error_does_not_promise_a_copy_that_was_not_kept(
    tmp_path, monkeypatch
):
    path = tmp_path / "config.yaml"
    path.write_text("backup:\n\tkeep: 12\n  enabled: [\n", encoding="utf-8")
    monkeypatch.setattr(ConfigService, "_keep_bad_copy", lambda self: False)

    service = ConfigService(config_file=path, settings={})
    with pytest.raises(ConfigurationError) as caught:
        service.save()

    assert "config.yaml.bad" not in caught.value.message
