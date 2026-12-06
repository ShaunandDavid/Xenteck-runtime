"""Inspect and stage one trusted offline XenTeck SQLite backup."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import hmac
from itertools import zip_longest
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from .local_paths import _file_stamp, _path, _root, _stamp

_MAX_BYTES = 16 * 1024 * 1024
_TASK = re.compile(r"[a-f0-9]{32}")
_HEX = re.compile(r"[a-f0-9]{64}")
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,110}")
_SIDECARS = ("-wal", "-shm", "-journal")
_TABLES = {"task", "event", "approval", "job", "memory"}
_SCRATCH = Path("/tmp")


def _private_parent(fd):
    status = os.fstat(fd)
    if status.st_uid != os.geteuid() or status.st_mode & 0o7777 != 0o700:
        raise ValueError("checkpoint parent must be private (0700)")
    return _stamp(status)


def _private_regular(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
            and info.st_nlink == 1 and info.st_mode & 0o7777 == 0o600)


def _selected(value, workspace):
    path = _path(value)
    if not _NAME.fullmatch(path.name) or path.is_relative_to(workspace):
        raise ValueError("checkpoint must be named and outside the workspace")
    return path


def _workspace_identity(root):
    # Match plain Workspace.identity(), but bind the path walk to an open
    # directory and reject symlinks in every component.
    with _root(root) as fd:
        device, inode = _stamp(os.fstat(fd))
    return f"{root}:{device}:{inode}"


def _absent(parent, name):
    try:
        os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    raise ValueError("checkpoint or its SQLite sidecar already exists")


def _no_sidecars(parent, name):
    for suffix in _SIDECARS:
        _absent(parent, name + suffix)


def _observed(parent, name):
    return _file_stamp(os.stat(name, dir_fd=parent, follow_symlinks=False))


def _capture(path):
    with _root(path.parent) as parent:
        directory = _private_parent(parent)
        _no_sidecars(parent, path.name)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path.name, flags, dir_fd=parent), "rb") as file:
            info = os.fstat(file.fileno())
            if not _private_regular(info) or not 512 <= info.st_size <= _MAX_BYTES:
                raise ValueError("checkpoint must be one private bounded database")
            data = file.read(_MAX_BYTES + 1)
            marker = _file_stamp(info)
            if (len(data) != info.st_size or _file_stamp(os.fstat(file.fileno())) != marker
                    or _observed(parent, path.name) != marker):
                raise ValueError("checkpoint changed during capture")
        _no_sidecars(parent, path.name)
    if not data.startswith(b"SQLite format 3\0"):
        raise ValueError("checkpoint is not a SQLite database")
    return data, (directory, marker)


def _unchanged(path, captured):
    with _root(path.parent) as parent:
        if (_private_parent(parent), _observed(parent, path.name)) != captured:
            raise ValueError("checkpoint changed during verification")
        _no_sidecars(parent, path.name)


@contextmanager
def _reviewed_db(data):
    # Immutable applies only to our secret temporary copy, not a live database.
    # The SQLite parser sees only the bytes already captured and fingerprinted.
    with TemporaryDirectory(dir=_SCRATCH, prefix="xenteck-checkpoint-") as sandbox:
        path = Path(sandbox) / "captured.sqlite"
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(data)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            _limit(db)
            tables = db.execute("PRAGMA main.table_list").fetchmany(129)
            if (len(tables) > 128 or any(row[2] != "table" for row in tables)
                    or not _TABLES <= {row[1] for row in tables}):
                raise ValueError("checkpoint does not have the expected runtime tables")
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type IN ('trigger','view') LIMIT 1").fetchone():
                raise ValueError("checkpoint has unsupported SQL definitions")
            if (db.execute("PRAGMA main.integrity_check(1)").fetchone() != ("ok",)
                    or db.execute("PRAGMA main.foreign_key_check").fetchone() is not None):
                raise ValueError("checkpoint failed SQLite integrity verification")
            yield db


def _limit(db):
    deadline = monotonic() + 3
    db.set_progress_handler(lambda: int(monotonic() >= deadline), 2000)


def _audit(data, identity):
    with _reviewed_db(data) as db:
        tasks, pending, running, queued = db.execute("""
            SELECT (SELECT COUNT(*) FROM task WHERE workspace=?),
                   (SELECT COUNT(*) FROM task WHERE workspace=? AND state='WAITING_APPROVAL'),
                   (SELECT COUNT(*) FROM job JOIN task ON task.id=job.task_id
                      WHERE task.workspace=? AND job.state='RUNNING'),
                   (SELECT COUNT(*) FROM job JOIN task ON task.id=job.task_id
                      WHERE task.workspace=? AND job.state='PENDING')
        """, (identity,) * 4).fetchone()
    return {"task_rows": tasks, "waiting_approval_task_rows": pending,
            "running_job_rows": running, "pending_job_rows": queued}


def _stage(target, source, captured, root, identity, data):
    with _root(target.parent) as parent:
        anchor = _private_parent(parent)
        if anchor == captured[0]:
            raise ValueError("stage in a different private directory from the backup")
        _absent(parent, target.name)
        _no_sidecars(parent, target.name)
        temporary = ".xenteck-checkpoint-" + uuid4().hex
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                              0o600, dir_fd=parent), "wb") as stream:
            try:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                _unchanged(source, captured)
                if _workspace_identity(root) != identity:
                    raise ValueError("workspace changed during staging")
                with _root(target.parent) as current:
                    if _private_parent(current) != anchor:
                        raise ValueError("staging directory changed")
                _no_sidecars(parent, target.name)
                os.link(temporary, target.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                staged = _stamp(os.fstat(stream.fileno()))
            finally:
                os.unlink(temporary, dir_fd=parent)
        os.fsync(parent)
        with _root(target.parent) as current:
            info = os.stat(target.name, dir_fd=current, follow_symlinks=False)
            if _private_parent(current) != anchor or not _private_regular(info) or _stamp(info) != staged:
                raise ValueError("could not verify staged checkpoint")
            _no_sidecars(current, target.name)


def inspect(source, workspace_path, *, expect=None, destination=None):
    """Return bounded historical counts for one original workspace, never run or resume."""
    root = _path(workspace_path)
    if _SCRATCH.is_relative_to(root) or _SCRATCH.resolve(strict=True).is_relative_to(root):
        raise ValueError("checkpoint review needs scratch outside the workspace")
    identity = _workspace_identity(root)
    source = _selected(source, root)
    target = None if destination is None else _selected(destination, root)
    if target is not None and (not isinstance(expect, str) or not _HEX.fullmatch(expect)):
        raise ValueError("staging requires an exact checkpoint SHA-256")
    data, captured = _capture(source)
    fingerprint = sha256(data).hexdigest()
    if target is not None and not hmac.compare_digest(fingerprint, expect):
        raise ValueError("checkpoint fingerprint changed")
    history = _audit(data, identity)
    _unchanged(source, captured)
    if _workspace_identity(root) != identity:
        raise ValueError("workspace changed during verification")
    if target is not None:
        if not history["task_rows"]:
            raise ValueError("checkpoint has no tasks bound to the current workspace")
        _stage(target, source, captured, root, identity, data)
    return {"mode": "staged" if target is not None else "inspected", "sha256": fingerprint,
            "sqlite_integrity": "passed", "workspace_saved_counts": history,
            "workspace_rebound": False, "worker_started": False, "authorizes_resume": False}


_TASK_ROW = """SELECT state, profile, max_turns, turns, revision, prompt, scopes, created
               FROM task WHERE id=? AND workspace=?"""
_EVENTS = """SELECT seq, kind, payload, created FROM event WHERE task_id=? ORDER BY seq"""
_APPROVALS = """SELECT operation, expires, actor, decision, consumed FROM approval
                WHERE task_id=? ORDER BY operation COLLATE BINARY"""
_JOBS = """SELECT id, due, lease, lease_until, attempts, max_attempts, state
           FROM job WHERE task_id=? ORDER BY id COLLATE BINARY"""


def _event_prefix(left, right, task_id):
    prefix = 0
    last_left = last_right = 0
    for seq, (a, b) in enumerate(zip_longest(left.execute(_EVENTS, (task_id,)),
                                            right.execute(_EVENTS, (task_id,))), 1):
        if (a is not None and a[0] != seq) or (b is not None and b[0] != seq):
            raise ValueError("checkpoint event history has a sequence gap")
        last_left += a is not None
        last_right += b is not None
        if a is not None and b is not None and a == b and prefix == seq - 1:
            prefix += 1
    if not last_left or not last_right:
        raise ValueError("checkpoint task has no event history")
    if prefix == last_left == last_right:
        return "identical"
    if prefix == last_left:
        return "candidate_extends_reference"
    if prefix == last_right:
        return "reference_extends_candidate"
    return "diverged"


def _same_rows(left, right, query, task_id):
    return all(a == b for a, b in zip_longest(left.execute(query, (task_id,)),
                                              right.execute(query, (task_id,))))


def compare_task(reference, candidate, workspace_path, *, task_id, reference_sha256, candidate_sha256):
    """Compare one exact saved task without disclosing its prompt, actions or approvals."""
    if not _TASK.fullmatch(task_id) or not all(_HEX.fullmatch(pin) for pin in (reference_sha256, candidate_sha256)):
        raise ValueError("comparison requires exact task and checkpoint fingerprints")
    root = _path(workspace_path)
    if _SCRATCH.is_relative_to(root) or _SCRATCH.resolve(strict=True).is_relative_to(root):
        raise ValueError("checkpoint review needs scratch outside the workspace")
    identity = _workspace_identity(root)
    ref_path, candidate_path = _selected(reference, root), _selected(candidate, root)
    ref_bytes, ref_stamp = _capture(ref_path)
    candidate_bytes, candidate_stamp = _capture(candidate_path)
    if (not hmac.compare_digest(sha256(ref_bytes).hexdigest(), reference_sha256)
            or not hmac.compare_digest(sha256(candidate_bytes).hexdigest(), candidate_sha256)):
        raise ValueError("checkpoint fingerprint changed")
    with _reviewed_db(ref_bytes) as left, _reviewed_db(candidate_bytes) as right:
        _limit(left)
        _limit(right)
        ref_task = left.execute(_TASK_ROW, (task_id, identity)).fetchone()
        test_task = right.execute(_TASK_ROW, (task_id, identity)).fetchone()
        presence = ("both" if ref_task is not None and test_task is not None else
                    "reference_only" if ref_task is not None else
                    "candidate_only" if test_task is not None else "neither")
        comparison = {"presence": presence, "event_history": None, "same_task_record": None,
                      "same_approval_records": None, "same_job_records": None}
        if presence == "both":
            comparison.update(event_history=_event_prefix(left, right, task_id),
                              same_task_record=ref_task == test_task,
                              same_approval_records=_same_rows(left, right, _APPROVALS, task_id),
                              same_job_records=_same_rows(left, right, _JOBS, task_id))
    _unchanged(ref_path, ref_stamp)
    _unchanged(candidate_path, candidate_stamp)
    if _workspace_identity(root) != identity:
        raise ValueError("workspace changed during comparison")
    return {"mode": "compared", "reference_sha256": reference_sha256, "candidate_sha256": candidate_sha256,
            "sqlite_integrity": "passed", "comparison": comparison, "worker_started": False,
            "authorizes_resume": False}



def main(argv=None):
    cli = argparse.ArgumentParser(prog="xenteck sqlite-checkpoint", description=__doc__)
    commands = cli.add_subparsers(dest="mode", required=True)
    for name in ("inspect", "stage"):
        cmd = commands.add_parser(name)
        cmd.add_argument("source", help="Existing trusted private SQLite backup")
        cmd.add_argument("--workspace", required=True, help="Original workspace directory")
        if name == "stage":
            cmd.add_argument("--expect", required=True, help="Exact SHA-256 from inspection")
            cmd.add_argument("--destination", required=True, help="New file in a distinct private directory")
    compare = commands.add_parser("compare-task", help="Compare one task in two exact offline checkpoints")
    compare.add_argument("source", help="Trusted private reference checkpoint")
    compare.add_argument("candidate", help="Trusted private candidate checkpoint")
    compare.add_argument("--workspace", required=True, help="Original workspace directory")
    compare.add_argument("--task", required=True, help="Exact task ID")
    compare.add_argument("--reference-sha256", required=True, help="Exact reference checkpoint digest")
    compare.add_argument("--candidate-sha256", required=True, help="Exact candidate checkpoint digest")
    args = cli.parse_args(argv)
    try:
        if args.mode == "compare-task":
            result = compare_task(args.source, args.candidate, args.workspace, task_id=args.task,
                                  reference_sha256=args.reference_sha256, candidate_sha256=args.candidate_sha256)
        else:
            result = inspect(args.source, args.workspace, expect=getattr(args, "expect", None),
                             destination=getattr(args, "destination", None))
    except (OSError, ValueError, sqlite3.Error, RecursionError):
        cli.exit(2, "Checkpoint refused or could not be verified. Check private paths and fingerprint; inspect any staging destination before retrying. No worker was started.\n")
    print(json.dumps(result, sort_keys=True))
    return 0
