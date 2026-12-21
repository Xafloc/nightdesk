"""Does a release qualify on the Mac? (owner, item 470)

Pull requests run Linux only; the macOS jobs run once a night on dev (.github/workflows/mac.yml), and by hand.
A release qualifies when the latest finished Mac run on the branch passed, on a commit no older than the
release's code changes. Changes after the tested commit that are docs only (`releases.is_docs`) never count;
anything else is listed, and whether it is trivial is the releaser's call, said in the PR.

    .venv/bin/python scripts/mac_gate.py [--branch dev]

Exit 0: qualifies. Exit 1: not, with the reason. Exit 2: GitHub could not be read (unknown, never a pass). Reads GitHub with `gh` and local git; changes nothing.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nightdesk.releases import is_docs  # noqa: E402


def verdict(run: dict | None, changed: list[str]) -> tuple[bool, str]:
    """`run`: the latest finished Mac run (conclusion, headSha, url); `changed`: paths changed since its commit."""
    if not run:
        return False, "no finished Mac run on this branch yet: start one with `gh workflow run mac.yml --ref BRANCH`"
    if run.get("conclusion") != "success":
        return False, f"the latest Mac run did not pass ({run.get('conclusion')}): {run.get('url')}"
    code = [p for p in changed if not is_docs(p)]
    if code:
        return False, ("code changed after the tested commit " + run["headSha"][:7] + ": " + ", ".join(code)
                       + ". Run the Mac jobs again, or say in the PR why the change is trivial.")
    note = " (docs changed since; they do not count)" if changed else ""
    return True, f"the Mac run on {run['headSha'][:7]} passed{note}: {run.get('url')}"


def latest_run(branch: str) -> dict | None:
    out = subprocess.run(["gh", "run", "list", "--workflow", "mac.yml", "--branch", branch, "--status", "completed",
                          "--limit", "20", "--json", "conclusion,headSha,url,event,createdAt"],
                         cwd=ROOT, capture_output=True, text=True, timeout=60, check=True).stdout
    runs = [r for r in json.loads(out or "[]") if r.get("event") == "workflow_dispatch"]
    return runs[0] if runs else None


def changed_since(sha: str, branch: str) -> list[str]:
    subprocess.run(["git", "fetch", "-q", "origin", branch], cwd=ROOT, check=True, timeout=60)
    out = subprocess.run(["git", "diff", "--name-only", sha, "origin/" + branch], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if p]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--branch", default="dev")
    a = ap.parse_args()
    try:
        run = latest_run(a.branch)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:   # unknown is never a pass
        err = (getattr(e, "stderr", "") or "").strip().splitlines()
        print("Mac: unknown, could not read the Mac runs" + (": " + err[-1] if err else "") + ".")
        return 2
    ok, why = verdict(run, changed_since(run["headSha"], a.branch) if run else [])
    print(("Mac: qualifies, " if ok else "Mac: does not qualify, ") + why)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
