"""`scripts/release_collect.py`: a release takes the files `feature`'s own runs built and checked."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_SCRIPT = _ROOT / "scripts" / "release_collect.py"
SHA = "a" * 40
LEGS = ("windows-x64", "linux-x64", "macos-arm64", "macos-x64")
DESKTOP = tuple(
    f"desktop-{name}.yml" for name in ("windows", "linux", "macos-arm64", "macos-x64")
)
SCALE_FILES = [
    f"scale-json-{leg}-{half}"
    for leg in ("windows-x64", "linux-x64")
    for half in ("library", "rest")
]


@pytest.fixture(scope="module")
def collect():
    spec = importlib.util.spec_from_file_location("release_collect", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["release_collect"] = module
    spec.loader.exec_module(module)
    return module


_PARTS = {"windows-x64": 3, "linux-x64": 3, "macos-arm64": 2, "macos-x64": 3}
_SCALE_JOBS = [
    f"Scale {leg} ({half})"
    for leg in ("windows-x64", "linux-x64")
    for half in ("library", "rest")
]


def _job(name: str, conclusion: str | None = "success") -> dict:
    return {"name": name, "conclusion": conclusion}


def _packed(leg: str) -> list[dict]:
    n = _PARTS[leg]
    return [_job(f"leg / Packed part {i}/{n} ({leg})") for i in range(1, n + 1)]


def _run(
    number: int = 1,
    status: str = "completed",
    conclusion="success",
    attempt: int = 1,
) -> dict:
    return {
        "run_attempt": attempt,
        "id": number,
        "run_number": number,
        "status": status,
        "conclusion": conclusion,
        "html_url": f"https://github.example/runs/{number}",
    }


class Api:
    """The API's answers: each workflow's push runs on `feature`, and each run's artifacts."""

    def __init__(self) -> None:
        self.files = [*DESKTOP, "release-gates.yml", "scale.yml"]
        self.runs = {f: [_run(i + 1)] for i, f in enumerate(self.files)}
        self.artifacts = {
            **{i + 1: [f"release-{leg}"] for i, leg in enumerate(LEGS)},
            5: [],
            6: list(SCALE_FILES),
        }
        self.jobs = {
            **{i + 1: _packed(leg) for i, leg in enumerate(LEGS)},
            5: [],
            6: [_job(name) for name in _SCALE_JOBS],
        }
        self.expired: set[str] = set()
        self.asked: list[str] = []

    def __call__(self, path: str) -> dict:
        self.asked.append(path)
        if "/workflows/" in path:
            name = path.split("/workflows/")[1].split("/")[0]
            return {"workflow_runs": self.runs[name]}
        run = int(path.split("/runs/")[1].split("/")[0])
        if "/jobs?" in path:
            return {"total_count": len(self.jobs[run]), "jobs": self.jobs[run]}
        return {
            "artifacts": [
                {"name": n, "expired": n in self.expired} for n in self.artifacts[run]
            ]
        }


def _look(collect, api, scale=True):
    return collect.look(api, "o/r", SHA, scale=scale)


class TestOneLook:
    def test_everything_green_is_ready_with_each_legs_run(self, collect):
        api = Api()
        state, _, runs = _look(collect, api)
        assert state == "ready"
        assert runs == {leg: i + 1 for i, leg in enumerate(LEGS)}
        for path in (p for p in api.asked if "/workflows/" in p):
            assert f"head_sha={SHA}" in path
            assert "branch=feature" in path and "event=push" in path

    def test_the_newest_run_counts(self, collect):
        api = Api()
        api.runs[DESKTOP[0]] = [_run(9, "completed", "failure"), _run(1)]
        state, message, _ = _look(collect, api)
        assert state == "red" and "runs/9" in message

    @pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out"])
    @pytest.mark.parametrize("name", [*DESKTOP, "release-gates.yml", "scale.yml"])
    def test_a_red_run_is_told_with_its_link(self, collect, name, conclusion):
        api = Api()
        api.runs[name] = [_run(7, "completed", conclusion)]
        # Even while another is still going.
        api.runs[DESKTOP[1] if name != DESKTOP[1] else DESKTOP[2]] = [
            _run(8, "in_progress", None)
        ]
        state, message, _ = _look(collect, api)
        assert state == "red"
        assert "https://github.example/runs/7" in message and name in message

    @pytest.mark.parametrize("status", ["queued", "in_progress", "waiting"])
    def test_a_run_still_going_is_waited_for(self, collect, status):
        api = Api()
        api.runs["release-gates.yml"] = [_run(5, status, None)]
        assert _look(collect, api)[0] == "wait"

    def test_no_run_yet_is_told_apart(self, collect):
        api = Api()
        api.runs["scale.yml"] = []
        state, message, _ = _look(collect, api)
        assert state == "missing" and "scale.yml" in message

    @pytest.mark.parametrize("run", [1, 2, 3, 4])
    def test_a_run_that_was_no_candidate_never_counts(self, collect, run):
        api = Api()
        api.artifacts[run] = [f"desktop-electron-{LEGS[run - 1]}"]
        state, message, _ = _look(collect, api)
        assert state == "unfit" and f"release-{LEGS[run - 1]}" in message

    def test_a_run_that_was_no_candidate_is_told_while_others_still_go(self, collect):
        api = Api()
        api.artifacts[1] = []
        api.runs[DESKTOP[1]] = [_run(2, "in_progress", None)]
        api.runs[DESKTOP[2]] = [_run(3, "completed", "failure")]
        assert _look(collect, api)[0] == "unfit"

    @pytest.mark.parametrize("leg", LEGS)
    @pytest.mark.parametrize("left", ["skipped", "failure", "missing"])
    def test_the_latest_attempt_itself_must_have_been_a_candidate(
        self, collect, leg, left
    ):
        # The release files of an earlier attempt are still on the run.
        api = Api()
        number = LEGS.index(leg) + 1
        api.runs[DESKTOP[number - 1]] = [_run(number, attempt=2)]
        parts = _packed(leg)
        if left == "missing":
            parts.pop()
        else:
            parts[-1]["conclusion"] = left
        api.jobs[number] = [_job("leg / mode"), *parts]
        state, message, _ = _look(collect, api)
        assert state == "unfit" and DESKTOP[number - 1] in message
        assert f"repos/o/r/actions/runs/{number}/attempts/2/jobs" in " ".join(api.asked)

    @pytest.mark.parametrize("gone", _SCALE_JOBS)
    def test_the_latest_scale_attempt_must_have_measured(self, collect, gone):
        api = Api()
        api.jobs[6] = [_job(n) for n in _SCALE_JOBS if n != gone]
        state, message, _ = _look(collect, api)
        assert state == "unfit" and gone in message

    def test_every_page_of_jobs_is_read(self, collect):
        api = Api()
        rest = [_job(f"other {n}") for n in range(100)]
        jobs = rest + _packed("windows-x64")

        def paged(path):
            if "/runs/1/attempts/1/jobs?" in path:
                page = int(path.rsplit("page=", 1)[1])
                return {
                    "total_count": len(jobs),
                    "jobs": jobs[(page - 1) * 100 : page * 100],
                }
            return api(path)

        assert collect.look(paged, "o/r", SHA, scale=True)[0] == "ready"

    def test_files_past_their_14_days_never_count(self, collect):
        api = Api()
        api.expired = {"release-linux-x64"}
        assert _look(collect, api)[0] == "unfit"

    @pytest.mark.parametrize("gone", SCALE_FILES)
    def test_a_scale_run_that_measured_nothing_never_counts(self, collect, gone):
        api = Api()
        api.artifacts[6] = [f for f in SCALE_FILES if f != gone]
        state, message, _ = _look(collect, api)
        assert state == "unfit" and gone in message

    def test_a_test_tag_asks_no_scale_run(self, collect):
        api = Api()
        api.runs["scale.yml"] = [_run(6, "completed", "failure")]
        assert _look(collect, api, scale=False)[0] == "ready"
        assert not any("scale.yml" in p for p in api.asked)


class TestWaiting:
    def _wait(self, collect, answers):
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        def look(_api, _repo, _sha, *, scale):
            answer = answers(clock[0])
            if isinstance(answer, Exception):
                raise answer
            return answer, answer, {"linux-x64": 1}

        collect.look, real = look, collect.look
        try:
            return collect.wait(
                None, "o/r", SHA, scale=True, sleep=sleep, clock=lambda: clock[0]
            ), clock[0]
        finally:
            collect.look = real

    def test_it_waits_until_ready(self, collect):
        runs, waited = self._wait(collect, lambda t: "ready" if t > 600 else "wait")
        assert runs == {"linux-x64": 1} and 600 < waited < 800

    def test_no_candidate_stops_at_once(self, collect):
        with pytest.raises(SystemExit):
            self._wait(collect, lambda t: "unfit" if t < 1 else "ready")

    def test_a_red_run_has_15_minutes_to_be_re_run(self, collect):
        # Red, then a newer attempt going, then green.
        def answers(t):
            return "red" if t < 600 else "wait" if t < 3000 else "ready"

        assert self._wait(collect, answers)[0]
        assert self._wait(collect, lambda t: "red" if t < 800 else "ready")[0]

    def test_a_run_that_stays_red_stops_the_release(self, collect, capsys):
        with pytest.raises(SystemExit, match="red"):
            self._wait(collect, lambda t: "red" if t <= 16 * 60 else "ready")
        # The link is printed as soon as it is seen, and once.
        assert capsys.readouterr().err.count("::warning::red") == 1

    def test_it_gives_up_after_2_hours(self, collect):
        with pytest.raises(SystemExit):
            self._wait(collect, lambda t: "wait" if t <= 2 * 3600 else "ready")

    def test_a_run_that_never_appears_is_given_up_on_sooner(self, collect):
        assert self._wait(collect, lambda t: "missing" if t < 300 else "ready")[0]
        with pytest.raises(SystemExit):
            self._wait(collect, lambda t: "missing" if t < 20 * 60 else "ready")

    def test_a_failed_question_is_asked_again(self, collect):
        runs, _ = self._wait(
            collect,
            lambda t: collect.ApiError("502") if t < 120 else "ready",
        )
        assert runs


@pytest.mark.parametrize(
    ("workflow", "job", "name"),
    [
        (
            "desktop-leg.yml",
            "desktop-packed-part",
            "Packed part ${{ matrix.part }}/${{ matrix.parts }} (${{ matrix.leg }})",
        ),
        ("scale.yml", "scale", "Scale ${{ matrix.leg }} (${{ matrix.half }})"),
    ],
)
def test_the_jobs_it_asks_for_are_named_so(workflow, job, name):
    text = (_ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    assert yaml.safe_load(text)["jobs"][job]["name"] == name
