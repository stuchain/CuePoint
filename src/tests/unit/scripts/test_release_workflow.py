"""Tests for the release workflows (DIST-04, DEC-170, DEC-177, DEC-178).

Nothing here runs a workflow; it reads the YAML and holds the order and the
rules that make a tag publish a release safely: gate, collect the files `feature`'s
runs built, check the Macs, draft, upload, and only then publish. A release never builds.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
_WORKFLOWS = _REPO_ROOT / ".github" / "workflows"

pytestmark = pytest.mark.unit


def _load(name: str) -> dict:
    data = yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as the boolean True.
    if True in data:
        data["on"] = data.pop(True)
    return data


@pytest.fixture(scope="module")
def release() -> dict:
    return _load("release.yml")


_CALLERS = (
    "desktop-windows.yml",
    "desktop-linux.yml",
    "desktop-macos-arm64.yml",
    "desktop-macos-x64.yml",
)


@pytest.fixture(scope="module")
def build_workflow() -> dict:
    return _load("desktop-leg.yml")


def _runs(job: dict) -> str:
    return "\n".join(s.get("run", "") for s in job["steps"])


def _gh_steps(job: dict) -> list:
    """The steps that make the release; the website redeploy after it is not one (SITE-13)."""
    return [s for s in job["steps"] if "gh release" in s.get("run", "")]


def _index(text: str, needle: str) -> int:
    assert needle in text, f"{needle!r} not found"
    return text.index(needle)


class TestMirrorWorkflow:
    def test_runs_on_each_re_pin_and_by_hand_and_is_serialised(self):
        wf = _load("mirror-player-sidecar.yml")
        assert wf["on"] == {
            "push": {
                "branches": ["main", "feature"],
                "paths": ["scripts/player_sidecar_manifest.json"],
            },
            "workflow_dispatch": None,
        }
        assert wf["concurrency"]["group"]
        assert wf["permissions"] == {"contents": "write"}


class TestTrigger:
    def test_runs_on_v_tags_only(self, release):
        assert release["on"] == {"push": {"tags": ["v*"]}}

    def test_default_permissions_are_read_only(self, release):
        assert release["permissions"] == {"contents": "read"}

    def test_only_publish_can_write(self, release):
        for name, job in release["jobs"].items():
            perms = job.get("permissions", {})
            if name == "publish":
                assert perms.get("contents") == "write"
            else:
                assert perms.get("contents", "read") == "read"

    def test_publish_is_serialised_per_tag(self, release):
        group = release["jobs"]["publish"]["concurrency"]
        text = group["group"] if isinstance(group, dict) else group
        assert "github.ref_name" in text or "github.ref" in text


class TestJobOrder:
    def test_gate_collect_check_publish(self, release):
        jobs = release["jobs"]
        assert set(jobs) == {"gate", "collect", "acceptance", "check-macs", "publish"}
        assert "needs" not in jobs["gate"]
        assert jobs["collect"]["needs"] == "gate"
        assert jobs["check-macs"]["needs"] == "collect"
        assert jobs["acceptance"]["needs"] == "gate"
        assert set(jobs["publish"]["needs"]) == {
            "gate",
            "collect",
            "check-macs",
            "acceptance",
        }

    def test_a_release_never_builds(self, release):
        for name, job in release["jobs"].items():
            assert "uses" not in job, name
            text = _runs(job)
            for builds in ("npm ", "electron-builder", "build_engine_sidecar"):
                assert builds not in text, (name, builds)
        assert not (_WORKFLOWS / "desktop-electron.yml").exists()


class TestCollect:
    LEGS = ("windows-x64", "linux-x64", "macos-arm64", "macos-x64")

    @pytest.fixture()
    def job(self, release):
        return release["jobs"]["collect"]

    def _wait(self, job):
        return next(s for s in job["steps"] if s.get("id") == "runs")

    def test_it_can_read_runs_and_nothing_more_and_has_time_to_wait(self, job):
        assert job["permissions"] == {"contents": "read", "actions": "read"}
        assert 120 < job["timeout-minutes"] <= 150

    @pytest.mark.skipif(sys.platform == "win32", reason="runs the step's bash")
    @pytest.mark.parametrize(
        ("prerelease", "scale"), [("false", True), ("true", False)]
    )
    def test_a_normal_tag_asks_for_the_scale_run_and_a_test_tag_does_not(
        self, job, tmp_path, prerelease, scale
    ):
        step = self._wait(job)
        assert step["env"] == {
            "GH_TOKEN": "${{ github.token }}",
            "PRERELEASE": "${{ needs.gate.outputs.prerelease }}",
        }
        assert "${{" not in step["run"]
        done = subprocess.run(
            [
                shutil.which("bash"),
                "-eo",
                "pipefail",
                "-c",
                'python() { echo "$@"; }\n' + step["run"],
            ],
            env={
                **os.environ,
                "PRERELEASE": prerelease,
                "GITHUB_REPOSITORY": "o/r",
                "GITHUB_SHA": "abc",
                "GITHUB_OUTPUT": str(tmp_path / "out"),
            },
            capture_output=True,
            text=True,
            check=True,
        )
        words = (tmp_path / "out").read_text().split()
        assert not done.stdout
        assert words[:5] == [
            "scripts/release_collect.py",
            "--repo",
            "o/r",
            "--sha",
            "abc",
        ]
        assert words[5:] == (["--scale"] if scale else [])

    @pytest.mark.parametrize("leg", LEGS)
    def test_each_legs_files_come_from_that_run_and_go_on_to_publish(self, job, leg):
        steps = job["steps"]
        down = next(
            i
            for i, s in enumerate(steps)
            if "download-artifact" in s.get("uses", "")
            and s["with"]["name"] == f"release-{leg}"
        )
        assert steps[down]["with"] == {
            "name": f"release-{leg}",
            "path": f"collected/release-{leg}",
            "run-id": "${{ steps.runs.outputs.%s }}" % leg,
            "github-token": "${{ github.token }}",
        }
        up = next(
            i
            for i, s in enumerate(steps)
            if "upload-artifact" in s.get("uses", "")
            and s["with"]["name"] == f"release-{leg}"
        )
        assert down < up
        assert steps[up]["with"]["path"] == f"collected/release-{leg}"
        assert steps[up]["with"]["if-no-files-found"] == "error"
        assert steps[up]["with"]["overwrite"] is True
        assert steps.index(self._wait(job)) < down


class TestGate:
    def test_validates_the_tag_and_the_changelog(self, release):
        text = _runs(release["jobs"]["gate"])
        assert 'validate_version.py --tag "${GITHUB_REF_NAME}"' in text
        assert "release_notes.py" in text
        assert "notes.md" in text

    def test_history_is_fetched_for_the_ancestry_check(self, release):
        checkout = next(
            s
            for s in release["jobs"]["gate"]["steps"]
            if str(s.get("uses", "")).startswith("actions/checkout")
        )
        assert checkout["with"]["fetch-depth"] == 0

    def test_a_normal_tag_must_be_on_main(self, release):
        text = _runs(release["jobs"]["gate"])
        assert 'git merge-base --is-ancestor "$GITHUB_SHA" origin/main' in text
        # Test tags skip it.
        assert "-test." in text
        assert _index(text, "-test.") < _index(text, "merge-base")

    def test_outputs_version_and_prerelease(self, release):
        outputs = release["jobs"]["gate"]["outputs"]
        assert set(outputs) >= {"version", "prerelease"}

    def test_notes_are_uploaded_for_publish(self, release):
        uploads = [
            s
            for s in release["jobs"]["gate"]["steps"]
            if str(s.get("uses", "")).startswith("actions/upload-artifact")
        ]
        assert any("notes.md" in str(u["with"]["path"]) for u in uploads)


class TestCheckMacs:
    def test_runs_on_a_mac_and_takes_both_chips(self, release):
        job = release["jobs"]["check-macs"]
        assert job["runs-on"] == "macos-latest"
        download = next(
            s for s in job["steps"] if "download-artifact" in str(s.get("uses", ""))
        )
        assert download["with"]["pattern"] == "release-macos-*"
        text = _runs(job)
        assert "arm64" in text and "x64" in text

    def test_verifies_the_bundle_and_the_signature(self, release):
        text = _runs(release["jobs"]["check-macs"])
        assert "ditto -x -k" in text
        assert "verify_macos_bundle.py" in text
        assert "codesign --verify --deep --strict" in text

    def test_no_hardened_runtime_is_demanded(self, release):
        # DEC-170: unsigned, so the ad hoc signature is all there is.
        assert "--expect-hardened-runtime" not in _runs(release["jobs"]["check-macs"])


class TestPublish:
    @pytest.fixture()
    def job(self, release):
        return release["jobs"]["publish"]

    def test_draft_then_upload_then_publish(self, job):
        text = _runs(job)
        create = _index(text, "gh release create")
        upload = _index(text, "gh release upload")
        edit = _index(text, "gh release edit")
        assert create < upload < edit
        assert "--draft" in text[create:upload]
        assert "--verify-tag" in text[create:upload]
        assert "--notes-file notes.md" in text[create:upload]
        assert "--clobber" in text[upload:edit]
        assert "--draft=false" in text[edit:]

    def test_the_edit_is_the_last_gh_step(self, job):
        steps = _gh_steps(job)
        assert "gh release edit" in steps[-1]["run"]
        assert sum("gh release edit" in s["run"] for s in steps) == 1
        assert "gh release create" in steps[0]["run"]

    def test_the_website_redeploys_after_the_publish_and_cannot_fail_it(self, job):
        steps = job["steps"]
        runs = [s.get("run", "") for s in steps]
        dispatch = next(
            i for i, r in enumerate(runs) if "gh workflow run website.yml" in r
        )
        edit = next(i for i, r in enumerate(runs) if "gh release edit" in r)
        assert dispatch > edit
        assert steps[dispatch].get("continue-on-error") is True
        assert job["permissions"].get("actions") == "write"

    def test_a_test_tag_is_a_pre_release_and_not_latest(self, job):
        text = _runs(job)
        create = text[
            _index(text, "gh release create") : _index(text, "gh release upload")
        ]
        edit = text[_index(text, "gh release edit") :]
        assert "--prerelease" in create
        assert "--prerelease" in edit
        assert "--latest=false" in edit

    def test_a_normal_tag_is_made_latest(self, job):
        edit = _runs(job)
        edit = edit[_index(edit, "gh release edit") :]
        assert "--latest" in edit.replace("--latest=false", "")

    def _step_index(self, job, needle):
        for i, step in enumerate(job["steps"]):
            if needle in step.get("run", ""):
                return i
        raise AssertionError(f"no step runs {needle!r}")

    def test_the_mac_manifests_are_merged_before_the_draft(self, job):
        merge = self._step_index(job, "merge_update_manifests.py")
        create = self._step_index(job, "gh release create")
        assert merge < create
        # The merged file is written into the folder that is uploaded.
        assert "upload/latest-mac.yml" in job["steps"][merge]["run"]

    def test_the_per_leg_mac_manifests_are_not_uploaded(self, job):
        gather = job["steps"][self._step_index(job, "merge_update_manifests.py")]["run"]
        assert "latest-mac.yml" in gather.split("merge_update_manifests.py", 1)[1]
        assert "continue" in gather

    def test_mac_checksums_name_the_merged_manifest_before_the_draft(self, job):
        sums = self._step_index(job, "prepare_release_assets.py mac-sums")
        merge = self._step_index(job, "merge_update_manifests.py")
        assert merge < sums < self._step_index(job, "gh release create")

    def test_every_file_is_checked_before_the_draft(self, job):
        check = self._step_index(job, "prepare_release_assets.py check")
        assert self._step_index(job, "mac-sums") < check
        assert check < self._step_index(job, "gh release create")
        assert "--version" in job["steps"][check]["run"]

    def test_a_rerun_reuses_a_draft_and_refuses_a_published_release(self, job):
        run = job["steps"][self._step_index(job, "gh release create")]["run"]
        assert "gh release view" in run and "isDraft" in run
        assert run.index("gh release view") < run.index("gh release create")
        assert "already published" in run
        # `create` is reached only through the branch where `view` failed.
        assert run.count("gh release create") == 2
        assert "elif" in run

    def test_uses_the_workflow_token(self, job):
        assert job["env"]["GH_TOKEN"] == "${{ github.token }}"


def _holds(
    expression: str, *, results: dict, prerelease: bool, cancelled: bool
) -> bool:
    """Evaluate a ``${{ }}`` condition made only of ``needs.X.result``, ``&&``, ``||``,
    ``==``, ``!=``, ``!cancelled()`` and parentheses (the subset ``publish`` uses)."""
    import re

    text = " ".join(expression.split())
    text = re.sub(r"^\$\{\{\s*|\s*\}\}$", "", text)
    text = text.replace("!cancelled()", "(not CANCELLED)")
    text = text.replace("&&", " and ").replace("||", " or ")
    text = text.replace("needs.gate.outputs.prerelease", "PRERELEASE")
    text = re.sub(r"needs\.([a-z-]+)\.result", r'RESULTS["\1"]', text)
    assert not re.search(r"needs\.|github\.|inputs\.", text), text
    scope = {
        "RESULTS": results,
        "PRERELEASE": "true" if prerelease else "false",
        "CANCELLED": cancelled,
    }
    return bool(eval(text, {"__builtins__": {}}, scope))  # noqa: S307


class TestPublishConditionTruthTable:
    """A normal or a test tag, and collect or acceptance succeeding, failing, skipped or cancelled."""

    OUTCOMES = ("success", "failure", "skipped", "cancelled")

    def _publishes(
        self,
        release,
        *,
        test_tag: bool,
        collect: str = "success",
        cancelled=False,
        acceptance: str = "success",
    ):
        # The acceptance job is skipped on a test tag whatever else happens (its own `if`), and
        # runs on a normal tag.
        return _holds(
            release["jobs"]["publish"]["if"],
            results={
                "gate": "success",
                "collect": collect,
                "check-macs": "success",
                "acceptance": "skipped" if test_tag else acceptance,
            },
            prerelease=test_tag,
            cancelled=cancelled,
        )

    @pytest.mark.parametrize("test_tag", [False, True])
    def test_only_collected_files_are_published(self, release, test_tag):
        got = {
            o: self._publishes(release, test_tag=test_tag, collect=o)
            for o in self.OUTCOMES
        }
        assert got == {
            "success": True,
            "failure": False,
            "skipped": False,
            "cancelled": False,
        }

    @pytest.mark.parametrize("test_tag", [False, True])
    def test_a_cancelled_run_publishes_nothing(self, release, test_tag):
        assert not self._publishes(release, test_tag=test_tag, cancelled=True)

    @pytest.mark.parametrize("test_tag", [False, True])
    @pytest.mark.parametrize("failed", ["gate", "collect", "check-macs"])
    def test_a_failed_gate_or_mac_check_publishes_nothing(
        self, release, test_tag, failed
    ):
        results = {
            "gate": "success",
            "collect": "success",
            "check-macs": "success",
            "acceptance": "success",
        }
        results[failed] = "failure"
        assert not _holds(
            release["jobs"]["publish"]["if"],
            results=results,
            prerelease=test_tag,
            cancelled=False,
        )

    @pytest.mark.parametrize("outcome", OUTCOMES)
    def test_a_test_tag_publishes_whatever_the_acceptance_list_says(
        self, release, outcome
    ):
        assert self._publishes(release, test_tag=True, acceptance=outcome) is True

    def test_a_normal_tag_publishes_only_when_the_acceptance_list_is_clear(
        self, release
    ):
        got = {
            o: self._publishes(release, test_tag=False, acceptance=o)
            for o in self.OUTCOMES
        }
        assert got == {
            "success": True,
            "failure": False,
            "skipped": False,
            "cancelled": False,
        }


class TestAcceptanceGate:
    """HARDEN-09 (DEC-188): `v1.0.0` waits for every owed check; a test tag does not."""

    def test_the_job_is_skipped_exactly_for_a_test_tag(self, release):
        assert (
            release["jobs"]["acceptance"]["if"]
            == "${{ needs.gate.outputs.prerelease != 'true' }}"
        )

    def test_it_runs_the_release_check_of_the_checklist(self, release):
        job = release["jobs"]["acceptance"]
        assert "python scripts/check_acceptance.py --release" in _runs(job)
        assert job["runs-on"] == "ubuntu-latest"

    def test_the_gate_job_does_not_run_it(self, release):
        # The gate runs for a test tag too; only the job above is skipped for one.
        assert "check_acceptance" not in _runs(release["jobs"]["gate"])

    def test_no_other_workflow_demands_the_release_rule(self):
        # Ordinary CI must stay green while checks are owed.
        for path in sorted(_WORKFLOWS.glob("*.yml")):
            if path.name == "release.yml":
                continue
            text = path.read_text(encoding="utf-8")
            assert "check_acceptance.py --release" not in text, path.name


# The CI-speed rules (one Python run per push, one e2e run per release, no repeated or superseded work).
_CANCEL = (
    "${{ github.ref != 'refs/heads/main' && !startsWith(github.ref, 'refs/tags/') }}"
)


@pytest.fixture(scope="module")
def release_gates() -> dict:
    return _load("release-gates.yml")


@pytest.fixture(scope="module")
def test_workflow() -> dict:
    return _load("test.yml")


def _step_named(job: dict, name: str) -> dict:
    return next(s for s in job["steps"] if s.get("name") == name)


class TestDesktopEndToEndRunsOncePerRelease:
    def test_the_dev_build_suite_is_skipped_on_a_candidate(self, build_workflow):
        job = build_workflow["jobs"]["desktop-electron"]
        step = _step_named(job, "Playwright Electron smoke")
        assert step["if"] == "needs.mode.outputs.mode != 'candidate'"

    def test_a_candidate_still_builds_and_keeps_its_files_without_the_dev_run(
        self, build_workflow
    ):
        job = build_workflow["jobs"]["desktop-electron"]
        assert (
            "!cancelled()"
            in _step_named(job, "Build Electron installers + artifacts")["if"]
        )
        assert _step_named(job, "Upload release files")["if"] == (
            "needs.mode.outputs.mode == 'candidate'"
        )
        names = [s.get("name") for s in job["steps"]]
        assert (
            names.index("Playwright Electron smoke")
            < names.index("Build Electron installers + artifacts")
            < names.index("Packaged app end-to-end")
        )

    def test_the_dev_run_leaves_the_dom_only_specs_to_linux(self, build_workflow):
        job = build_workflow["jobs"]["desktop-electron"]
        run = _step_named(job, "Playwright Electron smoke")["run"]
        assert "--grep-invert @dom-only" in run
        # Linux (under Xvfb) runs everything; the filter belongs to the other branch.
        linux, other = run.split('if [ "$RUNNER_OS" = "Linux" ]')[1].split("else", 1)
        assert "xvfb-run" in linux and "@dom-only" not in linux
        assert "@dom-only" in other

    def test_the_a11y_spec_is_tagged_dom_only(self):
        spec = (
            _REPO_ROOT / "apps" / "desktop-electron" / "e2e" / "a11y.spec.ts"
        ).read_text(encoding="utf-8")
        assert "@dom-only" in spec


class TestDesktopTriggersAndRepeatedTests:
    @pytest.mark.parametrize("name", _CALLERS)
    def test_a_push_to_main_does_not_build_the_desktop_app(self, name):
        on = _load(name)["on"]
        assert "main" not in on["push"]["branches"]
        assert "feature" in on["push"]["branches"]
        # A pull request into main still builds.
        assert "main" in on["pull_request"]["branches"]

    def test_engine_unit_tests_are_left_to_release_gates(self, build_workflow):
        job = build_workflow["jobs"]["desktop-electron"]
        names = [s.get("name") for s in job["steps"]]
        assert "Engine unit tests (HTTP API)" not in names
        assert "Engine health smoke" in names

    def test_renderer_unit_tests_run_once_on_linux(self, build_workflow):
        holders = [
            job
            for name in ("desktop-leg.yml", *_CALLERS)
            for job in _load(name)["jobs"].values()
            if any(s.get("name") == "Unit test renderer" for s in job.get("steps", []))
        ]
        assert [job["runs-on"] for job in holders] == ["ubuntu-latest"]
        assert "strategy" not in holders[0]

    def test_downloads_are_cached_before_npm_ci(self, build_workflow):
        steps = build_workflow["jobs"]["desktop-electron"]["steps"]
        cache = next(
            i for i, s in enumerate(steps) if "actions/cache@v4" in s.get("uses", "")
        )
        install = next(i for i, s in enumerate(steps) if "npm ci" in s.get("run", ""))
        assert cache < install
        paths = steps[cache]["with"]["path"]
        for needed in (
            "~/.cache/ms-playwright",
            "~/.cache/electron-builder",
            "~/AppData/Local/ms-playwright",
        ):
            assert needed in paths
        assert "package-lock.json" in steps[cache]["with"]["key"]


class TestSupersededRunsAreCancelledExceptOnMainAndTags:
    @pytest.mark.parametrize("name", [*_CALLERS, "release-gates.yml", "test.yml"])
    def test_concurrency(self, name):
        concurrency = _load(name)["concurrency"]
        assert concurrency["cancel-in-progress"] == _CANCEL
        assert "github.ref" in concurrency["group"]

    @pytest.mark.parametrize("name", [*_CALLERS, "release-gates.yml", "test.yml"])
    def test_website_and_promo_video_pushes_start_nothing(self, name):
        on = _load(name)["on"]
        triggers = [t for t in ("push", "pull_request") if t in on]
        assert triggers, name
        for trigger in triggers:
            assert on[trigger]["paths-ignore"] == [
                "apps/website/**",
                "apps/promo-video/**",
            ]


class TestPythonSuiteRunsOncePerPush:
    def test_test_yml_runs_on_pull_requests_only(self, test_workflow):
        assert "push" not in test_workflow["on"]
        assert "pull_request" in test_workflow["on"]

    def _gates(self, release_gates):
        return release_gates["jobs"]["test-gates"]

    def test_release_gates_runs_the_system_and_regression_tests_after_integration(
        self, release_gates
    ):
        job = self._gates(release_gates)
        runs = [s.get("run", "") for s in job["steps"]]
        integration = next(
            i for i, r in enumerate(runs) if "src/tests/integration/" in r
        )
        # Once per system and Python: on every job but Windows' second half of the unit layer.
        once = "matrix.part != 'rest'"
        assert job["steps"][integration]["if"] == once
        for layer in ("system", "regression"):
            idx = next(i for i, r in enumerate(runs) if f"src/tests/{layer}/" in r)
            assert integration < idx, layer
            assert (
                'pytest src/tests/%s/ -q --timeout=300 -m "not slow"' % layer
                in runs[idx]
            )
            assert job["steps"][idx]["if"] == once
        rows = job["strategy"]["matrix"]["include"]
        assert sorted(
            (r["os"], r["python-version"]) for r in rows if r.get("part") != "rest"
        ) == sorted({(r["os"], r["python-version"]) for r in rows})

    def test_release_gates_runs_on_phase_branches_as_test_yml_did(self, release_gates):
        branches = release_gates["on"]["push"]["branches"]
        assert {"main", "feature", "phase_*"} <= set(branches)

    def test_release_gates_runs_the_dead_code_guard_and_the_qt_check(
        self, release_gates
    ):
        text = _runs(release_gates["jobs"]["code-quality-gates"])
        assert "python scripts/audit_dead_code.py --check" in text
        assert "python scripts/check_no_qt.py" in text


class TestParallelUnitTests:
    def _job(self, release_gates):
        return release_gates["jobs"]["test-gates"]

    def test_only_windows_is_in_halves_and_python_311_is_linux_only(
        self, release_gates
    ):
        matrix = self._job(release_gates)["strategy"]["matrix"]
        assert set(matrix) == {"include"}
        rows = [
            (i["os"], i["python-version"], i.get("part")) for i in matrix["include"]
        ]
        assert sorted(rows, key=str) == sorted(
            [
                ("ubuntu-latest", "3.11", None),
                ("ubuntu-latest", "3.12", None),
                ("macos-latest", "3.12", None),
                ("windows-latest", "3.12", "engine"),
                ("windows-latest", "3.12", "rest"),
            ],
            key=str,
        )

    def test_unit_tests_run_in_parallel_then_the_serial_ones_alone(self, release_gates):
        step = _step_named(self._job(release_gates), "Run unit tests")
        run = step["run"]
        parallel, serial = (
            line for line in run.splitlines() if 'pytest "${paths[@]}"' in line
        )
        assert "-n auto" in parallel and '-m "not serial"' in parallel
        assert "-n" not in serial.split() and "-m serial" in serial
        for line in (parallel, serial):
            assert "--timeout=300" in line and "--timeout-method=thread" in line
            assert "--durations=30" in line
        # Coverage: the first pass collects, the second appends and writes the xml.
        cov1 = next(ln for ln in run.splitlines() if ln.strip().startswith('cov1="--'))
        cov2 = next(ln for ln in run.splitlines() if ln.strip().startswith('cov2="--'))
        assert "--cov=src/cuepoint" in cov1 and "--cov-append" not in cov1
        assert "--cov-report=xml" not in cov1
        assert "--cov-append" in cov2 and "--cov-report=xml" in cov2
        assert "$cov1" in parallel and "$cov2" in serial

    def _selected(self, release_gates, part: str) -> list[list[str]]:
        """What each of the two pytest passes of `part` is asked for, from the step's bash."""
        run = _step_named(self._job(release_gates), "Run unit tests")["run"]
        run = run.replace("${{ matrix.python-version }}", "3.12")
        run = run.replace("${{ matrix.part }}", part)
        assert "${{" not in run
        done = subprocess.run(
            [
                shutil.which("bash"),
                "-eo",
                "pipefail",
                "-c",
                'pytest() { echo "$@"; }\n' + run,
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return [line.split() for line in done.stdout.splitlines()]

    @pytest.mark.skipif(sys.platform == "win32", reason="runs the step's bash")
    def test_the_two_halves_are_every_unit_test_file_once(self, release_gates):
        unit = _REPO_ROOT / "src" / "tests" / "unit"
        every = sorted(
            p.relative_to(_REPO_ROOT).as_posix() for p in unit.rglob("test_*.py")
        )

        def under(path: str, folders: list[str]) -> bool:
            return any(path.startswith(f.rstrip("/") + "/") for f in folders)

        def files(words: list[str]) -> list[str]:
            given = [w for w in words if w.startswith("src/")]
            ignored = [w.split("=", 1)[1] for w in words if w.startswith("--ignore=")]
            return [f for f in every if under(f, given) and not under(f, ignored)]

        whole = self._selected(release_gates, "")
        engine = self._selected(release_gates, "engine")
        rest = self._selected(release_gates, "rest")
        for passes in (whole, engine, rest):
            assert len(passes) == 2
            assert files(passes[0]) == files(passes[1]) != []
        assert files(whole[0]) == every
        halves = files(engine[0]) + files(rest[0])
        assert len(halves) == len(set(halves))
        assert sorted(halves) == every
        # The split of DEC-236: the engine and persistence tests, and everything else.
        assert all("/engine/" in f or "/persistence/" in f for f in files(engine[0]))

    def test_a_serial_pass_that_collects_nothing_is_not_a_failure(self, release_gates):
        run = _step_named(self._job(release_gates), "Run unit tests")["run"]
        tail = run[run.index("-m serial") :]
        assert "-ne 5" in tail
        # Only that pass tolerates exit code 5; the parallel one fails on it.
        assert "-ne 5" not in run[: run.index("-m serial")]

    def test_the_marker_is_registered_and_xdist_is_pinned(self):
        ini = (_REPO_ROOT / "pytest.ini").read_text(encoding="utf-8")
        assert "serial:" in ini
        dev = (_REPO_ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
        assert "pytest-xdist==3." in dev

    def test_coverage_is_still_gated_on_python_312(self, release_gates):
        job = self._job(release_gates)
        # A half of Windows' unit layer covers only its half, so its gate is the job below.
        whole = "matrix.python-version != '3.11' && !matrix.part"
        check = _step_named(job, "Check test coverage")
        assert "coverage report --fail-under=35" in check["run"]
        assert check["if"] == whole
        assert _step_named(job, "Upload coverage")["if"] == whole


class TestWindowsCoverage:
    def test_each_half_keeps_its_data_under_its_own_name(self, release_gates):
        job = release_gates["jobs"]["test-gates"]
        keep = _step_named(job, "Name this half's coverage data")
        assert keep["if"] == "matrix.part" and keep["shell"] == "bash"
        assert keep["run"] == 'mv .coverage "coverage-windows-${{ matrix.part }}"'
        upload = _step_named(job, "Upload this half's coverage data")
        assert upload["if"] == "matrix.part"
        assert upload["with"] == {
            "name": "coverage-windows-${{ matrix.part }}",
            "path": "coverage-windows-${{ matrix.part }}",
            "if-no-files-found": "error",
            "retention-days": 7,
            # A re-run of the failed job uploads under the same name.
            "overwrite": True,
        }
        names = [s.get("name") for s in job["steps"]]
        assert names.index("Run unit tests") < names.index(keep["name"])
        # Before the integration tests, which would write to the same data file.
        assert names.index(keep["name"]) < names.index("Run integration tests")

    def test_the_halves_are_combined_and_held_to_the_same_gate(self, release_gates):
        job = release_gates["jobs"]["windows-coverage"]
        # A status function: after the skipped `already-passed`, a plain `if` would skip too.
        assert job["needs"] == "test-gates"
        assert job["if"] == (
            "${{ !cancelled() && needs.test-gates.result == 'success' }}"
        )
        # The data holds Windows paths, so it is read on Windows.
        assert job["runs-on"] == "windows-latest"
        download = next(
            s for s in job["steps"] if "download-artifact" in s.get("uses", "")
        )
        assert download["with"] == {
            "pattern": "coverage-windows-*",
            "merge-multiple": True,
        }
        text = _runs(job)
        combine = _index(
            text, "coverage combine coverage-windows-engine coverage-windows-rest"
        )
        assert combine < _index(text, "coverage xml")
        assert combine < _index(text, "coverage report --fail-under=35")
        for step in job["steps"]:
            assert "continue-on-error" not in step or not step["continue-on-error"]


class TestAPushToMainDoesNotRepeatFeaturesRun:
    """main only gets feature's commits: a SHA already green on feature skips the heavy jobs."""

    _IF = (
        "${{ !cancelled() && github.event_name != 'pull_request' "
        "&& needs.already-passed.outputs.passed != 'true' }}"
    )

    def _job(self, release_gates):
        return release_gates["jobs"]["already-passed"]

    def test_the_question_is_asked_on_a_push_to_main_only(self, release_gates):
        job = self._job(release_gates)
        assert job["if"] == (
            "github.event_name == 'push' && github.ref == 'refs/heads/main'"
        )
        assert job["permissions"] == {"actions": "read"}
        assert job["timeout-minutes"] <= 10
        assert "needs" not in job
        assert job["outputs"] == {"passed": "${{ steps.ask.outputs.passed }}"}

    def test_the_test_jobs_skip_only_on_a_yes(self, release_gates):
        # `!cancelled()`: a skipped or failed question must not skip the tests (fail safe).
        job = release_gates["jobs"]["test-gates"]
        assert job["needs"] == "already-passed"
        assert job["if"] == self._IF

    def test_the_cheap_gates_always_run(self, release_gates):
        job = release_gates["jobs"]["code-quality-gates"]
        assert "needs" not in job and "if" not in job

    def _ask(self, release_gates, tmp_path, *, answer: str, code: int = 0):
        step = next(
            s for s in self._job(release_gates)["steps"] if s.get("id") == "ask"
        )
        assert step["shell"] == "bash"
        assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
        assert "${{" not in step["run"]
        gh = tmp_path / "gh"
        gh.write_text(
            '#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> "$CALLS"\n'
            'printf "%s" "$ANSWER"\nexit "$CODE"\n'
        )
        gh.chmod(0o755)
        script = tmp_path / "step.sh"
        script.write_text(step["run"])
        env = dict(os.environ)
        env.update(
            PATH=f"{tmp_path}{os.pathsep}{env['PATH']}",
            CALLS=str(tmp_path / "calls"),
            ANSWER=answer,
            CODE=str(code),
            GITHUB_OUTPUT=str(tmp_path / "out"),
            GITHUB_REPOSITORY="o/r",
            GITHUB_SHA="abc123",
        )
        # The flags GitHub gives `shell: bash`.
        done = subprocess.run(
            [shutil.which("bash"), "-eo", "pipefail", str(script)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        calls = (tmp_path / "calls").read_text()
        return (tmp_path / "out").read_text().strip(), calls

    @pytest.mark.skipif(sys.platform == "win32", reason="a stand-in `gh` shell script")
    @pytest.mark.parametrize(
        ("answer", "code", "passed"),
        [
            ("1", 0, "true"),
            ("3", 0, "true"),
            ("0", 0, "false"),
            ("", 0, "false"),
            ("null", 0, "false"),
            ('{"message":"Not Found"}', 1, "false"),
            ("1", 1, "false"),
        ],
    )
    def test_only_a_successful_feature_push_run_of_this_sha_counts(
        self, release_gates, tmp_path, answer, code, passed
    ):
        out, calls = self._ask(release_gates, tmp_path, answer=answer, code=code)
        assert out == f"passed={passed}"
        assert "repos/o/r/actions/workflows/release-gates.yml/runs?" in calls
        for needed in (
            "head_sha=abc123",
            "branch=feature",
            "event=push",
            "status=success",
        ):
            assert needed in calls


class TestAReleaseTagDoesNotDeployTheWebsite:
    def test_a_tag_push_starts_no_website_run_and_branches_keep_their_paths(self):
        on = _load("website.yml")["on"]
        # With `branches` and no `tags`, GitHub starts nothing for a tag push.
        assert on["push"]["branches"] == ["**"]
        assert "tags" not in on["push"] and "tags-ignore" not in on["push"]
        assert on["push"]["paths"] == on["pull_request"]["paths"]
        assert "apps/website/**" in on["push"]["paths"]
        assert "docs/release/CHANGELOG.md" in on["push"]["paths"]

    def test_the_releases_own_dispatch_still_deploys(self, release):
        website = _load("website.yml")
        assert "workflow_dispatch" in website["on"]
        assert "gh workflow run website.yml --ref website" in _runs(
            release["jobs"]["publish"]
        )
        assert "github.ref == 'refs/heads/website'" in website["jobs"]["deploy"]["if"]
