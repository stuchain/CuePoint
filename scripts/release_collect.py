#!/usr/bin/env python3
"""Wait for the runs ``feature`` made of a commit, before ``release.yml`` publishes it.

A release never builds. ``feature``'s push of a release candidate built the files and checked
them; this waits for those runs and prints, for ``GITHUB_OUTPUT``, the run that holds each leg's
``release-<leg>`` files (``windows-x64=123``)::

    python scripts/release_collect.py --repo owner/name --sha <commit> [--scale]

The runs are this commit's newest push run on ``feature`` of the four desktop workflows and
Release Gates, and with ``--scale`` (a normal tag) of Scale. It stops at once, with the run's link,
when one is red, and after two hours whatever happens. A green run that built no release files
(not a candidate), or whose files are past their 14 days, does not count; nor does a Scale run
that measured nothing. Anything it cannot prove stops the release.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from typing import Callable

LEGS = {
    "windows-x64": "desktop-windows.yml",
    "linux-x64": "desktop-linux.yml",
    "macos-arm64": "desktop-macos-arm64.yml",
    "macos-x64": "desktop-macos-x64.yml",
}
GATES = "release-gates.yml"
SCALE = "scale.yml"
#: What a candidate's Scale run uploads (``scale.yml``: Linux and Windows, two halves each).
SCALE_ARTIFACTS = tuple(
    f"scale-json-{leg}-{half}"
    for leg in ("windows-x64", "linux-x64")
    for half in ("library", "rest")
)

TIMEOUT_S = 2 * 60 * 60
#: A run GitHub has not listed by now was never started (the commit was not pushed to feature).
MISSING_S = 15 * 60
POLL_S = 60

Api = Callable[[str], dict]


class ApiError(RuntimeError):
    """A question the API did not answer; asked again at the next look."""


def gh_api(path: str) -> dict:
    done = subprocess.run(
        ["gh", "api", path], capture_output=True, text=True, check=False
    )
    if done.returncode:
        raise ApiError(done.stderr.strip() or f"gh api {path} failed")
    return json.loads(done.stdout)


def newest_run(api: Api, repo: str, workflow: str, sha: str) -> dict | None:
    query = f"head_sha={sha}&branch=feature&event=push&per_page=100"
    runs = api(f"repos/{repo}/actions/workflows/{workflow}/runs?{query}")[
        "workflow_runs"
    ]
    return max(runs, key=lambda run: run["run_number"], default=None)


def artifacts(api: Api, repo: str, run: int) -> set[str]:
    found = api(f"repos/{repo}/actions/runs/{run}/artifacts?per_page=100")
    return {a["name"] for a in found["artifacts"] if not a["expired"]}


def look(api: Api, repo: str, sha: str, *, scale: bool) -> tuple[str, str, dict]:
    """``ready``, ``wait``, ``missing`` (no run yet) or ``red``; why; and each leg's run."""
    workflows = [*LEGS.values(), GATES] + ([SCALE] if scale else [])
    runs = {name: newest_run(api, repo, name, sha) for name in workflows}
    for name, run in runs.items():
        if run and run["status"] == "completed" and run["conclusion"] != "success":
            return "red", f"{name} is {run['conclusion']}: {run['html_url']}", {}
    missing = [name for name, run in runs.items() if not run]
    if missing:
        return "missing", f"no push run on feature yet: {', '.join(missing)}", {}
    going = [r["html_url"] for r in runs.values() if r["status"] != "completed"]
    if going:
        return "wait", f"still running: {' '.join(going)}", {}
    wanted = [(name, [f"release-{leg}"]) for leg, name in LEGS.items()]
    if scale:
        wanted.append((SCALE, list(SCALE_ARTIFACTS)))
    for name, needed in wanted:
        run = runs[name]
        gone = sorted(set(needed) - artifacts(api, repo, run["id"]))
        if gone:
            why = f"{name} has no {', '.join(gone)} (not a candidate, or expired)"
            return "red", f"{why}: {run['html_url']}", {}
    found = {leg: runs[name]["id"] for leg, name in LEGS.items()}
    return "ready", "every run is green", found


def wait(
    api: Api,
    repo: str,
    sha: str,
    *,
    scale: bool,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, int]:
    """Look until ready; exit with the reason otherwise."""
    start = clock()
    while True:
        try:
            state, why, runs = look(api, repo, sha, scale=scale)
        except (ApiError, KeyError, ValueError) as exc:
            state, why, runs = "wait", f"the API did not answer: {exc}", {}
        waited = clock() - start
        # Past the deadline nothing counts, so a release is never published on a late answer.
        if waited > TIMEOUT_S:
            sys.exit(f"::error::Gave up after 2 hours. {why}")
        if state == "ready":
            return runs
        if state == "red" or (state == "missing" and waited > MISSING_S):
            sys.exit(f"::error::{why}")
        print(why, file=sys.stderr, flush=True)
        sleep(POLL_S)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--scale", action="store_true", help="a normal tag")
    args = parser.parse_args(argv)
    found = wait(gh_api, args.repo, args.sha, scale=args.scale)
    for leg, run in found.items():
        print(f"{leg}={run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
