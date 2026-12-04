"""Read-only operator inspection of two offline GitHub-style metadata fixtures."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat

_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,127}")
_SHA = re.compile(r"[0-9a-f]{40}")
_STATUS = {"queued", "in_progress", "completed", "requested", "waiting", "pending"}
_CONCLUSIONS = {"success", "failure", "cancelled", "timed_out", "action_required", "neutral",
                "skipped", "stale", "startup_failure"}
_FAILURES = {"failure", "cancelled", "timed_out", "action_required", "stale", "startup_failure"}
_MAX_BODY = 64 * 1024
_MAX_RUNS = 20


def _private_root(path):
    root = Path(path).absolute()
    meta = root.lstat()
    if (not stat.S_ISDIR(meta.st_mode) or root.resolve() != root or meta.st_uid != os.geteuid()
            or meta.st_mode & 0o077):
        raise ValueError("use a real, private operator-owned fixture directory")
    return os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)


def _unique_fields(pairs):
    output = {}
    for k, v in pairs:
        if k in output:
            raise ValueError("duplicate field in GitHub fixture")
        output[k] = v
    return output


def _read(parent, name):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=parent), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.geteuid()
                or meta.st_mode & 0o077):
            raise ValueError("fixture bodies must be private regular files")
        return stream.read(_MAX_BODY + 1)


def _decode(data):
    if len(data) > _MAX_BODY:
        raise ValueError("GitHub fixture exceeds its byte limit")
    try:
        decoded = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as exc:
        raise ValueError("fixture body is not a valid JSON object") from exc
    if not isinstance(decoded, dict):
        raise ValueError("fixture body is not a valid JSON object")
    return decoded, sha256(data).hexdigest()


def _repo(record):
    return record.get("full_name") if isinstance(record, dict) else None


def _positive(value):
    return type(value) is int and 0 < value < 2**63


def _validate_selection(repo, number, branch, commit):
    if (not _REPO.fullmatch(repo) or not _positive(number) or not _REF.fullmatch(branch)
            or any(p in {"", ".", ".."} or p.endswith(".lock") for p in branch.split("/"))
            or not _SHA.fullmatch(commit)):
        raise ValueError("provide an exact fixture repository, PR number, branch and lowercase full commit SHA")


def inspect_fixture(path, repo, number, branch, commit):
    _validate_selection(repo, number, branch, commit)
    fd = _private_root(path)
    try:
        pull = _read(fd, "pull.json")
        runs = _read(fd, "runs.json")
    finally:
        os.close(fd)
    return inspect_bodies(pull, runs, repo, number, branch, commit)


def inspect_bodies(pull, runs, repo, number, branch, commit):
    """Use the same exact-head and projection checks for synthetic transports."""
    _validate_selection(repo, number, branch, commit)
    pr, pr_digest = _decode(pull)
    body, ci_digest = _decode(runs)
    head, base = pr.get("head"), pr.get("base")
    if (type(pr.get("number")) is not int or pr["number"] != number
            or not isinstance(head, dict) or not isinstance(base, dict)
            or _repo(base.get("repo")) != repo or _repo(head.get("repo")) != repo
            or head.get("ref") != branch or head.get("sha") != commit):
        raise ValueError("pull fixture does not match the selected repository, PR and head")
    pr_state = pr.get("state")
    if pr_state not in ("open", "closed") or type(pr.get("draft")) is not bool:
        raise ValueError("invalid pull fixture state")

    rows, total = body.get("workflow_runs"), body.get("total_count")
    if (not isinstance(rows, list) or len(rows) > _MAX_RUNS
            or type(total) is not int or not len(rows) <= total < 2**63):
        raise ValueError("invalid or oversized workflow fixture page")
    observed, seen = [], set()
    for row in rows:
        if (not isinstance(row, dict) or _repo(row.get("repository")) != repo
                or _repo(row.get("head_repository")) != repo or row.get("head_sha") != commit
                or row.get("head_branch") != branch):
            raise ValueError("workflow fixture does not match the selected repository and head")
        run_id, workflow_id, attempt = (row.get(k) for k in ("id", "workflow_id", "run_attempt"))
        if not all(_positive(x) for x in (run_id, workflow_id, attempt)) or run_id in seen:
            raise ValueError("invalid or duplicate fixture workflow identity")
        seen.add(run_id)
        status, conclusion = row.get("status"), row.get("conclusion")
        if (not isinstance(status, str) or status not in _STATUS or "conclusion" not in row
                or (status == "completed" and (not isinstance(conclusion, str) or conclusion not in _CONCLUSIONS))
                or (status != "completed" and conclusion is not None)):
            raise ValueError("invalid fixture workflow state")
        observed.append({"id": run_id, "workflow_id": workflow_id, "run_attempt": attempt,
                         "status": status, "conclusion": conclusion})
    complete_page = len(rows) == total
    if any(row["conclusion"] in _FAILURES for row in observed):
        summary = "non_success_observed"
    elif not complete_page:
        summary = "incomplete_capture"
    elif not observed:
        summary = "no_runs_observed"
    elif any(row["status"] != "completed" for row in observed):
        summary = "pending_observed"
    elif all(row["conclusion"] == "success" for row in observed):
        summary = "observed_runs_succeeded"
    else:
        summary = "completed_without_all_success"
    return {"mode": "offline_github_fixture", "repository": repo, "branch": branch, "head_sha": commit,
            "pull": {"number": number, "state": pr_state, "draft": pr["draft"]},
            "workflow_runs": sorted(observed, key=lambda row: row["id"]),
            "recorded_total_count": total, "capture_complete": complete_page, "summary": summary,
            "fixture_sha256": {"pull": pr_digest, "runs": ci_digest}}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck github-fixture", description=__doc__)
    parser.add_argument("directory", help="Private local pull.json and runs.json fixture directory")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--pull", required=True, type=int)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(inspect_fixture(args.directory, args.repository, args.pull, args.branch, args.head),
                         sort_keys=True))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    return 0
