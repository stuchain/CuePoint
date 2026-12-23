#!/usr/bin/env python3
"""Decide what a desktop or scale run does, from facts the workflow gathers.

``desktop-leg.yml`` asks once per run and writes the lines this prints to ``GITHUB_OUTPUT``::

    python scripts/ci_mode.py desktop --leg linux-x64 --event push \\
        --ref refs/heads/feature --sha <sha> --full false --tags-file tags.txt

``tags.txt`` is what ``git ls-remote --tags`` printed.

- ``candidate``: a push to ``feature`` while the version in ``version.py`` has no ``v`` tag, or
  the tag is on this very commit (so a re-run after tagging stays one). The run builds what a
  release is made of.
- ``full``: dispatched with ``full: true`` (the nightly).
- ``push``: everything else. A Mac then runs its core specs only.

``scale`` answers ``scale.yml``'s ``plan`` job the same way: a candidate push measures Linux and
Windows at 50,000 tracks, any other push nothing, and every other run all four systems.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_PY = ROOT / "src" / "cuepoint" / "version.py"

#: The four builds (DIST-02, DEC-129). `builder_arch` is what electron-builder is told on a Mac so
#: a runner's default never decides the chip; `chip` and `mac_dir` feed the Mac bundle checks.
LEGS: dict[str, dict[str, str]] = {
    "windows-x64": {"runner": "windows-latest", "builder_arch": ""},
    "linux-x64": {"runner": "ubuntu-latest", "builder_arch": ""},
    "macos-arm64": {
        "runner": "macos-latest",
        "builder_arch": "--arm64",
        "chip": "arm64",
        "mac_dir": "mac-arm64",
    },
    "macos-x64": {
        "runner": "macos-15-intel",
        "builder_arch": "--x64",
        "chip": "x64",
        "mac_dir": "mac",
    },
}

#: Parts of about equal time the end-to-end suite runs in, side by side (``e2e_parts.py``).
PARTS = {"linux-x64": 3, "windows-x64": 3, "macos-arm64": 2, "macos-x64": 3}
#: A push runs only the core specs on a Mac, which need fewer runners.
PUSH_PARTS = {**PARTS, "macos-x64": 2}

_TAG_LINE = re.compile(r"^([0-9a-f]{40,64})\trefs/tags/(.+?)(\^\{\})?$")


def parse_tags(text: str) -> dict[str, str]:
    """Tag name to the commit it points at. A line that is not a tag line is an error."""
    plain: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        found = _TAG_LINE.match(line)
        if not found:
            raise ValueError(f"not a line of `git ls-remote --tags`: {line!r}")
        (peeled if found[3] else plain)[found[2]] = found[1]
    return {**plain, **peeled}


def mode(*, event: str, ref: str, sha: str, version: str, tags: str, full: bool) -> str:
    """``candidate``, ``full`` or ``push``."""
    tagged = parse_tags(tags).get(f"v{version}")
    if event == "push" and ref == "refs/heads/feature" and tagged in (None, sha):
        return "candidate"
    if event == "workflow_dispatch" and full:
        return "full"
    return "push"


def read_version(path: Path = VERSION_PY) -> str:
    found = re.search(
        r'^__version__ = "([^"]+)"', path.read_text(encoding="utf-8"), re.MULTILINE
    )
    if not found:
        raise ValueError(f"no __version__ in {path}")
    return found[1]


def desktop_outputs(leg: str, run_mode: str) -> dict[str, str]:
    """What the leg's jobs read: the leg's matrix row, and a row for each part another job
    runs. The leg runs part 1 of the development build's suite itself; a candidate's leg runs
    no part, so every one is in ``others``."""
    core = run_mode == "push" and leg.startswith("macos")
    parts = (PUSH_PARTS if run_mode == "push" else PARTS)[leg]
    row = {"leg": leg, **LEGS[leg], "parts": parts}
    first = 1 if run_mode == "candidate" else 2
    return {
        "mode": run_mode,
        "core": "true" if core else "false",
        "leg": json.dumps([row]),
        "others": json.dumps([{**row, "part": n} for n in range(first, parts + 1)]),
    }


#: A release candidate's speed checks (DEC-184); the Macs are measured nightly.
CANDIDATE_SCALE_LEGS = ("windows-x64", "linux-x64")
#: Each leg's scale work is in two jobs of about equal time (``scale.yml`` says which is which).
SCALE_HALVES = ("library", "rest")


def scale_outputs(
    *, event: str, ref: str, sha: str, version: str, tags: str, above: str
) -> dict[str, str]:
    """The legs and halves ``scale.yml`` runs, and whether 100,000 tracks follow."""
    legs: tuple[str, ...] = tuple(LEGS)
    big = above != "false"
    if event == "push":
        big = False
        facts = dict(event=event, ref=ref, sha=sha, version=version, tags=tags)
        candidate = mode(**facts, full=False) == "candidate"
        legs = CANDIDATE_SCALE_LEGS if candidate else ()
    rows = [
        {"leg": leg, **LEGS[leg], "half": half} for leg in legs for half in SCALE_HALVES
    ]
    return {"matrix": json.dumps(rows), "big": "true" if big else "false"}


def _facts(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--event", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument(
        "--tags-file", required=True, type=Path, help="`git ls-remote --tags` output"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    desktop = sub.add_parser("desktop", help="one leg of the desktop workflows")
    desktop.add_argument("--leg", required=True, choices=sorted(LEGS))
    desktop.add_argument("--full", default="false")
    _facts(desktop)
    scale = sub.add_parser("scale", help="the plan of scale.yml")
    scale.add_argument("--above", default="", help="the above_reference input")
    _facts(scale)
    args = parser.parse_args(argv)

    try:
        facts = dict(
            event=args.event,
            ref=args.ref,
            sha=args.sha,
            version=read_version(),
            tags=args.tags_file.read_text(encoding="utf-8"),
        )
        if args.command == "scale":
            outputs = scale_outputs(**facts, above=args.above)
        else:
            run_mode = mode(**facts, full=args.full == "true")
            outputs = desktop_outputs(args.leg, run_mode)
    except (OSError, ValueError) as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    for key, value in outputs.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
