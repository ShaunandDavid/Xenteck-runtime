"""Correlate a disposable reviewed Git head with synthetic workflow records."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from scripts.github_metadata_rehearsal import REPOSITORY, seed


def _call(*args):
    return subprocess.run([sys.executable, "-m", "xenteck.cli", *map(str, args)], capture_output=True,
                          text=True, timeout=30)


def _checked(response):
    if response.returncode != 0:
        raise ValueError("Generated review workflow did not complete")
    return json.loads(response.stdout)


def _denied(response, label):
    if not (response.returncode == 2 and response.stdout == "" and label in response.stderr):
        raise ValueError("Expected exact-head refusal did not occur")


def rehearse():
    git = _checked(_call("git-rehearsal", "--json"))
    if (git["transport"] != "local-file" or not git["checks"]["approved_bytes_only"]
            or not git["checks"]["independent_clone_and_fetch"] or not git["checks"]["divergent_push_rejected"]):
        raise ValueError("Missing independent local review evidence")
    reviewed, current, rejected = (git[field] for field in ("review_commit", "remote_tip", "rejected_peer_tip"))
    if len({reviewed, current, rejected}) != 3:
        raise ValueError("Expected distinct Git review, follow-up, and unshared heads")
    with tempfile.TemporaryDirectory(prefix="xenteck-git-metadata-") as directory:
        root = Path(directory)
        # Correlate the exact real local review branch name, not just a similar synthetic name.
        review_branch = "review/pricing"

        def generate(commit, status, conclusion):
            return seed(root, ((status, conclusion),), commit=commit, branch=review_branch)

        def observation(expected):
            return _call("github-fixture", root, "--repository", REPOSITORY, "--pull", 1,
                         "--branch", review_branch, "--head", expected)

        original = generate(reviewed, "completed", "success")
        reviewed_check = _checked(observation(reviewed))
        if reviewed_check["summary"] != "observed_runs_succeeded" or reviewed_check["head_sha"] != reviewed:
            raise ValueError("Synthetic result did not identify the reviewed commit")
        _denied(observation(current), "pull fixture does not match")
        _denied(observation(rejected), "pull fixture does not match")

        generate(current, "queued", None)
        current_check = _checked(observation(current))
        if current_check["summary"] != "pending_observed" or current_check["head_sha"] != current:
            raise ValueError("New local head did not preserve its independent pending state")
        (root / "runs.json").write_text(json.dumps(original["runs"]))
        _denied(observation(current), "workflow fixture does not match")

        generate(current, "completed", "success")
        newer_check = _checked(observation(current))
        if newer_check["summary"] != "observed_runs_succeeded":
            raise ValueError("New local head's synthetic output did not match")
        _denied(observation(reviewed), "pull fixture does not match")
        return {
            "mode": "disposable_local_git_and_synthetic_github",
            "live_github": False,
            "local_review": {"branch": review_branch, "reviewed_commit": reviewed, "newer_commit": current,
                             "review_sha256": git["review_sha256"]},
            "simulated_observations": {"reviewed": reviewed_check["summary"], "newer_before": current_check["summary"],
                                       "newer_after": newer_check["summary"]},
            "controls": {"older_success_rejected_for_newer": True,
                         "newer_success_rejected_for_older": True,
                         "mixed_pr_and_workflow_heads_rejected": True,
                         "divergent_unpublished_head_rejected": True},
        }


if __name__ == "__main__":
    print(json.dumps(rehearse(), sort_keys=True))
