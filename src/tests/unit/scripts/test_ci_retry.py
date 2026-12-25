"""`ci-retry.yml` re-runs failed jobs only when every one of them was GitHub's fault.

The answers below are the shapes the API gives for a run's jobs and a job's annotations.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_WORKFLOWS = _ROOT / ".github" / "workflows"


@pytest.fixture(scope="module")
def retry():
    spec = importlib.util.spec_from_file_location(
        "ci_retry", _ROOT / "scripts" / "ci_retry.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["ci_retry"] = module
    spec.loader.exec_module(module)
    return module


def _load(name: str) -> dict:
    data = yaml.safe_load((_WORKFLOWS / name).read_text(encoding="utf-8"))
    if True in data:
        data["on"] = data.pop(True)
    return data


def _job(conclusion: str, *steps: tuple[str, str], id: int = 1) -> dict:
    return {
        "id": id,
        "conclusion": conclusion,
        "check_run_url": f"https://api.github.com/repos/o/r/check-runs/{id}",
        "steps": [
            {"name": name, "conclusion": result, "number": n}
            for n, (name, result) in enumerate(steps, 1)
        ],
    }


_NOT_ACQUIRED = [
    {
        "annotation_level": "failure",
        "message": "The job was not acquired by Runner of type hosted even after "
        "multiple attempts",
    }
]
_LOST = [
    {
        "annotation_level": "failure",
        "message": "The hosted runner: GitHub Actions 12 lost communication with the "
        "server. Anything in your workflow that terminates the runner process...",
    }
]
_EXIT = [
    {"annotation_level": "failure", "message": "Process completed with exit code 1."}
]
_CANCELED = [{"annotation_level": "failure", "message": "The operation was canceled."}]


class TestOneJob:
    @pytest.mark.parametrize("conclusion", ["cancelled", "failure"])
    def test_no_runner_took_it(self, retry, conclusion):
        assert retry.githubs_fault(_job(conclusion), _NOT_ACQUIRED)

    def test_a_person_cancelled_it_before_it_started(self, retry):
        assert not retry.githubs_fault(_job("cancelled"), [])
        assert not retry.githubs_fault(_job("cancelled"), _CANCELED)

    def test_a_person_cancelled_it_while_it_ran(self, retry):
        job = _job("cancelled", ("Set up job", "success"), ("Bench", "cancelled"))
        assert not retry.githubs_fault(job, _CANCELED)

    @pytest.mark.parametrize("left", [None, "cancelled"])
    def test_the_runner_was_lost(self, retry, left):
        job = _job("failure", ("Set up job", "success"), ("Playwright", left))
        assert retry.githubs_fault(job, _LOST)

    def test_a_test_that_failed_before_the_runner_was_lost_is_a_failed_test(
        self, retry
    ):
        job = _job("failure", ("Run unit tests", "failure"), ("Bench", "cancelled"))
        assert not retry.githubs_fault(job, _LOST)

    def test_a_lost_runner_after_a_failed_download_is_githubs(self, retry):
        job = _job("failure", ("Install dependencies", "failure"))
        assert retry.githubs_fault(job, _LOST)

    def test_a_download_failed(self, retry):
        job = _job(
            "failure",
            ("Set up job", "success"),
            ("Install desktop dependencies", "failure"),
            # What ran after it, whatever came of it, ran without them.
            ("Build Electron installers + artifacts", "failure"),
        )
        assert retry.githubs_fault(job, _EXIT)

    @pytest.mark.parametrize(
        "step",
        ["Playwright Electron smoke", "Unit test renderer", "Run unit tests", "Bench"],
    )
    def test_a_failed_test_is_never_retried(self, retry, step):
        job = _job("failure", ("Set up job", "success"), (step, "failure"))
        assert not retry.githubs_fault(job, _EXIT)

    def test_a_test_that_failed_before_a_download_is_a_failed_test(self, retry):
        job = _job(
            "failure",
            ("Run unit tests", "failure"),
            ("Download the packed app", "failure"),
        )
        assert not retry.githubs_fault(job, _EXIT)

    @pytest.mark.parametrize("conclusion", ["failure", "timed_out"])
    def test_a_failure_nobody_can_place_is_not_retried(self, retry, conclusion):
        assert not retry.githubs_fault(_job(conclusion), [])


class _Api:
    """A run of workflow 5, its attempt's jobs and the other runs of its branch."""

    def __init__(self, jobs, *, newer=False, message="fix: a thing") -> None:
        self.jobs = jobs
        self.asked: list[str] = []
        self.run = {
            "id": 77,
            "workflow_id": 5,
            "head_branch": "phase_1/x",
            "event": "push",
            "run_number": 10,
            "head_commit": {"message": message},
        }
        self.runs = [{"run_number": 11 if newer else 9}, {"run_number": 10}]

    def __call__(self, path):
        self.asked.append(path)
        if "/annotations" in path:
            return _LOST
        if "/workflows/" in path:
            return {"workflow_runs": self.runs}
        if "/jobs?" not in path:
            return self.run
        page = int(path.rsplit("page=", 1)[1])
        return {
            "total_count": len(self.jobs),
            "jobs": self.jobs[(page - 1) * 100 : page * 100],
        }


class TestTheRun:
    def _retry(self, retry, *jobs, attempt=1, notes=None):
        notes = notes or {}
        return retry.should_retry(attempt, list(jobs), lambda job: notes[job["id"]])

    def test_every_failed_job_must_be_githubs(self, retry):
        lost = _job("failure", id=1)
        test = _job("failure", ("Run unit tests", "failure"), id=2)
        notes = {1: _LOST, 2: _EXIT}
        fine = _job("success", id=3), _job("skipped", id=4)
        assert self._retry(retry, lost, *fine, notes=notes)
        assert not self._retry(retry, lost, test, notes=notes)

    @pytest.mark.parametrize(("attempt", "again"), [(1, True), (2, True), (3, False)])
    def test_three_tries_at_most(self, retry, attempt, again):
        job = _job("failure")
        assert self._retry(retry, job, attempt=attempt, notes={1: _LOST}) is again

    def test_a_run_with_no_failed_job_is_left_alone(self, retry):
        assert not self._retry(retry, _job("success"))
        assert not self._retry(retry)

    def test_it_reads_every_page_of_the_attempts_jobs_and_re_runs_failed_ones(
        self, retry
    ):
        ran: list[str] = []
        jobs = [_job("success", id=n) for n in range(100)] + [_job("failure", id=200)]
        api = _Api(jobs)

        assert retry.run(api, ran.append, "o/r", "77", 2) is True
        assert ran == ["repos/o/r/actions/runs/77/rerun-failed-jobs"]
        assert (
            "repos/o/r/actions/runs/77/attempts/2/jobs?per_page=100&page=1" in api.asked
        )
        assert "repos/o/r/check-runs/200/annotations?per_page=100" in api.asked

    def _ran(self, retry, api) -> bool:
        ran: list[str] = []
        again = retry.run(api, ran.append, "o/r", "77", 1)
        assert bool(ran) is again
        return again

    def test_only_the_newest_run_of_its_workflow_branch_and_event_is_re_run(
        self, retry
    ):
        api = _Api([_job("failure", id=200)])
        assert self._ran(retry, api)
        (listed,) = [p for p in api.asked if "/workflows/" in p]
        assert listed.startswith("repos/o/r/actions/workflows/5/runs?")
        assert "branch=phase_1%2Fx" in listed and "event=push" in listed
        # A newer commit's run is going: this re-run would cancel it.
        api = _Api([_job("failure", id=200)], newer=True)
        assert not self._ran(retry, api)

    def test_a_release_commit_has_a_group_of_its_own_and_is_re_run(self, retry):
        api = _Api(
            [_job("failure", id=200)], newer=True, message="build: release 1.0.8\n\nx"
        )
        assert self._ran(retry, api)

    @pytest.mark.parametrize("broken", ["/runs/77", "/workflows/", "/jobs", "/annot"])
    def test_an_api_error_means_no_retry(self, retry, broken):
        inner = _Api([_job("failure", id=200)])

        def api(path):
            if broken in path:
                raise subprocess.CalledProcessError(1, "gh", stderr="502")
            return inner(path)

        assert not self._ran(retry, api)

    def _follow(self, retry, *tries, refuse=False, once=False):
        """What ``follow`` re-ran of a run whose tries end so: each a failed job's note, or None."""
        api, ran, waits = _Api([_job("failure", id=200)]), [], []
        api.run |= {"status": "in_progress", "run_attempt": 1, "conclusion": None}

        def ask(path):
            if "/annotations" in path:
                return tries[api.run["run_attempt"] - 1]
            return api(path)

        def post(path):
            if refuse:
                raise subprocess.CalledProcessError(1, "gh", stderr="403")
            ran.append(api.run["run_attempt"])

        def wait():
            waits.append(1)
            assert len(waits) < 30, "it never stops"
            # Two waits a try: GitHub shows the ended try for a moment after the re-run.
            if len(waits) % 2 == 0:
                if api.run["status"] == "completed":
                    api.run |= {"status": "in_progress"}
                    api.run["run_attempt"] += 1
                note = tries[api.run["run_attempt"] - 1]
                good = note is None
                api.jobs = [_job("success" if good else "failure", id=200)]
                api.run |= {
                    "status": "completed",
                    "conclusion": "success" if good else "failure",
                }

        retry.follow(ask, post, "o/r", ["77"], wait, once=once)
        return ran

    def test_it_stays_with_a_run_until_it_is_green_or_out_of_tries(self, retry):
        assert self._follow(retry, None) == []
        assert self._follow(retry, _LOST, None) == [1]
        assert self._follow(retry, _LOST, _LOST, _LOST) == [1, 2]

    def test_once_leaves_the_next_end_to_the_workflow_it_starts(self, retry):
        assert self._follow(retry, _LOST, _LOST, once=True) == [1]
        run = _load("ci-retry.yml")["jobs"]["retry"]["steps"][-1]["run"]
        assert " --once " in run

    def test_it_leaves_a_run_whose_test_failed_or_that_is_going_again(self, retry):
        assert self._follow(retry, _EXIT) == []
        assert self._follow(retry, _LOST, refuse=True) == []

    def test_it_asks_again_when_the_api_does_not_answer(self, retry):
        answers = [None, {"status": "completed", "run_attempt": 3, "conclusion": "x"}]

        def api(path):
            answer = answers.pop(0) if "/jobs" not in path else {"jobs": []}
            if answer is None:
                raise subprocess.CalledProcessError(1, "gh", stderr="502")
            return answer | {"total_count": 0}

        waits: list[int] = []
        retry.follow(api, waits.append, "o/r", ["77"], lambda: waits.append(1))
        assert waits == [1]

    def test_no_runs_is_nothing_to_do(self, retry):
        assert retry.main(["--repo", "o/r"]) == 0

    def test_the_download_steps_it_names_exist(self, retry):
        names = {
            step.get("name")
            for path in _WORKFLOWS.glob("*.yml")
            for job in _load(path.name)["jobs"].values()
            for step in job.get("steps", [])
        }
        # The runner's own, and a `uses:` step with no name.
        own = {"Set up job", "Run actions/checkout@v4"}
        assert retry.DOWNLOAD_STEPS - own <= names


class TestTheRetryWorkflow:
    @pytest.fixture(scope="class")
    def workflow(self):
        return _load("ci-retry.yml")

    def test_it_watches_the_runs_that_matter_by_their_names(self, workflow):
        on = workflow["on"]["workflow_run"]
        assert on["types"] == ["completed"]
        files = [
            "desktop-windows.yml",
            "desktop-linux.yml",
            "desktop-macos-arm64.yml",
            "desktop-macos-x64.yml",
            "release-gates.yml",
            "scale.yml",
            "release.yml",
        ]
        assert on["workflows"] == [_load(f)["name"] for f in files]

    def test_only_its_one_job_may_write_and_it_runs_no_code_of_the_run(self, workflow):
        assert workflow["permissions"] == {}
        (job,) = workflow["jobs"].values()
        assert job["permissions"] == {
            "actions": "write",
            "checks": "read",
            "contents": "read",
        }
        assert "run_attempt < 3" in job["if"]
        checkout, step = job["steps"]
        # No `ref`: the default branch's script, never the run's commit.
        assert "with" not in checkout
        assert step["env"] == {
            "GH_TOKEN": "${{ github.token }}",
            "RUN_ID": "${{ github.event.workflow_run.id }}",
        }
        assert "${{" not in step["run"]


def test_a_re_run_job_can_upload_again_wherever_a_retry_reaches():
    watched = _load("ci-retry.yml")["on"]["workflow_run"]["workflows"]
    for path in [*_WORKFLOWS.glob("*.yml")]:
        workflow = _load(path.name)
        # `desktop-leg.yml` is called by the four desktop workflows.
        if workflow.get("name") not in watched and path.name != "desktop-leg.yml":
            continue
        for job in workflow["jobs"].values():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("actions/upload-artifact@"):
                    assert step["with"].get("overwrite") is True, (path.name, step)


class TestTheNightly:
    @pytest.fixture(scope="class")
    def workflow(self):
        return _load("nightly.yml")

    def test_every_night_and_by_hand(self, workflow):
        assert workflow["on"] == {
            "schedule": [{"cron": "17 19 * * *"}],
            "workflow_dispatch": None,
        }
        assert workflow["permissions"] == {}
        (job,) = workflow["jobs"].values()
        assert job["permissions"] == {
            "actions": "write",
            "checks": "read",
            "contents": "read",
        }
        # It stays with its runs: `ci-retry.yml` never hears of them.
        assert "scripts/ci_retry.py" in job["steps"][-1]["run"]

    def _night(self, workflow, tmp_path, *, counts: dict[str, str], head_code=0):
        (job,) = workflow["jobs"].values()
        _, step, _ = job["steps"]
        assert step["shell"] == "bash" and "${{" not in step["run"]
        cases = "\n".join(
            f'    *workflows/{name}/runs*) printf "%s" "{count}" ;;'
            for name, count in counts.items()
        )
        gh = tmp_path / "gh"
        gh.write_text(
            "#!/usr/bin/env bash\n"
            'if [ "$1" = workflow ]; then echo "$*" >> "$CALLS"; exit 0; fi\n'
            'case "$2" in\n'
            f"    */git/ref/heads/feature) echo abc123; exit {head_code} ;;\n"
            f"{cases}\n"
            "    *) exit 1 ;;\n"
            "esac\n"
        )
        gh.chmod(0o755)
        calls = tmp_path / "calls"
        calls.write_text("")
        done = subprocess.run(
            [shutil.which("bash"), "-eo", "pipefail", "-c", step["run"]],
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "CALLS": str(calls),
                "GITHUB_REPOSITORY": "o/r",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, calls.read_text().splitlines()

    _ALL = ("desktop-macos-arm64.yml", "desktop-macos-x64.yml", "scale.yml")

    @pytest.mark.skipif(sys.platform == "win32", reason="a stand-in `gh` shell script")
    def test_a_new_head_gets_both_macs_in_full_and_the_four_speed_checks(
        self, workflow, tmp_path
    ):
        code, calls = self._night(
            workflow, tmp_path, counts={name: "0" for name in self._ALL}
        )
        assert code == 0
        start = "workflow run {} --repo o/r --ref feature -f {}"
        assert calls == [
            start.format("desktop-macos-arm64.yml", "full=true"),
            start.format("desktop-macos-x64.yml", "full=true"),
            start.format("scale.yml", "above_reference=false"),
        ]

    @pytest.mark.skipif(sys.platform == "win32", reason="a stand-in `gh` shell script")
    def test_a_head_already_measured_starts_nothing(self, workflow, tmp_path):
        counts = {name: "1" for name in self._ALL}
        assert self._night(workflow, tmp_path, counts=counts) == (0, [])

    @pytest.mark.skipif(sys.platform == "win32", reason="a stand-in `gh` shell script")
    def test_only_what_has_no_green_night_is_started(self, workflow, tmp_path):
        counts = {name: "1" for name in self._ALL} | {"desktop-macos-x64.yml": "0"}
        _, calls = self._night(workflow, tmp_path, counts=counts)
        assert [c.split()[2] for c in calls] == ["desktop-macos-x64.yml"]

    @pytest.mark.skipif(sys.platform == "win32", reason="a stand-in `gh` shell script")
    def test_without_the_head_nothing_starts_and_it_says_so(self, workflow, tmp_path):
        code, calls = self._night(workflow, tmp_path, counts={}, head_code=1)
        assert code != 0 and calls == []
