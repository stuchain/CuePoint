#!/usr/bin/env python3
"""Run a bench, and measure again on the spot when all it did wrong was miss a budget.

::

    python scripts/measure_again.py -- python scripts/bench_clean.py --json out.json

A shared runner can be slow for a minute. A bench that exits 1 with a budget miss in the report it
has just written is run again, up to three readings, and is red only when all three are over.
Anything else fails at once: another exit code, no report (a crash), or a report that also says
something was wrong (rows lost, a budgeted number not measured).

The report is the command's ``--json`` file; ``--json`` and ``--bench`` name it for a command that
does not (the packaged app's journey).
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
#: What the waveform analysis bench can say that is about speed.
_SPEED = re.compile(r"^search p95.* idle while analysing$|playback underruns$")


def _bench_module(name: str):
    sys.path.insert(0, str(SCRIPTS))
    return importlib.import_module(f"bench_{name}")


def _rows_over(rows: list[dict]) -> bool:
    """Some row is over, and every such row has a budget (one without is a wrong answer)."""
    over = [row for row in rows if row["over_budget"]]
    return bool(over) and all(row["budget"] is not None for row in over)


def _over(bench: str, report: dict) -> bool:
    if "budget" in report:
        budget = report["budget"]["problems"]
        if not budget or any(p.endswith("was not measured") for p in budget):
            return False
        return all(p in budget for p in report.get("problems", []))
    if bench in ("sets", "marks"):
        return _rows_over(report["rows"])
    if bench == "waveforms":
        # Missed only when every run in the report missed it, as the bench judges it.
        runs = [run["rows"] for run in report["runs"]]
        rows = [
            {**row, "over_budget": all(run[i]["over_budget"] for run in runs)}
            for i, row in enumerate(runs[0])
        ]
        return _rows_over(rows)
    if bench == "waveform_store":
        return bool(_bench_module(bench).over_budget(report))
    if bench == "waveform_analysis":
        problems = _bench_module(bench).over_budget(report)
        return bool(problems) and all(_SPEED.search(p) for p in problems)
    return False


def only_over_budget(bench: str, report: object) -> bool:
    """Whether ``report`` says a budget was missed and nothing else. Unreadable: no."""
    try:
        return _over(bench, report)  # type: ignore[arg-type]
    except (KeyError, TypeError, IndexError, AttributeError):
        return False


def _read(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _named(command: list[str], option: str) -> str | None:
    for index, word in enumerate(command):
        if word == option and index + 1 < len(command):
            return command[index + 1]
        if word.startswith(option + "="):
            return word.split("=", 1)[1]
    return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--tries", type=int, default=3)
    parser.add_argument(
        "--json", type=Path, help="the report, if the command names none"
    )
    parser.add_argument("--bench", help="the bench, if the command names none")
    if "--" not in argv:
        parser.error("give the command after --")
    split = argv.index("--")
    args, command = parser.parse_args(argv[:split]), argv[split + 1 :]

    found = args.json or _named(command, "--json")
    if not command or not found:
        parser.error("no report: the command has no --json and none was given")
    report = Path(found)
    scripts = (re.search(r"bench_(\w+)\.py$", word) for word in command)
    bench = args.bench or next((m[1] for m in scripts if m), "")
    # The full path: on Windows a bare `bash` would find the one in System32 first.
    program = shutil.which(command[0]) or command[0]

    for reading in range(1, args.tries + 1):
        # So that what is read below was written by this reading.
        report.unlink(missing_ok=True)
        code = subprocess.run([program, *command[1:]], check=False).returncode
        if code != 1 or not only_over_budget(bench, _read(report)):
            return code if code >= 0 else 1
        if reading < args.tries:
            print(
                f"::warning::over budget; measuring again, reading {reading + 1} of "
                f"{args.tries}",
                flush=True,
            )
    print(f"::error::over budget in all {args.tries} readings")
    return 1


if __name__ == "__main__":
    sys.exit(main())
