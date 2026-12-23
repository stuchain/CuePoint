"""The scale workflow runs every scale test and bench on the four builds (HARDEN-07, DEC-184).

Nothing here runs a workflow; it reads the YAML, as the other workflow tests do.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
_WORKFLOWS = _REPO_ROOT / ".github" / "workflows"
_SCRIPTS = _REPO_ROOT / "scripts"

pytestmark = pytest.mark.unit


def _load(name: str) -> dict:
    data = yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as the boolean True.
    if True in data:
        data["on"] = data.pop(True)
    return data


@pytest.fixture(scope="module")
def scale() -> dict:
    return _load("scale.yml")


@pytest.fixture(scope="module")
def job(scale) -> dict:
    return scale["jobs"]["scale"]


def _runs(job: dict) -> str:
    return "\n".join(s.get("run", "") for s in job["steps"])


def _step(job: dict, name: str) -> dict:
    return next(s for s in job["steps"] if s.get("name") == name)


class TestTriggers:
    def test_weekly_by_hand_and_on_a_push_to_feature(self, scale):
        # Nothing calls it: `release.yml` waits for the push's own run.
        on = scale["on"]
        assert set(on) == {"schedule", "workflow_dispatch", "push"}
        assert len(on["schedule"]) == 1
        assert on["schedule"][0]["cron"].split()[4] != "*"

    def test_a_push_is_to_feature_only_and_pull_requests_start_nothing(self, scale):
        assert scale["on"]["push"] == {
            "branches": ["feature"],
            "paths-ignore": ["apps/website/**", "apps/promo-video/**"],
        }
        assert "pull_request" not in scale["on"]

    def test_only_a_push_supersedes_and_never_a_release_commit(self, scale):
        concurrency = scale["concurrency"]
        assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'push' }}"
        assert (
            "startsWith(github.event.head_commit.message, 'build: release') "
            "&& format('{0}-{1}', github.ref, github.sha) || github.ref"
            in concurrency["group"]
        )
        # Not `github.workflow`: called from release.yml that is the caller's name, which the
        # build workflow's group would share.
        assert "github.workflow" not in scale["concurrency"]["group"]
        # The weekly run and a release's do not queue behind (or replace) each other.
        assert "github.event_name" in scale["concurrency"]["group"]


class TestPlan:
    def _step(self, scale) -> dict:
        return next(s for s in scale["jobs"]["plan"]["steps"] if s.get("id") == "plan")

    def test_it_asks_ci_mode_through_env(self, scale):
        plan = scale["jobs"]["plan"]
        assert plan["runs-on"] == "ubuntu-latest" and "needs" not in plan
        assert plan["outputs"] == {
            "matrix": "${{ steps.plan.outputs.matrix }}",
            "big": "${{ steps.plan.outputs.big }}",
        }
        step = self._step(scale)
        assert step["shell"] == "bash"
        assert step["env"] == {
            "EVENT": "${{ github.event_name }}",
            "REF": "${{ github.ref }}",
            "ABOVE": "${{ inputs.above_reference }}",
        }
        assert "${{" not in step["run"]
        assert "git ls-remote --tags origin >" in step["run"]
        assert "ci_mode.py scale" in step["run"]

    def test_no_leg_ends_the_run_at_the_plan(self, scale, job):
        assert job["needs"] == "plan"
        assert job["if"] == "needs.plan.outputs.matrix != '[]'"
        assert "needs.plan.outputs.matrix != '[]'" in scale["jobs"]["tables"]["if"]


class TestLegs:
    def test_the_legs_and_halves_come_from_the_plan(self, job):
        assert job["strategy"] == {
            "fail-fast": False,
            "matrix": {"include": "${{ fromJSON(needs.plan.outputs.matrix) }}"},
        }
        assert job["runs-on"] == "${{ matrix.runner }}"

    def test_the_100000_legs_are_the_desktop_workflows(self, scale):
        spec = importlib.util.spec_from_file_location(
            "ci_mode", _SCRIPTS / "ci_mode.py"
        )
        ci = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ci)
        assert scale["jobs"]["scale-100k"]["strategy"]["matrix"] == {
            "include": [{"leg": leg, **row} for leg, row in ci.LEGS.items()]
        }

    def test_each_leg_holds_itself_to_its_own_budgets(self, job):
        assert job["env"]["CUEPOINT_BENCH_LEG"] == "${{ matrix.leg }}"

    def test_the_timeout_is_generous(self, job):
        assert job["timeout-minutes"] >= 240


#: Steps of the 50,000 job only one half needs.
_REST_ONLY = (
    "Set up Node.js",
    "Install desktop dependencies",
    "Build desktop shell",
    "Install Playwright Chromium",
)


class TestTheHalves:
    """Each leg's work is in two jobs: scale tests and the library side, and the rest."""

    _LIBRARY = {
        "Scale tests (50,000 tracks)",
        "Bench the library (50,000 tracks, with Statistics)",
        "Bench Clean (50,000 tracks)",
        "Bench sets (50,000 tracks)",
        "Bench marks (50,000 tracks)",
    }

    def test_every_bench_is_in_exactly_one_half(self, job):
        for step in job["steps"]:
            name = step.get("name", "")
            if not (
                name.startswith(("Bench ", "Scale tests", "Packaged app"))
                or name == "Unpack the app"
            ):
                continue
            half = "library" if name in self._LIBRARY else "rest"
            assert f"matrix.half == '{half}'" in step["if"], name

    def test_the_python_half_installs_no_desktop(self, job):
        for name in (*_REST_ONLY, "Build engine sidecar (packaged)"):
            assert "matrix.half == 'rest'" in _step(job, name)["if"], name


class TestSetup:
    def test_the_setup_is_the_desktop_workflows(self, job):
        build = _load("desktop-leg.yml")["jobs"]["desktop-electron"]
        theirs = {s["name"]: s for s in build["steps"] if "name" in s}
        for name in (
            "Checkout code",
            "Set up Node.js",
            "Set up Python",
            "Install Python dependencies",
            "Install desktop dependencies",
            "Build desktop shell",
            "Fetch player sidecar (mpv)",
            "Give the Windows runner a sound device",
            "Install Playwright Chromium",
        ):
            mine = _step(job, name)
            for key in ("uses", "with", "run", "working-directory"):
                assert mine.get(key) == theirs[name].get(key), (name, key)
            if name not in _REST_ONLY:
                assert mine.get("if") == theirs[name].get("if"), name

    def test_the_engine_sidecar_is_built_the_same_way(self, job):
        assert _step(job, "Build engine sidecar (packaged)")["run"] == (
            "python scripts/build_engine_sidecar.py"
        )

    def test_playwright_is_installed_without_system_dependencies(self, job):
        assert "--with-deps" not in _runs(job)


class TestScaleTests:
    PATHS = [
        f"src/tests/performance/test_{name}_scale.py"
        for name in ("library", "marks", "sets", "waveforms")
    ]

    @pytest.mark.parametrize(
        ("which", "size"), [("scale", "50000"), ("scale-100k", "100000")]
    )
    def test_the_four_scale_tests_run_by_path_at_the_size(self, scale, which, size):
        job = scale["jobs"][which]
        step = next(
            s
            for s in job["steps"]
            if s.get("env", {}).get("CUEPOINT_SCALE") == size
            and "pytest" in s.get("run", "")
        )
        for path in self.PATHS:
            assert path in step["run"]
        # By path, not by marker: the marker would run the whole performance suite.
        assert "-m performance" not in step["run"]
        assert " -m " not in step["run"].replace("python -m pytest", "")

    def test_the_paths_exist(self):
        for path in self.PATHS:
            assert (_REPO_ROOT / path).is_file()


#: Benches that are not in the scale run: they need a file of gigabytes, so they
#: are run by hand on the Mac and the Windows PC (PYTHON-1H).
_RUN_BY_HAND = {"bench_rekordbox_xml.py"}


class TestBenches:
    def test_every_bench_script_runs_with_json(self, job):
        text = _runs(job)
        for script in sorted(_SCRIPTS.glob("bench_*.py")):
            if script.name in _RUN_BY_HAND:
                continue
            needle = f"scripts/{script.name}"
            assert needle in text, f"{script.name} is not run by scale.yml"
            line = next(row for row in text.splitlines() if needle in row)
            assert "--json" in line, script.name
            # Measured again on the spot when it is over budget, never on a crash.
            assert f"python scripts/measure_again.py -- python {needle}" in line, (
                script.name
            )

    def test_a_bench_that_misses_its_budget_fails_its_step(self, job):
        for step in job["steps"]:
            if "scripts/bench_" in step.get("run", "") and "scale-out/" in step["run"]:
                assert "continue-on-error" not in step
                assert "|| true" not in step["run"]

    def test_the_engine_starts_on_a_full_library_from_the_packaged_exe(self, job):
        step = _step(job, "Bench the packaged engine's start (50,000 tracks)")
        assert "bench_engine_start.py --library 50000" in step["run"]
        assert "--exe" in step["run"] and "resources/engine" in step["run"]

    def test_a_budget_is_never_read_twice_by_hand(self, job):
        assert "--tries" not in _runs(job)

    def test_each_step_runs_after_a_failed_one(self, job):
        benches = [s for s in job["steps"] if s.get("name", "").startswith("Bench ")]
        assert len(benches) >= 12
        for step in benches:
            assert "!cancelled()" in step["if"]


class TestWaveformAnalysisSize:
    @pytest.mark.skipif(sys.platform == "win32", reason="runs the step's bash")
    @pytest.mark.parametrize(
        ("leg", "tracks"),
        [
            ("windows-x64", "5000"),
            ("linux-x64", "5000"),
            ("macos-arm64", "1000"),
            ("macos-x64", "1000"),
        ],
    )
    def test_the_macs_analyse_1000_copies_and_the_others_5000(self, job, leg, tracks):
        run = _step(job, "Bench the waveform analysis")["run"]
        script = 'python() { echo "$@"; }\n' + run.replace("${{ matrix.leg }}", leg)
        assert "${{" not in script
        done = subprocess.run(
            [shutil.which("bash"), "-eo", "pipefail", "-c", script],
            capture_output=True,
            text=True,
            check=True,
        )
        assert done.stdout.split()[:6] == [
            "scripts/measure_again.py",
            "--",
            "python",
            "scripts/bench_waveform_analysis.py",
            "--tracks",
            tracks,
        ]


class TestPackagedApp:
    def test_the_spec_runs_against_the_unpacked_app(self, job):
        unpack = _step(job, "Unpack the app")
        assert "npm run pack" in unpack["run"]
        assert "matrix.builder_arch" in unpack["run"]
        spec = _step(job, "Packaged app at 50,000 tracks")
        assert (
            spec["env"]["CUEPOINT_E2E_EXECUTABLE"] == "${{ steps.unpack.outputs.exe }}"
        )
        assert spec["env"]["CUEPOINT_SCALE_E2E"] == "1"
        assert "e2e/libraryScale.spec.ts" in spec["run"]
        assert "xvfb-run" in spec["run"]

    def test_its_numbers_are_held_to_the_budgets_and_read_again_if_over(self, job):
        # The journey and the check are one command, so a second reading is a second journey.
        step = _step(job, "Packaged app at 50,000 tracks")
        run = step["run"]
        assert 'measure_again.py --json "$CUEPOINT_SCALE_JSON" --bench e2e' in run
        assert "budget_check.py check e2e" in run
        assert run.index("playwright test") < run.index("budget_check.py")

    @pytest.mark.skipif(sys.platform == "win32", reason="runs the step's bash")
    @pytest.mark.parametrize(("runner_os", "spec_code"), [("Linux", 1), ("macOS", 0)])
    def test_a_failed_journey_is_not_budget_checked(
        self, job, tmp_path, runner_os, spec_code
    ):
        run = _step(job, "Packaged app at 50,000 tracks")["run"]
        wrapper = tmp_path / "bin"
        wrapper.mkdir()
        for name, body in (
            ("npx", f"exit {spec_code}"),
            ("xvfb-run", 'shift; exec "$@"'),
            (
                "python",
                'echo "python $*" >> "$CALLS"; '
                'case "$1" in *measure_again.py) shift 6; "$@" ;; esac',
            ),
        ):
            (wrapper / name).write_text(f"#!/usr/bin/env bash\n{body}\n")
            (wrapper / name).chmod(0o755)
        done = subprocess.run(
            [shutil.which("bash"), "-eo", "pipefail", "-c", run],
            cwd=_REPO_ROOT,
            env={
                "PATH": f"{wrapper}:/usr/bin:/bin",
                "RUNNER_OS": runner_os,
                "CALLS": str(tmp_path / "calls"),
                "CUEPOINT_SCALE_JSON": str(tmp_path / "e2e.json"),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = (tmp_path / "calls").read_text()
        assert done.returncode == spec_code, done.stderr
        assert ("\npython scripts/budget_check.py" in calls) == (spec_code == 0)

    def test_the_spec_exists_and_is_off_by_default(self):
        spec = (
            _REPO_ROOT / "apps/desktop-electron/e2e/libraryScale.spec.ts"
        ).read_text(encoding="utf-8")
        assert "CUEPOINT_SCALE_E2E" in spec and "CUEPOINT_E2E_EXECUTABLE" in spec


class TestHundredThousand:
    @pytest.fixture()
    def big(self, scale) -> dict:
        return scale["jobs"]["scale-100k"]

    def test_it_is_its_own_job_that_can_never_fail_the_run(self, scale, big):
        assert big["continue-on-error"] is True
        assert big["needs"] == ["plan", "scale"]
        assert big["timeout-minutes"] >= 240
        # Not in the 50,000 job: nothing there can be slowed or failed by it.
        for step in scale["jobs"]["scale"]["steps"]:
            assert "100,000" not in step.get("name", "").replace("100,000-track", "")

    def test_a_dispatch_can_leave_it_out_and_an_input_less_run_keeps_it(
        self, scale, big
    ):
        for trigger in ("workflow_dispatch",):
            option = scale["on"][trigger]["inputs"]["above_reference"]
            assert option["type"] == "boolean" and option["default"] is True
        # The plan says: the weekly run and a dispatch that asks, never a push.
        assert "needs.plan.outputs.big == 'true'" in big["if"]
        assert "!cancelled()" in big["if"]

    def test_it_is_not_held_to_a_budget(self, big):
        assert "budget_check.py" not in _runs(big)

    def test_it_runs_at_that_size(self, big):
        assert _step(big, "Scale tests (100,000 tracks)")["env"]["CUEPOINT_SCALE"] == (
            "100000"
        )
        assert (
            "--tracks 100000" in _step(big, "Bench the library (100,000 tracks)")["run"]
        )
        engine = _step(big, "Bench the packaged engine's start (100,000 tracks)")
        assert "--library 100000" in engine["run"]
        assert _step(big, "Packaged app at 100,000 tracks")["env"][
            "CUEPOINT_SCALE"
        ] == ("100000")

    def test_it_builds_its_own_app_and_reads_nothing_from_the_50000_job(self, big):
        names = [s.get("name") for s in big["steps"]]
        assert names.index("Unpack the app") < names.index(
            "Packaged app at 100,000 tracks"
        )
        app = _step(big, "Packaged app at 100,000 tracks")
        assert "steps.unpack.outcome == 'success'" in app["if"]
        assert (
            app["env"]["CUEPOINT_E2E_EXECUTABLE"] == "${{ steps.unpack.outputs.exe }}"
        )
        # A step id is the job's own, so the only `needs` it may read is none at all.
        assert "needs." not in str(big["steps"])

    def test_its_failures_and_json_are_kept_under_its_own_names(self, scale, big):
        shots = _step(big, "Upload Playwright failures (100,000 tracks)")
        assert shots["if"] == "always()"
        assert (
            shots["with"]["name"] == "scale-100k-playwright-failures-${{ matrix.leg }}"
        )
        fifty = _step(scale["jobs"]["scale"], "Upload Playwright failures")
        assert fifty["with"]["name"] != shots["with"]["name"]
        last = big["steps"][-1]
        assert (
            last["name"] == "Upload the 100,000-track JSON" and last["if"] == "always()"
        )


class TestArtifacts:
    def test_each_leg_uploads_its_json_even_when_it_failed(self, job):
        up = _step(job, "Upload the JSON")
        assert up["if"] == "always()"
        assert up["with"]["name"] == "scale-json-${{ matrix.leg }}-${{ matrix.half }}"
        assert up["with"]["overwrite"] is True

    def test_the_100k_json_has_its_own_name(self, scale):
        up = _step(scale["jobs"]["scale-100k"], "Upload the 100,000-track JSON")
        assert up["with"]["name"] == "scale-json-100k-${{ matrix.leg }}"

    def test_the_tables_are_written_from_what_every_leg_measured(self, scale):
        tables = scale["jobs"]["tables"]
        assert tables["needs"] == ["plan", "scale", "scale-100k"]
        assert "performance_tables.py scale-results" in _runs(tables)
        download = next(
            s for s in tables["steps"] if "download-artifact" in s.get("uses", "")
        )
        assert download["with"]["pattern"] == "scale-json-*"
        assert "!cancelled()" in tables["if"]


class TestOrderAndTolerance:
    def test_the_50000_json_is_uploaded_before_the_100000_job_starts(self, scale):
        # `needs` waits for the whole job, upload step included, and the upload is `always()`.
        assert "scale" in scale["jobs"]["scale-100k"]["needs"]
        job = scale["jobs"]["scale"]
        names = [s.get("name") for s in job["steps"]]
        assert names.index("Upload the JSON") > names.index(
            "Packaged app at 50,000 tracks"
        )
        assert _step(job, "Upload the JSON")["if"] == "always()"

    def test_the_tables_job_runs_when_a_leg_or_the_big_run_is_missing(self, scale):
        tables = scale["jobs"]["tables"]
        assert "!cancelled()" in tables["if"]
        assert "scale-100k" in tables["needs"]

    def test_the_tables_script_takes_a_run_with_missing_legs(self, tmp_path):
        import sys

        sys.path.insert(0, str(_SCRIPTS))
        import performance_tables as tables

        assert tables.load_runs(tmp_path / "no-such-folder") == []
        (tmp_path / "windows-x64").mkdir()  # a leg that uploaded nothing
        assert tables.load_runs(tmp_path) == []
        assert tables.render([]).count(tables.PLACEHOLDER) > 0


class TestLinuxApp:
    def test_the_executable_is_named_by_package_json(self, job):
        import json

        package = json.loads(
            (_REPO_ROOT / "apps/desktop-electron/package.json").read_text(
                encoding="utf-8"
            )
        )
        name = package["build"]["linux"]["executableName"]
        assert name
        run = _step(job, "Unpack the app")["run"]
        assert "build.linux.executableName" in run
        assert "find " not in run and "head -n" not in run
