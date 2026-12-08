"""Read-only operator inspection of offline GitHub-style metadata fixtures."""
import argparse
from hashlib import sha256
from hmac import compare_digest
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
_MAX_STEPS = 32
_JOB_DIGEST = re.compile(r"[0-9a-f]{64}")
_FIXTURE_STAGES = {
    "fixture checkout": "checkout",
    "fixture setup": "setup",
    "fixture build": "build",
    "fixture test": "test",
    "fixture artifacts": "artifacts",
}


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


def inspect_failed_job_fixture(path, repo, number, branch, commit, run_id, attempt, job_id, expect):
    """Project one separately pinned synthetic job from one exact failed run."""
    _validate_selection(repo, number, branch, commit)
    if (not all(_positive(value) for value in (run_id, attempt, job_id))
            or type(expect) is not str or not _JOB_DIGEST.fullmatch(expect)):
        raise ValueError("select an exact run, attempt, job and job SHA-256")
    fd = _private_root(path)
    try:
        pr = inspect_bodies(_read(fd, "pull.json"), _read(fd, "runs.json"), repo, number, branch, commit)
        run = next((row for row in pr["workflow_runs"] if row["id"] == run_id), None)
        if (run is None or run["run_attempt"] != attempt or run["status"] != "completed"
                or run["conclusion"] not in _FAILURES):
            raise ValueError("no matching completed non-success run in the fixture")
        body, digest = _decode(_read(fd, "job.json"))
    finally:
        os.close(fd)
    if not compare_digest(digest, expect):
        raise ValueError("job fixture fingerprint changed")
    return _project_failed_job(body, digest, pr, run, job_id)


def _project_failed_job(body, digest, pr, run, job_id):
    if (body.get("fixture") != "xenteck-ci-job-v1"
            or body.get("repository") != pr["repository"] or body.get("head_sha") != pr["head_sha"]
            or body.get("head_branch") != pr["branch"]
            or any(not _positive(body.get(key)) or body[key] != value for key, value in (
                ("pull_number", pr["pull"]["number"]), ("run_id", run["id"]),
                ("run_attempt", run["run_attempt"]), ("id", job_id)))
            or body.get("status") != "completed"
            or type(body.get("conclusion")) is not str or body["conclusion"] not in _FAILURES):
        raise ValueError("job fixture does not match the selected non-success run and job")
    rows, total = body.get("steps"), body.get("total_steps")
    if (not isinstance(rows, list) or len(rows) > _MAX_STEPS
            or type(total) is not int or not len(rows) <= total < 2**63):
        raise ValueError("invalid or oversized fixture job step capture")

    failed, previous = [], 0
    for position, step in enumerate(rows, start=1):
        if not isinstance(step, dict):
            raise ValueError("invalid fixture job step")
        ordinal, name, status, conclusion = (step.get(k) for k in ("number", "name", "status", "conclusion"))
        if (type(ordinal) is not int or not previous < ordinal <= total
                or (len(rows) == total and ordinal != position)
                or type(name) is not str or not 0 < len(name) <= 256
                or status != "completed" or type(conclusion) is not str or conclusion not in _CONCLUSIONS):
            raise ValueError("invalid, repeated or unordered fixture job step")
        previous = ordinal
        if conclusion in _FAILURES:
            failed.append({"number": ordinal, "stage": _FIXTURE_STAGES.get(name, "unknown"),
                           "conclusion": conclusion})
    complete = len(rows) == total
    if not complete:
        summary = "incomplete_capture"
    elif any(item["stage"] == "unknown" for item in failed):
        summary = "unknown_stage_observed"
    elif failed:
        summary = "non_success_steps_observed"
    else:
        summary = "no_non_success_step_observed"
    return {
        "mode": "offline_github_job_fixture", "repository": pr["repository"], "branch": pr["branch"],
        "head_sha": pr["head_sha"], "pull_number": pr["pull"]["number"],
        "run_id": run["id"], "run_attempt": run["run_attempt"], "run_conclusion": run["conclusion"],
        "job_id": job_id, "job_conclusion": body["conclusion"],
        "observations": failed, "steps_observed": len(rows), "recorded_total_steps": total,
        "step_capture_complete": complete, "run_capture_complete": pr["capture_complete"],
        "summary": summary, "cause_established": False,
        "fixture_sha256": {**pr["fixture_sha256"], "job": digest},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(prog="xenteck github-fixture", description=__doc__)
    parser.add_argument("directory", help="Private local pull.json and runs.json fixture directory")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--pull", required=True, type=int)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--run", type=int, help="Exact non-success fixture run")
    parser.add_argument("--attempt", type=int, help="Exact recorded run attempt")
    parser.add_argument("--job", type=int, help="Exact synthetic job ID")
    parser.add_argument("--job-sha256", help="Expected SHA-256 of the private job.json")
    args = parser.parse_args(argv)
    selected = (args.run, args.attempt, args.job, args.job_sha256)
    job_mode = any(value is not None for value in selected)
    if job_mode and any(value is None for value in selected):
        parser.error("provide all of --run, --attempt, --job and --job-sha256")
    try:
        metadata = (args.directory, args.repository, args.pull, args.branch, args.head)
        result = (inspect_failed_job_fixture(*metadata, *selected) if job_mode else inspect_fixture(*metadata))
        print(json.dumps(result, sort_keys=True))
    except OSError as exc:
        parser.exit(2, "unavailable private CI job fixture files\n" if job_mode else f"{exc}\n")
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    return 0
