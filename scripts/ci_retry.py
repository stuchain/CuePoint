#!/usr/bin/env python3
"""Re-run a run's failed jobs when the only thing wrong was GitHub's.

``ci-retry.yml`` calls this each time a run ends without success, for that one end of it::

    python scripts/ci_retry.py --repo owner/name --once <run id>

``nightly.yml`` calls it without ``--once`` for the runs it has started, and it stays with each
until that run is green or not to be re-run: GitHub tells no workflow about the end of a run that
a workflow's own token started. (Of a re-run of any other run it does tell.)

Failed jobs are re-run only if **every** failed or cancelled job of the attempt was GitHub's
fault, and the run has had fewer than three tries:

- no runner took the job (no step started, and GitHub's "not acquired" note);
- the runner was lost ("lost communication");
- the first step that failed is one that only downloads or installs.

A failed test is never re-run, even if the runner was lost afterwards, and nor is a person's
cancel, which carries neither note. Only the newest run of a workflow, branch and event is
re-run: an older one's re-run would cancel the newest through their concurrency group (a
``build: release`` commit has a group of its own). If the API does not answer, nothing is re-run.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from typing import Callable
from urllib.parse import urlencode

MAX_ATTEMPTS = 3
POLL_SECONDS = 60
_NOT_ACQUIRED = "was not acquired by Runner of type hosted"
_LOST = "lost communication with the server"
_FINE = ("success", "skipped", "neutral")

#: Steps that only fetch. A test or a build is never here.
DOWNLOAD_STEPS = {
    "Set up job",
    "Checkout code",
    "Run actions/checkout@v4",
    "Set up Node.js",
    "Set up Python",
    "Install dependencies",
    "Install Python dependencies",
    "Install desktop dependencies",
    "Install Playwright Chromium",
    "Install mpv and a null sound device (Linux)",
    "Give the Windows runner a sound device",
    "Fetch player sidecar (mpv)",
    "Download the packed app",
    "Download the release files",
    "Download the Mac release files",
    "Download the release notes",
    "Download every leg's JSON",
    "Download both halves' coverage data",
}

Api = Callable[[str], object]


def githubs_fault(job: dict, annotations: list[dict]) -> bool:
    """Whether this failed or cancelled job failed for something of GitHub's."""
    said = " ".join(str(a.get("message", "")) for a in annotations)
    steps = job.get("steps") or []
    failed = [s["name"] for s in steps if s.get("conclusion") == "failure"]
    # The first: what ran after a failed download ran without what it needed. A step that
    # failed on its own account stays failed, whatever happened to the runner afterwards.
    if failed and failed[0] not in DOWNLOAD_STEPS:
        return False
    if _LOST in said:
        return True
    if not steps:
        return _NOT_ACQUIRED in said
    return job.get("conclusion") == "failure" and bool(failed)


def should_retry(
    attempt: int, jobs: list[dict], annotations: Callable[[dict], list[dict]]
) -> bool:
    bad = [job for job in jobs if job.get("conclusion") not in _FINE]
    if attempt >= MAX_ATTEMPTS or not bad:
        return False
    return all(githubs_fault(job, annotations(job)) for job in bad)


def _jobs(api: Api, repo: str, run_id: str, attempt: int) -> list[dict]:
    jobs: list[dict] = []
    page = 1
    while True:
        query = f"per_page=100&page={page}"
        found = api(
            f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?{query}"
        )
        jobs += found["jobs"]  # type: ignore[index]
        if not found["jobs"] or len(jobs) >= found["total_count"]:  # type: ignore[index]
            return jobs
        page += 1


def is_newest(api: Api, repo: str, run_id: str) -> bool:
    """Whether re-running this run cancels no newer one."""
    this = api(f"repos/{repo}/actions/runs/{run_id}")
    message = (this.get("head_commit") or {}).get("message", "")  # type: ignore[attr-defined]
    if message.startswith("build: release"):
        return True
    query = urlencode(
        {"branch": this["head_branch"], "event": this["event"], "per_page": 100}  # type: ignore[index]
    )
    path = f"repos/{repo}/actions/workflows/{this['workflow_id']}/runs?{query}"  # type: ignore[index]
    runs = api(path)["workflow_runs"]  # type: ignore[index]
    return all(run["run_number"] <= this["run_number"] for run in runs)  # type: ignore[index]


def run(
    api: Api, post: Callable[[str], None], repo: str, run_id: str, attempt: int
) -> bool:
    """Decide, and re-run the failed jobs if so. Whether it did."""

    def annotations(job: dict) -> list[dict]:
        path = job["check_run_url"].split("/repos/", 1)[1]
        return api(f"repos/{path}/annotations?per_page=100")  # type: ignore[return-value]

    try:
        again = should_retry(
            attempt, _jobs(api, repo, run_id, attempt), annotations
        ) and is_newest(api, repo, run_id)
    except (subprocess.CalledProcessError, OSError, KeyError, ValueError) as exc:
        print(f"::warning::Not re-run, the API did not answer: {exc}", file=sys.stderr)
        return False
    if not again:
        return False
    try:
        post(f"repos/{repo}/actions/runs/{run_id}/rerun-failed-jobs")
    except subprocess.CalledProcessError as exc:
        # Somebody was quicker: GitHub refuses to re-run a run that is going again.
        print(f"::warning::{run_id} was not re-run: {exc}", file=sys.stderr)
        return False
    return True


def follow(
    api: Api,
    post: Callable[[str], None],
    repo: str,
    run_ids: list[str],
    wait: Callable[[], None],
    *,
    once: bool = False,
) -> None:
    """Stay with the runs, re-running what GitHub lost, until none has a try to come. ``once``:
    only judge how each ended this time."""
    # The attempt last re-run: for a moment after, GitHub still shows that one, ended.
    judged = dict.fromkeys(run_ids, 0)
    while judged:
        for run_id, last in list(judged.items()):
            try:
                this = api(f"repos/{repo}/actions/runs/{run_id}")
                status, attempt = this["status"], this["run_attempt"]  # type: ignore[index]
            except (subprocess.CalledProcessError, OSError, KeyError, ValueError):
                continue  # Asked again after the wait; the job's own time limit ends it.
            if status != "completed" or attempt <= last:
                continue
            if run(api, post, repo, run_id, attempt):
                print(f"{run_id}: re-running what failed in try {attempt}.", flush=True)
                judged[run_id] = attempt
                if once:
                    del judged[run_id]
            else:
                print(f"{run_id}: ended at try {attempt}, {this['conclusion']}.")  # type: ignore[index]
                del judged[run_id]
        if judged:
            wait()


def _gh(*args: str) -> str:
    return subprocess.run(
        ["gh", "api", *args], capture_output=True, text=True, check=True
    ).stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("runs", nargs="*", metavar="run", help="a run's id")
    parser.add_argument(
        "--once", action="store_true", help="do not wait for how a re-run ends"
    )
    args = parser.parse_args(argv)
    follow(
        lambda path: json.loads(_gh(path)),
        lambda path: print(_gh("--method", "POST", path)),
        args.repo,
        args.runs,
        lambda: time.sleep(POLL_SECONDS),
        once=args.once,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
