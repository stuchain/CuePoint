"""`scripts/ci_mode.py` decides what a desktop or scale run does, from facts the workflow gathers."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_SCRIPT = _ROOT / "scripts" / "ci_mode.py"
SHA = "a" * 40
OTHER = "b" * 40


def _load():
    spec = importlib.util.spec_from_file_location("ci_mode", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ci_mode"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def ci():
    return _load()


def _tags(**named: str) -> str:
    """What `git ls-remote --tags` prints, annotated tags with their peeled line."""
    lines = []
    for name, commit in named.items():
        ref = "refs/tags/v" + name.removeprefix("v").replace("_", ".")
        lines.append(f"{'c' * 40}\t{ref}")
        lines.append(f"{commit}\t{ref}^{{}}")
    return "\n".join(lines) + "\n"


def _mode(ci, **kwargs) -> str:
    facts = dict(
        event="push",
        ref="refs/heads/feature",
        sha=SHA,
        version="1.0.8",
        tags="",
        full=False,
    )
    facts.update(kwargs)
    return ci.mode(**facts)


class TestMode:
    def test_a_push_to_feature_of_an_untagged_version_is_a_candidate(self, ci):
        assert _mode(ci, tags=_tags(v1_0_7=OTHER)) == "candidate"

    def test_a_rerun_after_tagging_this_commit_stays_a_candidate(self, ci):
        assert _mode(ci, tags=_tags(v1_0_8=SHA)) == "candidate"

    def test_a_lightweight_tag_is_read_too(self, ci):
        assert _mode(ci, tags=f"{SHA}\trefs/tags/v1.0.8\n") == "candidate"
        assert _mode(ci, tags=f"{OTHER}\trefs/tags/v1.0.8\n") == "push"

    def test_a_version_tagged_elsewhere_is_an_ordinary_push(self, ci):
        assert _mode(ci, tags=_tags(v1_0_8=OTHER)) == "push"

    def test_a_longer_tag_name_is_not_this_version(self, ci):
        assert _mode(ci, tags=f"{OTHER}\trefs/tags/v1.0.8-test.1\n") == "candidate"

    @pytest.mark.parametrize(
        ("event", "ref"),
        [
            ("push", "refs/heads/phase_19"),
            ("push", "refs/heads/main"),
            ("pull_request", "refs/pull/3/merge"),
            ("workflow_dispatch", "refs/heads/feature"),
        ],
    )
    def test_only_a_push_to_feature_is_a_candidate(self, ci, event, ref):
        assert _mode(ci, event=event, ref=ref) == "push"

    def test_a_dispatch_with_full_is_full(self, ci):
        assert _mode(ci, event="workflow_dispatch", full=True) == "full"

    def test_a_tag_list_that_is_not_one_stops_the_job(self, ci):
        with pytest.raises(ValueError):
            _mode(ci, tags="fatal: could not read from remote repository\n")


class TestTheLegs:
    def test_four_legs_with_runners_and_chips(self, ci):
        assert {k: (v["runner"], v["builder_arch"]) for k, v in ci.LEGS.items()} == {
            "windows-x64": ("windows-latest", ""),
            "linux-x64": ("ubuntu-latest", ""),
            "macos-arm64": ("macos-latest", "--arm64"),
            "macos-x64": ("macos-15-intel", "--x64"),
        }
        assert ci.LEGS["macos-arm64"]["chip"] == "arm64"
        assert ci.LEGS["macos-arm64"]["mac_dir"] == "mac-arm64"
        assert ci.LEGS["macos-x64"]["chip"] == "x64"
        assert ci.LEGS["macos-x64"]["mac_dir"] == "mac"

    @pytest.mark.parametrize(
        ("leg", "mode", "parts", "core"),
        [
            ("linux-x64", "push", 3, False),
            ("windows-x64", "push", 3, False),
            ("macos-arm64", "push", 2, True),
            ("macos-x64", "push", 2, True),
            ("linux-x64", "candidate", 3, False),
            ("windows-x64", "candidate", 3, False),
            ("macos-arm64", "candidate", 2, False),
            ("macos-x64", "candidate", 3, False),
            ("macos-arm64", "full", 2, False),
            ("macos-x64", "full", 3, False),
        ],
    )
    def test_parts_and_core_per_leg_and_mode(self, ci, leg, mode, parts, core):
        out = ci.desktop_outputs(leg, mode)
        assert out["mode"] == mode
        assert out["core"] == ("true" if core else "false")
        (row,) = json.loads(out["leg"])
        assert row == {"leg": leg, **ci.LEGS[leg], "parts": parts}
        others = json.loads(out["others"])
        # A candidate's leg runs no part itself: its parts jobs run every one.
        first = 1 if mode == "candidate" else 2
        assert others == [{**row, "part": n} for n in range(first, parts + 1)]


class TestCommandLine:
    def _run(self, *args: str, tmp_path: Path, tags: str | None = ""):
        file = tmp_path / "tags.txt"
        if tags is not None:
            file.write_text(tags)
        return subprocess.run(
            [sys.executable, str(_SCRIPT), *args, "--tags-file", str(file)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_it_prints_github_output_lines(self, ci, tmp_path):
        done = self._run(
            "desktop",
            "--leg=linux-x64",
            "--event=push",
            "--ref=refs/heads/feature",
            f"--sha={SHA}",
            "--full=false",
            tmp_path=tmp_path,
        )
        assert done.returncode == 0, done.stderr
        out = dict(line.split("=", 1) for line in done.stdout.splitlines())
        assert set(out) == {"mode", "core", "leg", "others"}
        # No tag at all: the version in version.py is unreleased.
        assert out["mode"] == "candidate"

    def test_the_version_comes_from_version_py(self, ci, tmp_path):
        text = (_ROOT / "src" / "cuepoint" / "version.py").read_text(encoding="utf-8")
        assert f'__version__ = "{ci.read_version()}"' in text

    def test_no_tag_list_is_a_failure_not_a_guess(self, tmp_path):
        done = self._run(
            "desktop",
            "--leg=linux-x64",
            "--event=push",
            "--ref=refs/heads/feature",
            f"--sha={SHA}",
            tmp_path=tmp_path,
            tags=None,
        )
        assert done.returncode != 0 and not done.stdout


class TestScalePlan:
    def _plan(self, ci, **kwargs):
        facts = dict(
            event="push",
            ref="refs/heads/feature",
            sha=SHA,
            version="1.0.8",
            tags="",
            above="",
        )
        facts.update(kwargs)
        out = ci.scale_outputs(**facts)
        rows = json.loads(out["matrix"])
        return sorted({(r["leg"], r["half"]) for r in rows}), out["big"], rows

    _ALL = ["linux-x64", "macos-arm64", "macos-x64", "windows-x64"]

    def _halves(self, legs):
        return sorted((leg, half) for leg in legs for half in ("library", "rest"))

    def test_a_candidate_push_measures_linux_and_windows_at_50000(self, ci):
        legs, big, rows = self._plan(ci)
        assert legs == self._halves(["linux-x64", "windows-x64"])
        assert big == "false"
        for row in rows:
            assert {k: row[k] for k in ci.LEGS[row["leg"]]} == ci.LEGS[row["leg"]]

    def test_any_other_push_ends_at_the_plan(self, ci):
        legs, big, _ = self._plan(ci, tags=_tags(v1_0_8=OTHER))
        assert legs == [] and big == "false"
        assert self._plan(ci, ref="refs/heads/phase_19")[0] == []

    def test_the_weekly_run_measures_all_four_and_100000(self, ci):
        legs, big, _ = self._plan(ci, event="schedule", ref="refs/heads/main")
        assert legs == self._halves(self._ALL)
        assert big == "true"

    @pytest.mark.parametrize(("above", "big"), [("true", "true"), ("false", "false")])
    def test_a_dispatch_measures_all_four_and_100000_as_asked(self, ci, above, big):
        legs, got, _ = self._plan(ci, event="workflow_dispatch", above=above)
        assert legs == self._halves(self._ALL)
        assert got == big

    def test_the_command_line(self, tmp_path):
        (tmp_path / "tags.txt").write_text("")
        done = subprocess.run(
            [
                sys.executable,
                str(_SCRIPT),
                "scale",
                "--event=schedule",
                "--ref=refs/heads/main",
                f"--sha={SHA}",
                "--above=",
                f"--tags-file={tmp_path / 'tags.txt'}",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        out = dict(line.split("=", 1) for line in done.stdout.splitlines())
        assert set(out) == {"matrix", "big"}
