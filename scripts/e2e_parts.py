#!/usr/bin/env python3
"""Split the desktop end-to-end specs into parts that take about the same time.

``desktop-leg.yml`` runs the development-build suite in parts side by side, one runner
each. This prints the spec files of one part, one path per line, relative to
``apps/desktop-electron``, for ``npm run test:e2e -- <paths>``::

    python scripts/e2e_parts.py --leg windows-x64 --part 2/3 --without-dom-only

The seconds each spec file takes on each system are in ``e2e_timings.json``, read from real
run logs. Longest first, each spec goes to the part with the least so far, so the same files
and timings always give the same parts. A spec with no timing counts as that system's median:
a new spec is run, and runs somewhere sensible, before anybody has timed it.

``--core`` keeps only the specs listed under ``core`` in ``e2e_timings.json``: what a Mac runs
on an ordinary push. The others are named on stderr; the nightly and release candidates run them.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "apps" / "desktop-electron"
TIMINGS = ROOT / "scripts" / "e2e_timings.json"


def find_specs(desktop: Path = DESKTOP) -> list[str]:
    """The specs Playwright runs (``playwright.config.ts``: every ``e2e/**/*.spec.ts`` but
    ``capture/``)."""
    found = (path.relative_to(desktop) for path in (desktop / "e2e").rglob("*.spec.ts"))
    return sorted(path.as_posix() for path in found if "capture" not in path.parts)


def weights(
    leg: str, data: dict, specs: list[str], *, without_dom_only: bool = False
) -> dict[str, float]:
    """Seconds for each spec on ``leg``. ``without_dom_only``: the run passes
    ``--grep-invert @dom-only``, so the specs tagged so take next to nothing."""
    timed = data["legs"][leg]
    median = statistics.median(timed.values())
    left_out = set(data.get("dom_only", [])) if without_dom_only else set()
    result = {}
    for spec in specs:
        name = spec.removeprefix("e2e/")
        result[spec] = 0 if name in left_out else timed.get(name, median)
    return result


def split(
    seconds: dict[str, float], parts: int, *, part_1_extra: float = 0
) -> list[list[str]]:
    """``parts`` lists of specs, longest first into the lightest part. Part 1 starts with
    ``part_1_extra`` on it: its job packages the app too, so it gets fewer specs."""
    totals = [part_1_extra] + [0.0] * (parts - 1)
    result: list[list[str]] = [[] for _ in range(parts)]
    for spec in sorted(seconds, key=lambda s: (-seconds[s], s)):
        # Ties (specs that take no time) go to the part with fewer, so none is left empty.
        index = min(range(parts), key=lambda i: (totals[i], len(result[i]), i))
        totals[index] += seconds[spec]
        result[index].append(spec)
    # A heavy `part_1_extra` can leave part 1 with nothing, and Playwright given no file runs the
    # whole suite: the lightest spec of the fullest part goes there.
    for empty in result:
        fullest = max(result, key=len)
        if not empty and len(fullest) > 1:
            empty.append(min(fullest, key=lambda s: (seconds[s], s)))
            fullest.remove(empty[0])
    return [sorted(part) for part in result]


def core_specs(data: dict, specs: list[str]) -> list[str]:
    """``specs`` that are in the core list; a listed spec that is not there is an error."""
    listed = {f"e2e/{name}" for name in data["core"]}
    missing = sorted(listed - set(specs))
    if missing:
        raise ValueError(f"core specs that do not exist: {', '.join(missing)}")
    return [spec for spec in specs if spec in listed]


def part(
    leg: str,
    index: int,
    parts: int,
    *,
    without_dom_only: bool = False,
    core: bool = False,
    packed: bool = False,
) -> list[str]:
    """The specs of part ``index`` (from 1) of ``parts`` on ``leg``. ``packed``: a candidate's
    parts of the packed app, none of which also builds it, so part 1 gets no less."""
    data = json.loads(TIMINGS.read_text(encoding="utf-8"))
    specs = find_specs()
    if core:
        specs = core_specs(data, specs)
    seconds = weights(leg, data, specs, without_dom_only=without_dom_only)
    extra = 0 if packed else data["part_1_extra"][leg]
    return split(seconds, parts, part_1_extra=extra)[index - 1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    legs = sorted(json.loads(TIMINGS.read_text(encoding="utf-8"))["legs"])
    parser.add_argument("--leg", required=True, choices=legs)
    parser.add_argument("--part", required=True, help="which part of how many, as 2/3")
    parser.add_argument(
        "--without-dom-only",
        action="store_true",
        help="the run leaves out @dom-only tests, so weigh their specs as nothing",
    )
    parser.add_argument(
        "--core", action="store_true", help="the core specs only (a Mac on a push)"
    )
    parser.add_argument(
        "--packed",
        action="store_true",
        help="a candidate's packed app: no part 1 also builds, so the parts are equal",
    )
    args = parser.parse_args(argv)
    try:
        index, parts = (int(piece) for piece in args.part.split("/"))
    except ValueError:
        parser.error(f"--part must be i/n, not {args.part!r}")
    if not 1 <= index <= parts:
        parser.error(f"--part {args.part}: i must be from 1 to n")
    try:
        chosen = part(
            args.leg,
            index,
            parts,
            without_dom_only=args.without_dom_only,
            core=args.core,
            packed=args.packed,
        )
    except ValueError as exc:
        parser.error(str(exc))
    if args.core:
        core = json.loads(TIMINGS.read_text(encoding="utf-8"))["core"]
        kept = {f"e2e/{name}" for name in core}
        for spec in (s for s in find_specs() if s not in kept):
            print(f"not in the core run: {spec}", file=sys.stderr)
    if not chosen:
        # Given no file, Playwright would run the whole suite.
        parser.error(f"part {args.part} holds no spec")
    # Windows runs the workflow step in bash, where a carriage return would stay on each path.
    sys.stdout.reconfigure(newline="\n")
    print("\n".join(chosen))
    return 0


if __name__ == "__main__":
    sys.exit(main())
