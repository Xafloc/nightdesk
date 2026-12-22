"""Wait for a Mac run and retry the jobs GitHub never gave a Mac (chief, 2026-12-22).

GitHub's macOS runners are often short: a job waits in the queue, is cancelled after about 15 minutes without
running a single step ("not acquired by Runner ... even after multiple attempts"), and the run reads as failed.
Only such jobs (cancelled, no step run) are re-run, at most RETRIES times. A real failure is never retried.

    python3 scripts/mac_retry.py RUN_ID [--repo OWNER/REPO]

The nightly job in .github/workflows/mac.yml runs this on the run it starts. Stdlib only, plus `gh`.
Exit 0: the run passed. Exit 1: it failed, or still had no Mac after the retries.
"""
import argparse
import json
import subprocess
import sys
import time

RETRIES = 3
POLL = 60


def unacquired(job: dict) -> bool:
    """A job GitHub cancelled before it ran a step: it never got a runner."""
    return job.get("conclusion") == "cancelled" and not job.get("steps")


def decide(conclusion: str, jobs: list[dict], retries_done: int) -> tuple[str, str]:
    """('pass' | 'retry' | 'fail', why) for a finished run."""
    if conclusion == "success":
        return "pass", "every job passed"
    bad = [j for j in jobs if j.get("conclusion") not in ("success", "skipped")]
    real = [j["name"] for j in bad if not unacquired(j)]
    if real:
        return "fail", "failed: " + ", ".join(real)
    names = ", ".join(j["name"] for j in bad)
    if not bad:
        return "fail", f"the run reads {conclusion} with no failed job"
    if retries_done >= RETRIES:
        return "fail", f"still no Mac after {RETRIES} retries: {names}"
    return "retry", f"no Mac was found for: {names}"


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True, timeout=120).stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--repo", default=None)
    a = ap.parse_args()
    repo = ["-R", a.repo] if a.repo else []
    retries = 0
    while True:
        while True:
            try:
                run = json.loads(gh("run", "view", a.run, *repo, "--json", "status,conclusion,jobs"))
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                run = {}   # GitHub did not answer: ask again
            if run.get("status") == "completed":
                break
            time.sleep(POLL)
        verdict, why = decide(run.get("conclusion") or "", run.get("jobs") or [], retries)
        print(f"run {a.run}: {verdict}, {why}", flush=True)
        if verdict != "retry":
            return 0 if verdict == "pass" else 1
        retries += 1
        gh("run", "rerun", a.run, *repo, "--failed")
        time.sleep(POLL)


if __name__ == "__main__":
    sys.exit(main())
