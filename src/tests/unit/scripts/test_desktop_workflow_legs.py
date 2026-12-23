"""The desktop workflow builds four legs named by system and chip (DIST-02, DEC-129)."""

from __future__ import annotations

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
_WORKFLOW = (
    Path(__file__).resolve().parents[4]
    / ".github"
    / "workflows"
    / "desktop-electron.yml"
)


def _jobs() -> dict:
    return yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def _job() -> dict:
    return _jobs()["desktop-electron"]


def _part_step(name: str) -> dict:
    return next(
        s for s in _jobs()["desktop-e2e-part"]["steps"] if s.get("name") == name
    )


def _legs() -> dict[str, dict]:
    return {leg["leg"]: leg for leg in _job()["strategy"]["matrix"]["include"]}


def _step(name: str) -> dict:
    return next(s for s in _job()["steps"] if s.get("name") == name)


@pytest.mark.unit
class TestLegs:
    def test_four_legs_with_runners_and_chips(self):
        legs = _legs()
        assert {k: (v["runner"], v["builder_arch"]) for k, v in legs.items()} == {
            "windows-x64": ("windows-latest", ""),
            "linux-x64": ("ubuntu-latest", ""),
            "macos-arm64": ("macos-latest", "--arm64"),
            "macos-x64": ("macos-15-intel", "--x64"),
        }

    def test_mac_legs_name_their_output_folder(self):
        legs = _legs()
        assert legs["macos-arm64"]["mac_dir"] == "mac-arm64"
        assert legs["macos-x64"]["mac_dir"] == "mac"

    def test_fail_fast_is_off_and_runner_and_artifact_come_from_the_leg(self):
        job = _job()
        assert job["strategy"]["fail-fast"] is False
        assert job["runs-on"] == "${{ matrix.runner }}"
        upload = _step("Upload Electron artifacts")
        assert upload["with"]["name"] == "desktop-electron-${{ matrix.leg }}"

    def test_package_passes_the_chip(self):
        assert _step("Build Electron installers + artifacts")["run"] == (
            "npm run package -- ${{ matrix.builder_arch }}"
        )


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

    def test_a_push_runs_the_smoke_subset_and_a_release_the_whole_suite(self):
        step = _step("Packaged app end-to-end")
        assert (
            step["env"]["RELEASE_RUN"] == "${{ inputs.release && 'true' || 'false' }}"
        )
        run = step["run"]
        assert 'if [ "$RELEASE_RUN" = "true" ]' in run
        assert 'filter=""' in run
        assert 'filter="--grep @packaged-smoke"' in run
        assert "playwright test $filter" in run

    def test_linux_runs_it_under_xvfb_with_the_sound_device_set_up(self):
        run = _step("Packaged app end-to-end")["run"]
        assert 'if [ "$RUNNER_OS" = "Linux" ]' in run
        assert "xvfb-run -a npx playwright test $filter" in run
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
        # their own runs them, on a release too. Lint still runs everywhere, and the Intel
        # leg still runs the packaged app.
        job = _jobs()["renderer-unit"]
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
        assert "Unit test renderer" not in [s.get("name") for s in _job()["steps"]]
        assert "if" not in _step("Lint renderer")
        assert _step("Lint renderer")["run"] == "npm run lint"
        assert "macos-x64" in _legs()
        assert "matrix.leg" not in _step("Packaged app end-to-end")["if"]
        assert "macos-x64" not in _step("Playwright Electron smoke")["run"]

    def test_the_job_and_the_packaged_run_have_a_timeout(self):
        job = _job()
        # A release gets longer (the v1.0.0 Intel leg ran out of 150 minutes); both stay
        # far under the 6 hours GitHub allows.
        limits = re.findall(r"\d+", str(job["timeout-minutes"]))
        assert "inputs.release" in job["timeout-minutes"]
        assert limits and all(60 <= int(n) <= 360 for n in limits)
        step_timeout = _step("Packaged app end-to-end")["timeout-minutes"]
        assert "inputs.release" in step_timeout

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

    def test_a_run_in_progress_is_cancelled_except_on_main_and_tags(self):
        workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
        assert workflow["concurrency"]["cancel-in-progress"] == (
            "${{ github.ref != 'refs/heads/main' && !startsWith(github.ref, 'refs/tags/') }}"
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


#: Parts per leg: about equal minutes of the development-build suite in each.
_PARTS = {"linux-x64": 3, "windows-x64": 3, "macos-arm64": 2, "macos-x64": 2}


def _part_rows() -> list[dict]:
    return _jobs()["desktop-e2e-part"]["strategy"]["matrix"]["include"]


@pytest.mark.unit
class TestSuiteInEqualParts:
    """The development-build suite runs in parts side by side (`scripts/e2e_parts.py`)."""

    def test_the_packaging_leg_runs_part_1_and_a_slim_job_each_other_part(self):
        legs = _legs()
        assert {k: v["e2e_parts"] for k, v in legs.items()} == _PARTS
        assert sorted(
            (row["leg"], row["runner"], row["part"], row["parts"])
            for row in _part_rows()
        ) == sorted(
            (leg, legs[leg]["runner"], part, n)
            for leg, n in _PARTS.items()
            for part in range(2, n + 1)
        )

    def test_the_slim_job_runs_on_a_push_only_and_never_stops_its_siblings(self):
        job = _jobs()["desktop-e2e-part"]
        assert job["if"] == "${{ !inputs.release }}"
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


def _playwright_args(run: str, leg: str, runner_os: str) -> list[str]:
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
        env={**os.environ, "RUNNER_OS": runner_os},
        capture_output=True,
        text=True,
        check=True,
    )
    (line,) = done.stdout.splitlines()
    return line.split()


@pytest.mark.unit
@pytest.mark.skipif(sys.platform == "win32", reason="runs the steps' bash")
class TestThePartsRunEverySpecOnce:
    @pytest.mark.parametrize(
        ("leg", "runner_os"),
        [
            ("linux-x64", "Linux"),
            ("windows-x64", "Windows"),
            ("macos-arm64", "macOS"),
            ("macos-x64", "macOS"),
        ],
    )
    def test_the_leg_and_its_parts_together_run_the_whole_suite(self, leg, runner_os):
        e2e = _REPO_ROOT / "apps" / "desktop-electron" / "e2e"
        every = sorted(f"e2e/{p.name}" for p in e2e.glob("*.spec.ts"))

        def filled(run: str, part: int) -> str:
            values = {
                "matrix.leg": leg,
                "matrix.e2e_parts": _PARTS[leg],
                "matrix.parts": _PARTS[leg],
                "matrix.part": part,
            }
            for key, value in values.items():
                run = run.replace("${{ %s }}" % key, str(value))
            assert "${{" not in run
            return run

        runs = [filled(_step("Playwright Electron smoke")["run"], 1)] + [
            filled(
                _part_step("Playwright Electron smoke (one part)")["run"], row["part"]
            )
            for row in _part_rows()
            if row["leg"] == leg
        ]
        asked: list[str] = []
        for run in runs:
            words = _playwright_args(run, leg, runner_os)
            paths = [w for w in words if w.endswith(".spec.ts")]
            assert paths, words
            rest = " ".join(w for w in words if not w.endswith(".spec.ts"))
            assert rest == (
                "xvfb -a npm run test:e2e --"
                if runner_os == "Linux"
                else "npm run test:e2e -- --grep-invert @dom-only"
            )
            asked += paths
        assert len(runs) == _PARTS[leg]
        assert sorted(asked) == every
