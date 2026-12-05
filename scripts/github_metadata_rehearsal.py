"""Rehearse reviewing synthetic GitHub pull request and workflow metadata offline."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

REPOSITORY = "fixture-lab/billing-demo"
BRANCH = "review/billing"
COMMIT = "a" * 40


def seed(root, convention=(("completed", "success"), ("queued", None)), total=None, *, commit=COMMIT, branch=BRANCH):
    """Generate minimal synthetic bodies using GitHub REST field names."""
    repo = {"full_name": REPOSITORY}
    bodies = {
        "pull": {"number": 1, "draft": True, "state": "open", "head": {"ref": branch, "sha": commit, "repo": repo},
                 "base": {"repo": repo, "ref": "main"}, "body": "ignored narrative text"},
        "runs": {"total_count": len(convention) if total is None else total,
                 "workflow_runs": [
                     {"id": 100 + i, "workflow_id": 80 + i, "run_attempt": 1,
                      "head_branch": branch, "head_sha": commit, "repository": repo, "head_repository": repo,
                      "name": "ignored workflow title", "status": status, "conclusion": conclusion}
                     for i, (status, conclusion) in enumerate(convention)
                 ]},
    }
    for name, args in bodies.items():
        path = root / f"{name}.json"
        path.write_text(json.dumps(args), encoding="utf-8")
        path.chmod(0o600)
    return bodies


def rehearsed():
    with tempfile.TemporaryDirectory(prefix="xenteck-github-fixture-") as name:
        root = Path(name)
        command = [sys.executable, "-m", "xenteck.cli", "github-fixture", str(root), "--repository", REPOSITORY,
                   "--pull", "1", "--branch", BRANCH, "--head"]
        statuses = {}
        for outcome, rows, total in (
            ("pending_observed", (("completed", "success"), ("in_progress", None)), 2),
            ("observed_runs_succeeded", (("completed", "success"),), 1),
            ("non_success_observed", (("completed", "failure"),), 1),
            ("incomplete_capture", (("completed", "success"),), 2),
        ):
            seed(root, rows, total=total)
            result = json.loads(subprocess.check_output([*command, COMMIT], timeout=10))
            assert result["summary"] == outcome and result["mode"] == "offline_github_fixture", result
            assert result["head_sha"] == COMMIT and result["repository"] == REPOSITORY
            statuses[outcome] = True
        stale = subprocess.run([*command, "b" * 40], capture_output=True, text=True, timeout=10)
        assert stale.returncode == 2 and not stale.stdout and "selected repository" in stale.stderr
        return {"mode": "synthetic_github_metadata_rehearsal", "recorded_cases": statuses, "wrong_head_denied": True}


if __name__ == "__main__":
    print(json.dumps(rehearsed(), sort_keys=True))
