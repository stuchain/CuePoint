"""`scripts/e2e_parts.py` splits the end-to-end specs into parts of about equal time.

The workflow gives each part's paths to Playwright, so what matters is that no spec is lost or run
twice: the parts are disjoint, their union is every spec Playwright would run, and each printed path
matches that one spec only.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_SCRIPT = _ROOT / "scripts" / "e2e_parts.py"
_TIMINGS = _ROOT / "scripts" / "e2e_timings.json"
_DESKTOP = _ROOT / "apps" / "desktop-electron"
_LEGS = ("windows-x64", "linux-x64", "macos-arm64", "macos-x64")
#: The number of parts each leg's suite runs in (`scripts/ci_mode.py`, PARTS).
_PARTS = {"linux-x64": 3, "windows-x64": 3, "macos-arm64": 2, "macos-x64": 3}


def _load():
    spec = importlib.util.spec_from_file_location("e2e_parts", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def parts():
    return _load()


@pytest.fixture(scope="module")
def timings() -> dict:
    return json.loads(_TIMINGS.read_text(encoding="utf-8"))


def _playwright_specs() -> list[str]:
    """`testDir: ./e2e`, `testMatch: **/*.spec.ts`, `testIgnore: **/capture/**`."""
    return sorted(
        path.relative_to(_DESKTOP).as_posix()
        for path in (_DESKTOP / "e2e").rglob("*.spec.ts")
        if "capture" not in path.relative_to(_DESKTOP).parts
    )


def _split(parts, leg: str, n: int, **kwargs) -> list[list[str]]:
    return [parts.part(leg, i, n, **kwargs) for i in range(1, n + 1)]


def test_the_timings_are_not_ignored_by_git():
    # `*.json` is ignored as user output: without an exception the runners would have no timings.
    assert (
        "!scripts/e2e_timings.json"
        in (_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    )


def test_the_config_still_says_what_the_script_mirrors():
    config = (_DESKTOP / "playwright.config.ts").read_text(encoding="utf-8")
    assert 'testDir: "./e2e",' in config
    assert 'testIgnore: ["**/capture/**"],' in config
    assert 'testMatch: "**/*.spec.ts",' in config


def test_it_finds_every_spec_playwright_would_run(parts):
    found = parts.find_specs()
    assert found == _playwright_specs()
    assert "e2e/smoke.spec.ts" in found and len(found) > 50


@pytest.mark.parametrize("leg", _LEGS)
@pytest.mark.parametrize("n", [1, 2, 3, 4])
@pytest.mark.parametrize("without", [False, True])
def test_the_parts_are_disjoint_and_together_are_every_spec(parts, leg, n, without):
    split = _split(parts, leg, n, without_dom_only=without)
    every = [path for part in split for path in part]
    assert len(every) == len(set(every))
    assert sorted(every) == _playwright_specs()
    assert all(split)


def test_each_path_as_playwright_reads_it_matches_that_spec_only():
    # Playwright reads a file argument as a case-insensitive regular expression.
    every = _playwright_specs() + [
        path.relative_to(_DESKTOP).as_posix()
        for path in (_DESKTOP / "e2e" / "capture").rglob("*.ts")
    ]
    for path in _playwright_specs():
        matched = [o for o in every if re.search(path, "/x/" + o, re.IGNORECASE)]
        assert matched == [path]


@pytest.mark.parametrize("leg", _LEGS)
def test_the_parts_the_workflow_runs_take_about_the_same_time(parts, timings, leg):
    n = _PARTS[leg]
    without = leg != "linux-x64"
    weights = parts.weights(leg, timings, parts.find_specs(), without_dom_only=without)
    totals = [
        sum(weights[s] for s in part)
        for part in _split(parts, leg, n, without_dom_only=without)
    ]
    totals[0] += timings["part_1_extra"][leg]
    assert max(totals) <= 1.1 * sum(totals) / n, totals


@pytest.mark.parametrize("leg", _LEGS)
def test_the_packed_parts_are_equal_with_none_given_extra(parts, timings, leg):
    n = _PARTS[leg]
    weights = parts.weights(leg, timings, parts.find_specs())
    split = _split(parts, leg, n, packed=True)
    totals = [sum(weights[s] for s in part) for part in split]
    assert max(totals) <= 1.1 * sum(totals) / n, totals
    assert sorted(s for part in split for s in part) == _playwright_specs()


def test_the_command_line_splits_packed_parts(parts):
    done = _run("--leg", "macos-x64", "--part", "1/3", "--packed")
    assert done.returncode == 0, done.stderr
    assert done.stdout.decode().splitlines() == parts.part(
        "macos-x64", 1, 3, packed=True
    )


def test_longest_first_into_the_lightest_part(parts):
    weights = {"e2e/a": 5, "e2e/b": 4, "e2e/c": 3, "e2e/d": 3, "e2e/e": 3}
    assert parts.split(weights, 2) == [["e2e/a", "e2e/d"], ["e2e/b", "e2e/c", "e2e/e"]]


def test_part_1_gets_fewer_specs_for_the_packaging_it_also_does(parts):
    weights = {"e2e/a": 9, "e2e/b": 5, "e2e/c": 4, "e2e/d": 4, "e2e/e": 2}
    split = parts.split(weights, 2, part_1_extra=10)
    assert split == [["e2e/c", "e2e/d"], ["e2e/a", "e2e/b", "e2e/e"]]


def test_the_split_does_not_depend_on_the_order_it_is_given(parts):
    weights = {f"e2e/{i:02}": i % 4 for i in range(20)}
    backwards = dict(reversed(list(weights.items())))
    assert parts.split(weights, 3) == parts.split(backwards, 3)


def test_a_spec_with_no_timing_gets_the_median_and_is_not_dropped(parts):
    data = {"legs": {"linux-x64": {"a.spec.ts": 1, "b.spec.ts": 3, "c.spec.ts": 100}}}
    specs = [f"e2e/{n}.spec.ts" for n in ("a", "b", "c", "new")]
    weights = parts.weights("linux-x64", data, specs)
    assert weights["e2e/new.spec.ts"] == 3
    split = parts.split(weights, 2)
    assert sorted(split[0] + split[1]) == specs


def test_a_dom_only_spec_weighs_nothing_where_it_is_left_out(parts, timings):
    specs = parts.find_specs()
    for leg in _LEGS:
        whole = parts.weights(leg, timings, specs)
        left = parts.weights(leg, timings, specs, without_dom_only=True)
        assert whole["e2e/a11y.spec.ts"] > 100
        assert left["e2e/a11y.spec.ts"] == 0
        assert {s: v for s, v in whole.items() if "a11y" not in s} == {
            s: v for s, v in left.items() if "a11y" not in s
        }


def test_the_dom_only_list_is_the_specs_tagged_so(timings):
    tagged = [
        path.removeprefix("e2e/")
        for path in _playwright_specs()
        if 'tag: "@dom-only"' in (_DESKTOP / path).read_text(encoding="utf-8")
    ]
    assert timings["dom_only"] == tagged


def test_every_leg_has_timings(timings):
    assert set(timings["legs"]) == set(_LEGS)
    for leg in _LEGS:
        assert len(timings["legs"][leg]) > 50
        assert all(v >= 0 for v in timings["legs"][leg].values())


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *args], capture_output=True, check=False
    )


def test_it_prints_one_path_per_line_with_no_carriage_return(parts):
    # Windows runs the workflow step in bash: a CR would stay on each path.
    done = _run("--leg", "windows-x64", "--part", "2/3")
    assert done.returncode == 0, done.stderr
    assert b"\r" not in done.stdout
    assert done.stdout.decode().splitlines() == parts.part("windows-x64", 2, 3)


@pytest.mark.parametrize(
    "args",
    [
        ("--leg", "beos", "--part", "1/2"),
        ("--leg", "linux-x64", "--part", "0/2"),
        ("--leg", "linux-x64", "--part", "3/2"),
        ("--leg", "linux-x64", "--part", "2"),
        ("--leg", "linux-x64", "--part", "500/500"),
    ],
)
def test_a_wrong_request_fails_and_prints_no_path(args):
    done = _run(*args)
    assert done.returncode != 0 and done.stdout == b""


#: What a Mac runs on an ordinary push: the player, sound and the waveform's playback, windows and
#: the shell, files (import, export, backups), sign-in, crashes and the engine's lifetime.
_CORE = {
    "backups.spec.ts",
    "beatportSignIn.spec.ts",
    "crash.spec.ts",
    "engineLifetime.spec.ts",
    "engineStartup.spec.ts",
    "libraryImport.spec.ts",
    "libraryPlayback.spec.ts",
    "libraryRecovery.spec.ts",
    "libraryRefresh.spec.ts",
    "playback.spec.ts",
    "playerAudio.spec.ts",
    "playerBar.spec.ts",
    "playerFailures.spec.ts",
    "playerOrder.spec.ts",
    "playerQueue.spec.ts",
    "playerQueuePanel.spec.ts",
    "rekordboxExport.spec.ts",
    "shell.spec.ts",
    "smoke.spec.ts",
    "trackMarks.spec.ts",
    "unicodePaths.spec.ts",
    "waveformDetail.spec.ts",
}


class TestTheMacCoreSpecs:
    def test_every_listed_spec_exists_and_the_rest_are_named(self, parts, timings):
        core = timings["core"]
        names = [s.removeprefix("e2e/") for s in parts.find_specs()]
        missing = sorted(set(core) - set(names))
        assert not missing, f"core specs that do not exist: {missing}"
        assert core == sorted(set(core))
        left_out = sorted(set(names) - set(core))
        print("Specs a Mac push does not run (the nightly and candidates do):")
        print("\n".join(f"  {name}" for name in left_out))
        assert left_out

    def test_the_areas_the_list_covers(self, timings):
        assert set(timings["core"]) == _CORE

    @pytest.mark.parametrize("leg", ["macos-arm64", "macos-x64"])
    def test_the_parts_of_a_core_run_are_the_core_specs_once(self, parts, leg):
        split = _split(parts, leg, 2, core=True, without_dom_only=True)
        every = [path for part in split for path in part]
        assert sorted(every) == sorted(f"e2e/{name}" for name in _CORE)
        assert all(split), "given no file, Playwright would run everything"

    def test_no_part_is_left_empty_by_a_heavy_packaging_job(self, parts):
        weights = {"e2e/a": 3, "e2e/b": 2, "e2e/c": 1}
        assert parts.split(weights, 2, part_1_extra=100) == [
            ["e2e/c"],
            ["e2e/a", "e2e/b"],
        ]

    def test_a_core_spec_that_is_gone_stops_the_run(self, parts, monkeypatch):
        monkeypatch.setattr(parts, "find_specs", lambda: ["e2e/smoke.spec.ts"])
        with pytest.raises(ValueError, match="backups.spec.ts"):
            parts.part("macos-arm64", 1, 1, core=True)

    def test_the_command_line_names_what_it_leaves_out(self):
        done = subprocess.run(
            [sys.executable, str(_SCRIPT), "--leg=macos-x64", "--part=1/1", "--core"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert sorted(done.stdout.splitlines()) == sorted(f"e2e/{n}" for n in _CORE)
        assert "a11y.spec.ts" in done.stderr
