#!/usr/bin/env python3
"""Wait for the runs ``feature`` made of a commit, before ``release.yml`` publishes it.

A release never builds. ``feature``'s push of a release candidate built the files and checked
them; this waits for those runs and prints, for ``GITHUB_OUTPUT``, the run that holds each leg's
``release-<leg>`` files (``windows-x64=123``)::

    python scripts/release_collect.py --repo owner/name --sha <commit> [--scale]

The runs are this commit's newest push run on ``feature`` of the four desktop workflows and
Release Gates, and with ``--scale`` (a normal tag) of Scale. A green run whose latest attempt was
no candidate (the packed-part jobs of a desktop run, or Scale's measuring jobs, are not all there
and green) or has no release files (or they are past their 14 days) stops it at once. A red run is
linked right away and given 15 minutes, so an automatic retry (``ci_retry.py``) can turn it green;
it stops after two hours whatever happens. Anything it cannot prove stops the release.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ci_mode import CANDIDATE_SCALE_LEGS, PARTS, SCALE_HALVES  # noqa: E402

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
    f"scale-json-{leg}-{half}" for leg in CANDIDATE_SCALE_LEGS for half in SCALE_HALVES
)
SCALE_JOBS = tuple(
    f"Scale {leg} ({half})" for leg in CANDIDATE_SCALE_LEGS for half in SCALE_HALVES
)

TIMEOUT_S = 2 * 60 * 60
#: A run GitHub has not listed by now was never started (the commit was not pushed to feature).
MISSING_S = 15 * 60
#: A red run has this long to be re-run (``ci-retry.yml``) before it stops the release.
RED_S = 15 * 60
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


def passed_jobs(api: Api, repo: str, run: dict) -> set[str]:
    """The names of the jobs that succeeded in the run's latest attempt."""
    path = f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs"
    jobs: list[dict] = []
    page = 1
    while True:
        found = api(f"{path}?per_page=100&page={page}")
        jobs += found["jobs"]
        if not found["jobs"] or len(jobs) >= found["total_count"]:
            break
        page += 1
    # A called workflow's job is listed as `leg / <name>`.
    return {
        job["name"].split(" / ")[-1] for job in jobs if job["conclusion"] == "success"
    }


def unfit(api: Api, repo: str, name: str, run: dict) -> str:
    """Why a green run of ``name`` is no candidate's, or nothing if it is one."""
    legs = [leg for leg, workflow in LEGS.items() if workflow == name]
    if legs:
        (leg,) = legs
        n = PARTS[leg]
        jobs = [f"Packed part {i}/{n} ({leg})" for i in range(1, n + 1)]
        files = [f"release-{leg}"]
    elif name == SCALE:
        jobs, files = list(SCALE_JOBS), list(SCALE_ARTIFACTS)
    else:
        return ""
    gone = sorted(set(jobs) - passed_jobs(api, repo, run))
    gone += sorted(set(files) - artifacts(api, repo, run["id"]))
    if not gone:
        return ""
    why = f"{name} has no {', '.join(gone)} (not a candidate, or expired)"
    return f"{why}: {run['html_url']}"


def look(api: Api, repo: str, sha: str, *, scale: bool) -> tuple[str, str, dict]:
    """``ready``, ``wait``, ``missing`` (no run yet), ``red`` or ``unfit`` (green, but no
    candidate); why; and each leg's run."""
    workflows = [*LEGS.values(), GATES] + ([SCALE] if scale else [])
    runs = {name: newest_run(api, repo, name, sha) for name in workflows}
    done = {n: r for n, r in runs.items() if r and r["status"] == "completed"}
    for name, run in done.items():
        if run["conclusion"] == "success" and (why := unfit(api, repo, name, run)):
            return "unfit", why, {}
    for name, run in done.items():
        if run["conclusion"] != "success":
            attempt = f"attempt {run['run_attempt']}"
            why = f"{name} is {run['conclusion']} ({attempt}): {run['html_url']}"
            return "red", why, {}
    missing = [name for name, run in runs.items() if not run]
    if missing:
        return "missing", f"no push run on feature yet: {', '.join(missing)}", {}
    going = [r["html_url"] for r in runs.values() if r["status"] != "completed"]
    if going:
        return "wait", f"still running: {' '.join(going)}", {}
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
    red_since: dict[str, float] = {}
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
        if state == "unfit" or (state == "missing" and waited > MISSING_S):
            sys.exit(f"::error::{why}")
        if state != "red":
            print(why, file=sys.stderr, flush=True)
        elif why not in red_since:
            # Keyed by run and attempt: a re-run that fails again gets its own 15 minutes.
            red_since[why] = waited
            print(f"::warning::{why}", file=sys.stderr, flush=True)
        elif waited - red_since[why] >= RED_S:
            sys.exit(f"::error::{why}")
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
