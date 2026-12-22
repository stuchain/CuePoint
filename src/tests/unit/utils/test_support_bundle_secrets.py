"""Support bundle: the real settings file is read and secrets go at every depth (S2, S4, K3)."""

from __future__ import annotations

import zipfile

import pytest

from cuepoint.services import config_service
from cuepoint.utils.diagnostics import DiagnosticCollector
from cuepoint.utils.support_bundle import SupportBundleGenerator

NESTED = (
    "max_retries: 2\n"
    "incrate:\n"
    "  beatport_access_token: SECRET-TOKEN-1\n"
    "  nested:\n"
    "    - client_secret: SECRET-2\n"
    "      Cookie: SECRET-3\n"
    "  beatport_api_base_url: https://api.beatport.com/v4\n"
)


@pytest.fixture
def real_config(tmp_path, monkeypatch):
    path = tmp_path / "config.yaml"
    path.write_text(NESTED, encoding="utf-8")
    monkeypatch.setattr(config_service, "default_config_file", lambda: path)
    return path


@pytest.mark.parametrize("sanitize", [True, False])
def test_bundle_has_the_real_config_without_any_secret(real_config, tmp_path, sanitize):
    out = tmp_path / "out"
    out.mkdir()
    bundle = SupportBundleGenerator.generate_bundle(out, sanitize=sanitize)
    with zipfile.ZipFile(bundle) as zf:
        text = zf.read("config.yaml").decode("utf-8") + zf.read(
            "diagnostics.json"
        ).decode("utf-8")
    assert "max_retries: 2" in text
    assert "api.beatport.com" in text
    for secret in ("SECRET-TOKEN-1", "SECRET-2", "SECRET-3"):
        assert secret not in text


def test_diagnostics_reads_the_real_config_without_secrets(real_config):
    file_config = DiagnosticCollector.collect_config_info()["file"]
    assert file_config["max_retries"] == 2
    assert "SECRET" not in repr(file_config)


def test_nested_secret_keys_are_redacted():
    out = SupportBundleGenerator._sanitize_config(
        {
            "incrate": {"beatport_access_token": "X", "keep": 1},
            "list": [{"password": "Y"}],
        }
    )
    assert out == {
        "incrate": {"beatport_access_token": "[REDACTED]", "keep": 1},
        "list": [{"password": "[REDACTED]"}],
    }


@pytest.mark.parametrize(
    "line",
    [
        "GET /cb?Token=SECRET123 failed",
        "refresh_token: SECRET123 next",
        "Authorization=SECRET123",
        "ACCESS_TOKEN=SECRET123&x=1",
    ],
)
def test_log_cleaner_redacts_any_case_token(line):
    assert "SECRET123" not in SupportBundleGenerator._sanitize_log_content(line)


def test_log_cleaner_keeps_the_rest_of_the_line():
    out = SupportBundleGenerator._sanitize_log_content("a Token=abc&page=2 done")
    assert "page=2" in out and "abc" not in out


def test_sanitized_bundle_config_holds_no_user_name(real_config, tmp_path):
    real_config.write_text(
        "paths:\n"
        "  output: C:\\Users\\Jane Smith\\Documents\\out\n"
        "  xml: /home/janedoe/collection.xml\n"
        "  recent:\n"
        "    - /Users/janemac/Music/a.xml\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    out.mkdir()
    bundle = SupportBundleGenerator.generate_bundle(out, sanitize=True)
    with zipfile.ZipFile(bundle) as zf:
        text = zf.read("config.yaml").decode("utf-8")
    for name in ("Jane Smith", "janedoe", "janemac"):
        assert name not in text
    assert "collection.xml" in text


@pytest.mark.parametrize(
    "line",
    [
        'config token="SECRET123" loaded',
        "Token='SECRET123'",
        '{"access_token": "SECRET123", "a": 1}',
        "{'refresh_token': 'SECRET123'}",
        "Authorization: Basic SECRET123==",
        "{'Authorization': 'Basic SECRET123'}",
        '{"authorization": "Bearer SECRET123"}',
    ],
)
def test_log_cleaner_redacts_quoted_and_basic_values(line):
    assert "SECRET123" not in SupportBundleGenerator._sanitize_log_content(line)
