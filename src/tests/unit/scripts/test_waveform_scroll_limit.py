"""The 5,000-row scroll check's limit per machine (DEC-234, DEC-231).

GitHub's Apple Silicon runner is judged at 100 ms of the app's own work; Windows, Linux and a
Mac outside CI at 50 ms; GitHub's Intel runner only records. Nothing here runs the spec.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_SPEC = (
    Path(__file__).resolve().parents[4]
    / "apps"
    / "desktop-electron"
    / "e2e"
    / "waveformPlaces.spec.ts"
)


@pytest.fixture(scope="module")
def spec() -> str:
    return _SPEC.read_text(encoding="utf-8")


def _constant(spec: str, name: str) -> str:
    found = re.search(rf"^const {name} =\s*([^;]+);", spec, re.MULTILINE)
    assert found, f"no const {name}"
    return " ".join(found.group(1).split())


def test_the_100_ms_limit_is_for_the_apple_silicon_ci_runner_only(spec):
    assert _constant(spec, "ARM_MAC_RUNNER") == (
        'Boolean(process.env.CI) && process.platform === "darwin" '
        '&& process.arch === "arm64"'
    )
    assert _constant(spec, "APP_WORK_LIMIT_MS") == "ARM_MAC_RUNNER ? 100 : 50"


def test_the_intel_runner_still_only_records(spec):
    assert _constant(spec, "INTEL_MAC_RUNNER") == (
        'Boolean(process.env.CI) && process.platform === "darwin" '
        '&& process.arch === "x64"'
    )
    branch = spec.split("if (INTEL_MAC_RUNNER) {", 1)[1].split("} else {", 1)[0]
    assert "annotations.push" in branch and "expect(" not in branch


def test_the_app_work_is_judged_against_the_limit(spec):
    judged = re.search(r"const appOver = [^;]+;", spec)
    assert judged
    assert "report.appWork[index] > APP_WORK_LIMIT_MS" in judged.group(0)
    assert "expect(appOver).toEqual([]);" in spec


def test_the_title_and_the_header_name_both_limits(spec):
    title = next(
        line
        for line in spec.splitlines()
        if "scrolling 5,000 rows" in line and "test(" in line
    )
    assert "50 ms" in title and "100 ms" in title and "Apple Silicon" in title
    header = spec.split("*/", 1)[0]
    assert "50 ms" in header and "100 ms" in header and "Apple Silicon" in header
