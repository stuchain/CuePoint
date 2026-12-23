"""The desktop workflows build four legs named by system and chip (DIST-02, DEC-129).

`desktop-leg.yml` holds one leg's jobs; four callers, one per system, run it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
_WORKFLOWS = _REPO_ROOT / ".github" / "workflows"
_WORKFLOW = _WORKFLOWS / "desktop-leg.yml"
_CALLERS = {
    "windows-x64": ("desktop-windows.yml", "Desktop Windows"),
    "linux-x64": ("desktop-linux.yml", "Desktop Linux"),
    "macos-arm64": ("desktop-macos-arm64.yml", "Desktop macOS arm64"),
    "macos-x64": ("desktop-macos-x64.yml", "Desktop macOS x64"),
}


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as the boolean True.
    if True in data:
        data["on"] = data.pop(True)
    return data


def _jobs() -> dict:
    return _load(_WORKFLOW)["jobs"]


def _caller(leg: str) -> dict:
    return _load(_WORKFLOWS / _CALLERS[leg][0])


def _job() -> dict:
    return _jobs()["desktop-electron"]


def _part_step(name: str) -> dict:
    return next(
        s for s in _jobs()["desktop-e2e-part"]["steps"] if s.get("name") == name
    )


def _legs() -> dict[str, dict]:
    """The matrix rows `scripts/ci_mode.py` gives the leg's job, by leg."""
    spec = importlib.util.spec_from_file_location(
        "ci_mode", _REPO_ROOT / "scripts" / "ci_mode.py"
    )
    ci = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ci)
    return ci.LEGS


def _step(name: str) -> dict:
    return next(s for s in _job()["steps"] if s.get("name") == name)


@pytest.mark.unit
class TestLegs:
    def test_the_legs_row_comes_from_the_mode_job(self):
        job = _job()
        assert job["needs"] == "mode"
        assert job["strategy"]["fail-fast"] is False
        assert job["strategy"]["matrix"] == {
            "include": "${{ fromJSON(needs.mode.outputs.leg) }}"
        }
        assert job["runs-on"] == "${{ matrix.runner }}"
        upload = _step("Upload Electron artifacts")
        assert upload["with"]["name"] == "desktop-electron-${{ matrix.leg }}"

    def test_package_passes_the_chip(self):
        assert _step("Build Electron installers + artifacts")["run"] == (
            "npm run package -- ${{ matrix.builder_arch }}"
        )

    def test_every_upload_can_be_made_again_by_a_re_run(self):
        # A re-run of failed jobs keeps the run's artifacts, and a second upload of a name fails.
        uploads = [
            step
            for job in _jobs().values()
            for step in job["steps"]
            if "upload-artifact" in step.get("uses", "")
        ]
        assert uploads and all(s["with"]["overwrite"] is True for s in uploads)


@pytest.mark.unit
class TestTheModeJob:
    def _step(self) -> dict:
        return next(s for s in _jobs()["mode"]["steps"] if s.get("id") == "mode")

    def test_it_asks_ci_mode_with_the_facts_and_passes_them_through_env(self):
        job = _jobs()["mode"]
        assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] <= 10
        assert job["outputs"] == {
            key: "${{ steps.mode.outputs.%s }}" % key
            for key in ("mode", "core", "leg", "others")
        }
        step = self._step()
        assert step["shell"] == "bash"
        assert step["env"] == {
            "LEG": "${{ inputs.leg }}",
            "EVENT": "${{ github.event_name }}",
            "REF": "${{ github.ref }}",
            "FULL": "${{ inputs.full }}",
        }
        assert "${{" not in step["run"]

    @pytest.mark.skipif(sys.platform == "win32", reason="runs the step's bash")
    @pytest.mark.parametrize("code", [0, 128])
    def test_a_tag_list_that_cannot_be_read_stops_the_job(self, tmp_path, code):
        done = subprocess.run(
            [
                shutil.which("bash"),
                "-eo",
                "pipefail",
                "-c",
                f"git() {{ return {code}; }}\n" + self._step()["run"],
            ],
            cwd=_REPO_ROOT,
            env={
                **os.environ,
                "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
                "LEG": "macos-x64",
                "EVENT": "pull_request",
                "REF": "refs/pull/1/merge",
                "FULL": "false",
                "GITHUB_SHA": "a" * 40,
                "RUNNER_TEMP": str(tmp_path),
                "GITHUB_OUTPUT": str(tmp_path / "out"),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        out = tmp_path / "out"
        if code:
            assert done.returncode != 0 and not (out.exists() and out.read_text())
        else:
            assert done.returncode == 0, done.stderr
            assert "mode=push\n" in out.read_text()


@pytest.mark.unit
class TestTheCallers:
    @pytest.mark.parametrize("leg", sorted(_CALLERS))
    def test_each_runs_its_own_leg(self, leg):
        workflow = _caller(leg)
        assert workflow["name"] == _CALLERS[leg][1]
        jobs = workflow["jobs"]
        assert jobs["leg"] == {
            "uses": "./.github/workflows/desktop-leg.yml",
            "with": {"leg": leg, "full": "${{ inputs.full == true }}"},
            "secrets": "inherit",
        }
        assert set(jobs) == (
            {"leg", "renderer-unit"} if leg == "linux-x64" else {"leg"}
        )

    @pytest.mark.parametrize("leg", sorted(_CALLERS))
    def test_triggers_as_before_plus_a_dispatch_with_full(self, leg):
        workflow = _caller(leg)
        on = workflow["on"]
        assert set(on) == {"push", "pull_request", "workflow_dispatch"}
        ignored = ["apps/website/**", "apps/promo-video/**"]
        assert on["push"] == {
            "branches": ["feature", "phase_*"],
            "paths-ignore": ignored,
        }
        assert on["pull_request"] == {
            "branches": ["main", "feature"],
            "paths-ignore": ignored,
        }
        full = on["workflow_dispatch"]["inputs"]["full"]
        assert full["type"] == "boolean" and full["default"] is False
        assert workflow["permissions"] == {"contents": "read"}
        # A full dispatch is told apart by its name, which the nightly looks for.
        assert workflow["run-name"] == (
            "${{ inputs.full && '%s: full suite' || '' }}" % _CALLERS[leg][1]
        )

    @pytest.mark.parametrize("leg", sorted(_CALLERS))
    def test_a_newer_push_cancels_except_on_main_and_tags(self, leg):
        concurrency = _caller(leg)["concurrency"]
        assert concurrency["cancel-in-progress"] == (
            "${{ github.ref != 'refs/heads/main' && !startsWith(github.ref, 'refs/tags/') }}"
        )
        assert concurrency["group"].startswith("${{ github.workflow }}-")
        assert "github.ref" in concurrency["group"]

    def test_the_leg_itself_has_no_concurrency_of_its_own(self):
        # In a called workflow `github.workflow` is the caller's name: a group here would be the
        # caller's own group, and the run would wait for itself.
        workflow = _load(_WORKFLOW)
        assert "concurrency" not in workflow
        assert not any("concurrency" in job for job in workflow["jobs"].values())
        assert workflow["permissions"] == {"contents": "read"}
        assert workflow["on"]["workflow_call"]["inputs"] == {
            "leg": {
                "description": workflow["on"]["workflow_call"]["inputs"]["leg"][
                    "description"
                ],
                "type": "string",
                "required": True,
            },
            "full": {
                "description": workflow["on"]["workflow_call"]["inputs"]["full"][
                    "description"
                ],
                "type": "boolean",
                "default": False,
            },
        }


@pytest.mark.unit
class TestMacGuards:
    @pytest.mark.parametrize("leg", ["macos-arm64", "macos-x64"])
    def test_mac_legs_check_arch_and_bundle_after_packaging(self, leg):
        steps = _job()["steps"]
        names = [s.get("name") for s in steps]
        pkg = names.index("Build Electron installers + artifacts")
        arch = steps[names.index("Check bundle architecture")]
        verify = steps[names.index("Verify macOS bundle")]
        assert names.index("Check bundle architecture") > pkg
        assert names.index("Verify macOS bundle") > pkg
        assert "matrix.mac_dir" in arch["run"]
        assert "check_bundle_arch.py" in arch["run"]
        assert "--arch ${{ matrix.chip }}" in arch["run"]
        assert "verify_macos_bundle.py" in verify["run"]
        assert "--expect-hardened-runtime" not in verify["run"]
        for s in (arch, verify):
            assert "startsWith(matrix.leg, 'macos')" in s["if"]
        assert _legs()[leg]["chip"] in ("arm64", "x64")

    def test_chips_match_the_legs(self):
        legs = _legs()
        assert legs["macos-arm64"]["chip"] == "arm64"
        assert legs["macos-x64"]["chip"] == "x64"

    def test_the_bundle_check_is_for_an_unsigned_bundle_on_a_push(self):
        # DEC-170: no Developer ID, so no hardened-runtime demand, and no `release` condition:
        # it runs on pushes (HARDEN-09), after the package is built.
        verify = _step("Verify macOS bundle")
        assert "--expect-hardened-runtime" not in verify["run"]
        assert "inputs.release" not in verify["if"]
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index("Verify macOS bundle") > names.index(
            "Build Electron installers + artifacts"
        )


@pytest.mark.unit
class TestPackagedRun:
    """HARDEN-09: the packaged app is run on every leg, the whole suite on a release."""

    def test_the_packaged_app_is_found_per_system_the_way_electron_builder_writes_it(
        self,
    ):
        step = _step("Locate the packaged app")
        assert step["id"] == "app"
        assert step["working-directory"] == "apps/desktop-electron"
        run = step["run"]
        assert "release/win-unpacked/CuePoint.exe" in run
        assert (
            "release/${{ matrix.mac_dir }}/CuePoint.app/Contents/MacOS/CuePoint" in run
        )
        # The Linux file is named by the builder's own config, not a copy of it.
        assert "build.linux.executableName" in run
        assert "release/linux-unpacked/${name}" in run
        assert 'test -f "$exe"' in run

    def test_the_names_it_looks_for_are_what_the_builder_is_configured_to_write(self):
        package = json.loads(
            (_REPO_ROOT / "apps" / "desktop-electron" / "package.json").read_text(
                encoding="utf-8"
            )
        )["build"]
        assert package["linux"]["executableName"] == "cuepoint"
        assert package["productName"] == "CuePoint"
        assert package["win"]["target"] == ["nsis"]

    def test_it_runs_after_packaging_and_the_mac_bundle_check(self):
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index("Locate the packaged app") > names.index(
            "Verify macOS bundle"
        )
        assert names.index("Packaged app end-to-end") > names.index(
            "Locate the packaged app"
        )

    def test_it_runs_on_every_leg_against_the_located_app(self):
        step = _step("Packaged app end-to-end")
        assert step["id"] == "packaged-e2e"
        # No leg condition: all four run it.
        assert "matrix.leg" not in step["if"]
        assert step["working-directory"] == "apps/desktop-electron"
        assert step["env"]["CUEPOINT_E2E_EXECUTABLE"] == "${{ steps.app.outputs.exe }}"
        assert step["shell"] == "bash"

    def test_it_runs_the_smoke_subset_and_never_on_a_candidate(self):
        # A candidate's packed app is the parts jobs' to run: they wait for this leg anyway.
        step = _step("Packaged app end-to-end")
        assert " ".join(step["if"].split()) == (
            "${{ !cancelled() && steps.app.outcome == 'success' && "
            "needs.mode.outputs.mode != 'candidate' }}"
        )
        assert "playwright test --grep @packaged-smoke" in step["run"]
        assert "e2e_parts" not in step["run"]

    def test_linux_runs_it_under_xvfb_with_the_sound_device_set_up(self):
        run = _step("Packaged app end-to-end")["run"]
        assert 'if [ "$RUNNER_OS" = "Linux" ]' in run
        assert "xvfb-run -a npx playwright test --grep @packaged-smoke" in run
        audio = _step("Install mpv and a null sound device (Linux)")
        assert audio["if"] == "runner.os == 'Linux'"
        assert "GITHUB_ENV" in audio["run"]
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index(audio["name"]) < names.index("Playwright Electron smoke")

    def test_the_development_suite_names_no_leg_or_spec_of_its_own(self):
        # The Intel leg used to skip the specs that could launch a packaged app, because it ran
        # them packaged. Which specs a part runs is `e2e_parts.py`'s alone, so nothing is skipped
        # (TestSuiteInEqualParts runs the steps).
        for run in (
            _step("Playwright Electron smoke")["run"],
            _part_step("Playwright Electron smoke (one part)")["run"],
        ):
            assert "grep -L" not in run and "macos-x64" not in run
            assert ".spec" not in run and "--shard" not in run

    def test_no_source_map_may_ship_and_every_leg_looks(self):
        step = _step("Check no source map ships")
        assert "matrix.leg" not in step["if"]
        assert step["env"]["APP_EXE"] == "${{ steps.app.outputs.exe }}"
        run = step["run"]
        # The archive is app.asar: beside the exe on Windows and Linux, in Resources on a Mac.
        assert "/../Resources" in run and "/resources" in run
        assert "asar list" in run
        # The listing goes to a file and its exit code is checked, so a failed `asar list` fails
        # the step instead of counting zero maps.
        assert "asar list" in run and '> "$RUNNER_TEMP/asar-list.txt" ||' in run
        assert "| grep -c" not in run
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index("Locate the packaged app") < names.index(step["name"])

    def test_a_red_development_suite_does_not_hide_the_packaged_result(self):
        # The development suite fails the job before these would run under the default `success()`.
        for name in (
            "Locate the packaged app",
            "Packaged app end-to-end",
            "Check no source map ships",
        ):
            assert "!cancelled()" in _step(name)["if"], name
        assert (
            "steps.package.outcome == 'success'"
            in _step("Locate the packaged app")["if"]
        )
        assert (
            "steps.app.outcome == 'success'" in _step("Packaged app end-to-end")["if"]
        )

    def test_a_red_development_suite_does_not_skip_the_package_step(self):
        # Regression: `package` had no `if:`, so a red Playwright step skipped it, and with it
        # "Locate the packaged app" and "Packaged app end-to-end" (they need its outcome).
        package = _step("Build Electron installers + artifacts")
        assert package["id"] == "package"
        assert package["if"].replace(" ", "") == "${{!cancelled()}}"
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index(package["name"]) > names.index("Playwright Electron smoke")

    def test_the_renderer_unit_tests_run_on_linux_but_every_leg_keeps_its_packaged_run(
        self,
    ):
        # They are plain JavaScript in jsdom, the same on every system, so one Linux job of
        # their own runs them, in the Linux caller. Lint still runs everywhere, and the Intel
        # leg still runs the packaged app.
        job = _caller("linux-x64")["jobs"]["renderer-unit"]
        assert job["runs-on"] == "ubuntu-latest"
        assert "if" not in job and "needs" not in job
        unit = next(s for s in job["steps"] if s.get("name") == "Unit test renderer")
        assert unit["run"] == "npm test" and "if" not in unit
        assert unit["working-directory"] == "apps/desktop-electron/renderer"
        for needed in (
            "Checkout code",
            "Set up Node.js",
            "Install desktop dependencies",
        ):
            assert next(s for s in job["steps"] if s.get("name") == needed) == _step(
                needed
            )
        for other in _jobs().values():
            assert "Unit test renderer" not in [s.get("name") for s in other["steps"]]
        assert "if" not in _step("Lint renderer")
        assert _step("Lint renderer")["run"] == "npm run lint"
        assert "macos-x64" in _legs()
        assert "matrix.leg" not in _step("Packaged app end-to-end")["if"]
        assert "macos-x64" not in _step("Playwright Electron smoke")["run"]

    def test_the_job_and_the_packaged_run_have_a_timeout(self):
        job = _job()
        assert job["timeout-minutes"] == 150
        assert _step("Packaged app end-to-end")["timeout-minutes"] == 30

    def test_the_packaged_run_keeps_its_failures(self):
        for name in (
            "Print the packaged run's failure snapshots",
            "Upload the packaged run's failures",
        ):
            assert _step(name)["if"] == (
                "failure() && steps.packaged-e2e.outcome == 'failure'"
            )

    def test_playwright_is_installed_without_system_dependencies(self):
        # `--with-deps` must not be used on Ubuntu 26.04.
        runs = "\n".join(s.get("run", "") for s in _job()["steps"])
        assert "--with-deps" not in runs
        assert (
            _step("Install Playwright Chromium")["run"]
            == "npx playwright install chromium"
        )

    def test_every_spec_starts_the_app_through_the_helper(self):
        e2e = _REPO_ROOT / "apps" / "desktop-electron" / "e2e"
        helper = (e2e / "support" / "launchApp.ts").read_text(encoding="utf-8")
        assert "CUEPOINT_E2E_EXECUTABLE" in helper
        offenders = [
            path.name
            for path in sorted([*e2e.glob("*.ts"), *e2e.glob("capture/*.ts")])
            if re.search(r"\belectron\.launch\(", path.read_text(encoding="utf-8"))
        ]
        assert offenders == [], f"start the app with launchElectron: {offenders}"

    def test_the_smoke_subset_covers_start_import_play_export_and_quit(self):
        e2e = _REPO_ROOT / "apps" / "desktop-electron" / "e2e"
        tagged = {
            path.name
            for path in e2e.glob("*.spec.ts")
            if '"@packaged-smoke"' in path.read_text(encoding="utf-8")
        }
        assert tagged == {
            "smoke.spec.ts",  # start
            "libraryImport.spec.ts",  # import
            "playerQueue.spec.ts",  # play
            "rekordboxExport.spec.ts",  # export
            "engineLifetime.spec.ts",  # quit
        }


@pytest.mark.unit
class TestTheSmokeHasAScreen:
    def test_linux_runs_the_e2e_under_xvfb(self):
        # Regression: with no display each test waited out Playwright's launch timeout.
        step = _step("Playwright Electron smoke")
        assert step["shell"] == "bash"
        assert 'if [ "$RUNNER_OS" = "Linux" ]' in step["run"]
        assert "xvfb-run -a npm run test:e2e" in step["run"]


@pytest.mark.unit
class TestKeepsFilesOnFailure:
    def test_checksums_and_upload_run_after_a_failed_check_once_packaged(self):
        steps = _job()["steps"]
        package = _step("Build Electron installers + artifacts")
        assert package["id"] == "package"
        names = [s.get("name") for s in steps]
        for name in ("Generate SHA256SUMS", "Upload Electron artifacts"):
            assert _step(name)["if"] == "always() && steps.package.outcome == 'success'"
        # They come after the checks they must outlive.
        assert names.index("Generate SHA256SUMS") > names.index("Verify macOS bundle")
        assert names.index("Generate SHA256SUMS") > names.index(
            "Packaged app end-to-end"
        )


@pytest.mark.unit
class TestChecksums:
    def test_each_leg_writes_its_own_sums_file(self):
        run = _step("Generate SHA256SUMS")["run"]
        assert "generate_sha256_sums.py release --leg ${{ matrix.leg }}" in run


#: Parts per leg in a full run, and on a push (where a Mac runs its core specs only).
_PARTS = {"linux-x64": 3, "windows-x64": 3, "macos-arm64": 2, "macos-x64": 3}
_PUSH_PARTS = {**_PARTS, "macos-x64": 2}


@pytest.mark.unit
class TestSuiteInEqualParts:
    """The development-build suite runs in parts side by side (`scripts/e2e_parts.py`)."""

    def test_the_packaging_leg_runs_part_1_and_a_slim_job_each_other_part(self):
        job = _jobs()["desktop-e2e-part"]
        assert job["needs"] == "mode"
        assert job["strategy"]["matrix"] == {
            "include": "${{ fromJSON(needs.mode.outputs.others) }}"
        }

    def test_the_slim_job_never_stops_its_siblings(self):
        job = _jobs()["desktop-e2e-part"]
        assert job["strategy"]["fail-fast"] is False
        assert job["runs-on"] == "${{ matrix.runner }}"
        assert 60 <= job["timeout-minutes"] <= 150
        assert (
            job["env"]["CUEPOINT_BUILD_COMMIT"]
            == _job()["env"]["CUEPOINT_BUILD_COMMIT"]
        )

    def test_the_slim_job_is_set_up_as_the_leg_is_before_it_runs(self):
        names = [s.get("name") for s in _jobs()["desktop-e2e-part"]["steps"]]
        suite = names.index("Playwright Electron smoke (one part)")
        for needed in (
            "Checkout code",
            "Set up Node.js",
            "Set up Python",
            "Install Python dependencies",
            "Install desktop dependencies",
            "Build desktop shell",
            "Fetch player sidecar (mpv)",
            "Give the Windows runner a sound device",
            "Install Playwright Chromium",
            "Install mpv and a null sound device (Linux)",
        ):
            assert _part_step(needed) == _step(needed), needed
            assert names.index(needed) < suite, needed
        cache = "Cache Electron, electron-builder and Playwright downloads"
        assert _part_step(cache) == _step(cache)

    def test_each_part_keeps_its_failures_under_its_own_name(self):
        upload = _part_step("Upload Playwright failures")
        assert upload["if"] == "failure()"
        assert upload["with"]["name"] == (
            "playwright-failures-${{ matrix.leg }}-part-${{ matrix.part }}"
        )
        assert _part_step("Print Playwright failure snapshots") == _step(
            "Print Playwright failure snapshots"
        )


def _playwright_args(run: str, runner_os: str, core: str) -> list[str]:
    """Run a step's bash with `npm` and `xvfb-run` standing in; what Playwright was asked."""
    python = Path(sys.executable).as_posix()
    script = (
        f'python() {{ "{python}" "$@"; }}\n'
        'npm() { echo "npm $*"; }\n'
        'xvfb-run() { echo "xvfb $*"; }\n' + run
    )
    done = subprocess.run(
        [shutil.which("bash"), "-eo", "pipefail", "-c", script],
        cwd=_REPO_ROOT / "apps" / "desktop-electron",
        env={**os.environ, "RUNNER_OS": runner_os, "CORE": core},
        capture_output=True,
        text=True,
        check=True,
    )
    (line,) = done.stdout.splitlines()
    return line.split()


@pytest.mark.unit
@pytest.mark.skipif(sys.platform == "win32", reason="runs the steps' bash")
class TestThePartsRunEverySpecOnce:
    @pytest.mark.parametrize("push", [False, True])
    @pytest.mark.parametrize(
        ("leg", "runner_os"),
        [
            ("linux-x64", "Linux"),
            ("windows-x64", "Windows"),
            ("macos-arm64", "macOS"),
            ("macos-x64", "macOS"),
        ],
    )
    def test_the_leg_and_its_parts_together_run_the_suite(self, leg, runner_os, push):
        e2e = _REPO_ROOT / "apps" / "desktop-electron" / "e2e"
        every = sorted(f"e2e/{p.name}" for p in e2e.glob("*.spec.ts"))
        core = push and runner_os == "macOS"
        if core:
            timings = _REPO_ROOT / "scripts" / "e2e_timings.json"
            every = [f"e2e/{n}" for n in json.loads(timings.read_text())["core"]]
        parts = (_PUSH_PARTS if push else _PARTS)[leg]

        def filled(run: str, part: int) -> str:
            values = {"matrix.leg": leg, "matrix.parts": parts, "matrix.part": part}
            for key, value in values.items():
                run = run.replace("${{ %s }}" % key, str(value))
            assert "${{" not in run
            return run

        runs = [filled(_step("Playwright Electron smoke")["run"], 1)] + [
            filled(_part_step("Playwright Electron smoke (one part)")["run"], part)
            for part in range(2, parts + 1)
        ]
        asked: list[str] = []
        for run in runs:
            words = _playwright_args(run, runner_os, "true" if core else "false")
            paths = [w for w in words if w.endswith(".spec.ts")]
            assert paths, words
            rest = " ".join(w for w in words if not w.endswith(".spec.ts"))
            assert rest == (
                "xvfb -a npm run test:e2e --"
                if runner_os == "Linux"
                else "npm run test:e2e -- --grep-invert @dom-only"
            )
            asked += paths
        assert sorted(asked) == every

    def test_both_suite_steps_take_core_from_the_mode_job(self):
        for step in (
            _step("Playwright Electron smoke"),
            _part_step("Playwright Electron smoke (one part)"),
        ):
            assert step["env"] == {"CORE": "${{ needs.mode.outputs.core }}"}


_CANDIDATE = "needs.mode.outputs.mode == 'candidate'"


def _packed_step(name: str) -> dict:
    return next(
        s for s in _jobs()["desktop-packed-part"]["steps"] if s.get("name") == name
    )


@pytest.mark.unit
class TestACandidate:
    """A push to `feature` of an untagged version builds what the release publishes."""

    def test_it_needs_the_sentry_token_before_it_uploads_maps(self):
        step = _step("Require the Sentry token for a release candidate")
        assert step["if"] == f"{_CANDIDATE} && env.HAS_SENTRY_TOKEN != 'true'"
        assert "exit 1" in step["run"]
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index(step["name"]) < names.index("Upload source maps to Sentry")

    def test_the_release_files_are_kept_14_days_and_only_the_distributables(self):
        step = _step("Upload release files")
        # No status function: a leg that failed a check keeps no release files.
        assert step["if"] == _CANDIDATE
        assert step["with"]["name"] == "release-${{ matrix.leg }}"
        assert step["with"]["retention-days"] == 14
        assert step["with"]["if-no-files-found"] == "error"
        paths = step["with"]["path"]
        for needed in (
            "*.blockmap",
            "latest*.yml",
            "SHA256SUMS-${{ matrix.leg }}.txt",
            "CuePoint-*",
        ):
            assert needed in paths
        assert "**" not in paths

    def test_the_development_suite_is_left_to_the_packed_app(self):
        assert _step("Playwright Electron smoke")["if"] == (
            "needs.mode.outputs.mode != 'candidate'"
        )
        job = _jobs()["desktop-e2e-part"]
        assert " ".join(job["if"].split()) == (
            "needs.mode.outputs.mode != 'candidate' "
            "&& needs.mode.outputs.others != '[]'"
        )

    def test_the_sign_in_stand_in_still_runs_on_the_development_build(self):
        # The stand-in is honoured only by an unpackaged app; its specs skip on a packed one.
        step = _step("Beatport sign-in on the development build")
        assert step["if"] == _CANDIDATE
        assert (
            "xvfb-run -a npm run test:e2e -- e2e/beatportSignIn.spec.ts" in step["run"]
        )
        assert (
            "npm run test:e2e -- e2e/beatportSignIn.spec.ts"
            in step["run"].split("else")[1]
        )
        names = [s.get("name") for s in _job()["steps"]]
        assert names.index(step["name"]) < names.index("Upload Playwright failures")

    def test_the_leg_hands_the_unpacked_app_on_as_one_tar(self):
        pack = _step("Pack the unpacked app for the other parts")
        upload = _step("Upload the packed app")
        for step in (pack, upload):
            assert " ".join(step["if"].split()) == (
                "${{ !cancelled() && steps.app.outcome == 'success' && "
                f"{_CANDIDATE} }}}}"
            )
        # A tar keeps symlinks and permissions; relative paths, as GNU tar reads `D:` as a host.
        assert 'tar -cf packed-app.tar -C release "$folder"' in pack["run"]
        assert upload["with"]["name"] == "packed-app-${{ matrix.leg }}"
        assert upload["with"]["path"] == "apps/desktop-electron/packed-app.tar"
        assert upload["with"]["if-no-files-found"] == "error"
        names = [s.get("name") for s in _job()["steps"]]
        assert (
            names.index("Locate the packaged app")
            < names.index(pack["name"])
            < names.index(upload["name"])
            < names.index("Packaged app end-to-end")
        )

    def test_the_other_parts_wait_for_the_leg_and_run_even_if_it_failed_part_1(self):
        job = _jobs()["desktop-packed-part"]
        assert job["needs"] == ["mode", "desktop-electron"]
        assert job["if"] == f"${{{{ !cancelled() && {_CANDIDATE} }}}}"
        assert job["strategy"] == {
            "fail-fast": False,
            "matrix": {"include": "${{ fromJSON(needs.mode.outputs.others) }}"},
        }
        assert job["runs-on"] == "${{ matrix.runner }}"
        assert 60 <= job["timeout-minutes"] <= 210

    def test_the_other_parts_unpack_that_app_and_find_it_as_the_leg_does(self):
        names = [s.get("name") for s in _jobs()["desktop-packed-part"]["steps"]]
        download = _packed_step("Download the packed app")
        assert download["with"] == {
            "name": "packed-app-${{ matrix.leg }}",
            "path": "apps/desktop-electron/packed",
        }
        # First, so a leg that built no app costs the part seconds.
        assert names.index("Download the packed app") == 1
        unpack = _packed_step("Unpack the packed app")
        assert "tar -xf packed/packed-app.tar -C release" in unpack["run"]
        locate = _packed_step("Locate the packaged app")
        assert locate["run"] == _step("Locate the packaged app")["run"]
        suite = names.index("Packed app end-to-end (one part)")
        for needed in (
            "Checkout code",
            "Set up Node.js",
            "Set up Python",
            "Install Python dependencies",
            "Cache Electron, electron-builder and Playwright downloads",
            "Install desktop dependencies",
            "Build desktop shell",
            "Fetch player sidecar (mpv)",
            "Give the Windows runner a sound device",
            "Install Playwright Chromium",
            "Install mpv and a null sound device (Linux)",
        ):
            assert _packed_step(needed) == _step(needed), needed
            assert names.index(needed) < suite, needed
        step = _packed_step("Packed app end-to-end (one part)")
        assert step["env"] == {
            "CUEPOINT_E2E_EXECUTABLE": "${{ steps.app.outputs.exe }}"
        }
        assert _packed_step("Upload the packed run's failures")["with"]["name"] == (
            "playwright-packaged-failures-${{ matrix.leg }}-part-${{ matrix.part }}"
        )

    def test_a_windows_candidate_watches_the_runners_processes(self):
        step = _packed_step("Watch the runner's processes (Windows release)")
        assert "runner.os == 'Windows'" in step["if"]
        assert _CANDIDATE in step["if"]

    @pytest.mark.skipif(sys.platform == "win32", reason="runs the steps' bash")
    @pytest.mark.parametrize(
        ("leg", "runner_os"),
        [
            ("linux-x64", "Linux"),
            ("windows-x64", "Windows"),
            ("macos-arm64", "macOS"),
            ("macos-x64", "macOS"),
        ],
    )
    def test_the_parts_jobs_run_every_spec_once_on_the_packed_app(self, leg, runner_os):
        e2e = _REPO_ROOT / "apps" / "desktop-electron" / "e2e"
        every = sorted(f"e2e/{p.name}" for p in e2e.glob("*.spec.ts"))
        parts = _PARTS[leg]

        def asked(run: str, part: int) -> list[str]:
            for key, value in (("leg", leg), ("parts", parts), ("part", part)):
                run = run.replace("${{ matrix.%s }}" % key, str(value))
            assert "${{" not in run
            python = Path(sys.executable).as_posix()
            done = subprocess.run(
                [
                    shutil.which("bash"),
                    "-eo",
                    "pipefail",
                    "-c",
                    f'python() {{ "{python}" "$@"; }}\n'
                    'npx() { echo "$@"; }\n'
                    'xvfb-run() { shift; "$@"; }\n' + run,
                ],
                cwd=_REPO_ROOT / "apps" / "desktop-electron",
                env={**os.environ, "RUNNER_OS": runner_os},
                capture_output=True,
                text=True,
                check=True,
            )
            words = done.stdout.split()
            assert words[:2] == ["playwright", "test"]
            # No filter: the whole suite, `@dom-only` included, on every system.
            assert words[2:] and all(w.endswith(".spec.ts") for w in words[2:])
            return words[2:]

        run = _packed_step("Packed app end-to-end (one part)")["run"]
        assert "--packed" in run
        ran = [spec for part in range(1, parts + 1) for spec in asked(run, part)]
        assert sorted(ran) == every

    def test_no_more_than_five_mac_jobs_of_a_candidate_run_at_once(self):
        # A Mac's parts start when its leg has ended, so the most at once is every part.
        assert sum(_PARTS[leg] for leg in ("macos-arm64", "macos-x64")) <= 5


@pytest.mark.unit
class TestAReleaseCommitIsNeverCancelled:
    """A push whose head commit is `build: release ...` has a concurrency group of its own,
    per ref: the same commit on `main` or another branch never cancels `feature`'s."""

    _GROUP = (
        "${{ github.workflow }}-${{ startsWith(github.event.head_commit.message, "
        "'build: release') && format('{0}-{1}', github.ref, github.sha) || github.ref }}"
    )

    @pytest.mark.parametrize(
        "name", [*(c[0] for c in _CALLERS.values()), "release-gates.yml"]
    )
    def test_its_group_is_its_ref_and_sha(self, name):
        group = self._GROUP
        if name.startswith("desktop-"):
            # The nightly's full run is on `feature` too: in the push's group, each would
            # cancel the other.
            group += "${{ inputs.full && '-full' || '' }}"
        assert _load(_WORKFLOWS / name)["concurrency"]["group"] == group
