"""`scripts/measure_again.py` runs a bench again only when all it did wrong was miss a budget."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_ROOT = Path(__file__).resolve().parents[4]
_SCRIPTS = _ROOT / "scripts"
_SCRIPT = _SCRIPTS / "measure_again.py"


@pytest.fixture(scope="module")
def measure():
    spec = importlib.util.spec_from_file_location("measure_again", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _budget(*problems: str) -> dict:
    return {"budget": {"problems": list(problems)}}


_OVER = "clean: x_ms 9 is over its budget of 5 on linux-x64"


def _rows(*rows: tuple[float | None, bool]) -> list[dict]:
    return [{"label": "r", "budget": b, "over_budget": o} for b, o in rows]


class TestWhatCountsAsABudgetMiss:
    @pytest.mark.parametrize(
        ("report", "again"),
        [
            (_budget(_OVER), True),
            (_budget(), False),
            (
                _budget("clean: y_ms has a budget and was not measured"),
                False,
            ),
            # The library bench adds the budget's problems to its own list.
            ({**_budget(_OVER), "problems": [_OVER]}, True),
            ({**_budget(_OVER), "problems": ["rows were lost", _OVER]}, False),
            ({**_budget(), "problems": ["rows were lost"]}, False),
        ],
    )
    def test_reports_with_a_budget_block(self, measure, report, again):
        assert measure.only_over_budget("clean", report) is again

    @pytest.mark.parametrize("bench", ["sets", "marks"])
    @pytest.mark.parametrize(
        ("rows", "again"),
        [
            (_rows((5, True), (5, False)), True),
            (_rows((5, False)), False),
            # A row with no budget that is "over" is a wrong answer, not a slow one.
            (_rows((5, True), (None, True)), False),
        ],
    )
    def test_reports_in_rows(self, measure, bench, rows, again):
        assert measure.only_over_budget(bench, {"rows": rows}) is again

    def test_waveforms_counts_a_row_only_when_every_run_missed_it(self, measure):
        def report(*runs):
            return {"runs": [{"run": i, "rows": r} for i, r in enumerate(runs)]}

        over, held = _rows((5, True)), _rows((5, False))
        assert measure.only_over_budget("waveforms", report(over, over))
        assert not measure.only_over_budget("waveforms", report(over, held))
        wrong = _rows((None, True))
        assert not measure.only_over_budget("waveforms", report(wrong, wrong))

    def test_the_waveform_store(self, measure):
        report = {
            "worst_case": False,
            "store_mb": 1,
            "states_200": {"p95_ms": 10**9},
            "pictures_200_at_120": {"p95_ms": 0},
            "one_at_1200": {"p95_ms": 0},
        }
        assert measure.only_over_budget("waveform_store", report)
        report["states_200"]["p95_ms"] = 0
        assert not measure.only_over_budget("waveform_store", report)

    def test_the_waveform_analysis_is_measured_again_for_speed_only(self, measure):
        six = {"state": "succeeded", "analysed": 1, "tracks": 1}
        report = {
            "fixture_copies": {"state": "succeeded", "analysed": 1, "tracks": 1},
            "six_minute": six,
            "responsiveness": {"ratio": 10**6},
            "playback": None,
        }
        assert measure.only_over_budget("waveform_analysis", report)
        report["six_minute"] = {**six, "analysed": 0}
        assert not measure.only_over_budget("waveform_analysis", report)

    @pytest.mark.parametrize("report", [{}, [], {"rows": 3}, {"budget": None}])
    def test_a_report_it_cannot_read_is_not_measured_again(self, measure, report):
        assert not measure.only_over_budget("sets", report)


#: A bench that does what its plan says, one entry per time it is run.
_FAKE = """
import json, pathlib, sys
here = pathlib.Path(__file__).parent
count = here / "count"
n = int(count.read_text()) if count.exists() else 0
count.write_text(str(n + 1))
step = json.loads((here / "plan.json").read_text())[n]
out = pathlib.Path(sys.argv[sys.argv.index("--json") + 1])
assert not out.exists(), "a report left from the reading before"
if step.get("report") is not None:
    out.write_text(json.dumps(step["report"]))
sys.exit(step["exit"])
"""

_MISS = {"exit": 1, "report": _budget(_OVER)}
_HELD = {"exit": 0, "report": _budget()}


class TestRunning:
    def _run(self, tmp_path: Path, *plan: dict) -> tuple[int, int, str]:
        bench = tmp_path / "bench_clean.py"
        bench.write_text(_FAKE)
        (tmp_path / "plan.json").write_text(json.dumps(plan))
        (tmp_path / "out.json").write_text("{}")  # from an earlier run
        done = subprocess.run(
            [
                sys.executable,
                str(_SCRIPT),
                "--",
                sys.executable,
                str(bench),
                "--json",
                str(tmp_path / "out.json"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        count = tmp_path / "count"
        return done.returncode, int(count.read_text()), done.stdout + done.stderr

    def test_a_bench_that_holds_runs_once(self, tmp_path):
        assert self._run(tmp_path, _HELD)[:2] == (0, 1)

    def test_one_miss_then_held_is_green(self, tmp_path):
        code, readings, out = self._run(tmp_path, _MISS, _HELD)
        assert (code, readings) == (0, 2)
        assert "reading 2 of 3" in out

    def test_red_only_when_all_three_are_over(self, tmp_path):
        assert self._run(tmp_path, _MISS, _MISS, _HELD)[:2] == (0, 3)
        (tmp_path / "count").unlink()
        assert self._run(tmp_path, _MISS, _MISS, _MISS)[:2] == (1, 3)

    @pytest.mark.parametrize(
        "step",
        [
            {"exit": 1, "report": None},  # a traceback before the report
            {"exit": 2, "report": _budget(_OVER)},  # bad arguments, no decoder
            {"exit": 139, "report": _budget(_OVER)},  # a crash
            {"exit": 1, "report": {"budget": {"problems": []}, "problems": ["x"]}},
        ],
    )
    def test_anything_else_fails_at_once(self, tmp_path, step):
        code, readings, _ = self._run(tmp_path, step, _HELD)
        assert (code, readings) == (step["exit"], 1)

    def test_the_report_can_be_named_for_a_command_that_does_not(self, tmp_path):
        out = tmp_path / "e2e.json"
        done = subprocess.run(
            [
                sys.executable,
                str(_SCRIPT),
                "--json",
                str(out),
                "--bench",
                "e2e",
                "--",
                sys.executable,
                "-c",
                "import sys; sys.exit(1)",
            ],
            capture_output=True,
            check=False,
        )
        assert done.returncode == 1

    def test_without_a_report_to_read_it_refuses(self):
        done = subprocess.run(
            [sys.executable, str(_SCRIPT), "--", sys.executable, "-c", "pass"],
            capture_output=True,
            check=False,
        )
        assert done.returncode == 2
