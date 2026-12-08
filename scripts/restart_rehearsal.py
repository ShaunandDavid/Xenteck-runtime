"""Restore a disposable SQLite review into fresh local operator service processes."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import stat
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic, sleep

from scripts.review_fixture import CASE, reopen_fixture, seed_fixture
from xenteck.ledger import Ledger
from xenteck.state import State

_PREFIX = "xenteck-restart-rehearsal-"
_DATABASES = ("original.sqlite", "restored.sqlite")
_MAX_SNAPSHOT = 2 * 1024 * 1024
_SNAPSHOT = "pending.sqlite"


class RehearsalError(RuntimeError):
    pass


def expect(condition, reason):
    if not condition:
        raise RehearsalError(reason)


def review_request(port, token, route, body=None, *, status=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET" if body is None else "POST", route,
                           body=None if body is None else json.dumps(body).encode(),
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read(32_769)
        expected = {200, 201} if status is None else {status}
        expect(response.status in expected and len(raw) <= 32_768, "local fixture request failed")
        return json.loads(raw)
    finally:
        connection.close()


def serve(root, database, descriptor):
    import uvicorn

    # This executable branch accepts only the disposable fixture and an already
    # bound loopback socket from its parent. Never use ordinary project data.
    info = root.lstat()
    if (not root.name.startswith(_PREFIX) or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077 or database not in _DATABASES):
        raise RehearsalError("not a private synthetic fixture")
    raw = sys.stdin.buffer.readline(100)
    if not re.fullmatch(rb"[A-Za-z0-9_-]{48}\n", raw):
        raise RehearsalError("missing fixture authentication")
    with socket.socket(fileno=descriptor) as listener:
        endpoint = listener.getsockname()
        if listener.family != socket.AF_INET or endpoint[0] != "127.0.0.1" or not endpoint[1]:
            raise RehearsalError("fixture listener must be literal loopback")
        os.umask(0o077)
        app = reopen_fixture(root / "pricing", root / database, raw.strip().decode())
        config = uvicorn.Config(app, access_log=False, proxy_headers=False,
                                log_level="error", timeout_graceful_shutdown=2)
        uvicorn.Server(config).run(sockets=[listener])


@contextmanager
def process(root, database, token):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        command = [sys.executable, "-m", "scripts.restart_rehearsal", "--child",
                   str(root), database, str(listener.fileno())]
        child = subprocess.Popen(command, pass_fds=(listener.fileno(),), stdin=subprocess.PIPE,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with child.stdin:
            child.stdin.write((token + "\n").encode())
        deadline = monotonic() + 8
        while True:
            if child.poll() is not None or monotonic() >= deadline:
                raise RehearsalError("local fixture process failed to start")
            try:
                healthy = review_request(port, token, "/health")
            except OSError:
                sleep(.03)
            else:
                expect(healthy == {"status": "ready"}, "unexpected fixture health status")
                break
        yield child.pid, lambda path, body=None, *, status=None: review_request(port, token, path, body, status=status)
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=6)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)
        child.wait()
    expect(child.returncode in {0, -signal.SIGTERM}, "fixture process did not stop cleanly")


def require_card(observed, position):
    filename = CASE.changed[position]
    old, new = CASE.base[position], CASE.fixed[position]
    expect(observed["state"] == "WAITING_APPROVAL", "task did not stop at the requested review")
    card = observed["approval"]
    expect(card["name"] == "file.patch"
           and card["arguments"] == {"path": filename, "old": old, "new": new,
                                    "expected_sha256": sha256(old.encode()).hexdigest()}
           and bool(re.fullmatch(r"[0-9a-f]{64}", card["operation"])), "review bytes were not exact")
    return card


@dataclass(frozen=True)
class SnapshotPin:
    """Source-side observation held separately from transferred bytes."""
    size: int
    digest: str


def snapshot_bytes(path):
    # The containing roots are generated by the fixture. Do not follow a
    # replacement final component or let a special file block the rehearsal.
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            info = os.fstat(source.fileno())
            expect(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
                   and stat.S_IMODE(info.st_mode) == 0o600 and 0 < info.st_size <= _MAX_SNAPSHOT,
                   "snapshot is not a bounded private file")
            data = source.read(_MAX_SNAPSHOT + 1)
            expect(len(data) == info.st_size, "snapshot size changed while reading")
    except OSError as exc:
        raise RehearsalError("cannot read private snapshot") from exc
    return data


def pin(data):
    return SnapshotPin(len(data), sha256(data).hexdigest())


def copy_snapshot(source, destination, expected):
    """Publish one exact synthetic SQLite snapshot; never extract an archive."""
    data = snapshot_bytes(source)
    expect(pin(data) == expected and data.startswith(b"SQLite format 3\x00"), "snapshot pin mismatch")
    try:
        with NamedTemporaryFile(dir=destination.parent, prefix=".snapshot-") as staged:
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
            os.link(staged.name, destination, follow_symlinks=False)
    except OSError as exc:
        raise RehearsalError("cannot publish to a new snapshot path") from exc


def private_bytes(path, content):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        out.write(content)


def require_hidden_review(root, token, task, task_route, exact_review, baseline):
    restored = _DATABASES[1]
    ledger = Ledger(root / restored)
    before = ledger.events(task)
    with process(root, restored, token) as (pid, api):
        expect(api("/tasks") == [], "another workspace listed the pending review")
        api(task_route, status=404)
        api(task_route + "/approval", {"operation": exact_review["operation"], "decision": "allow"}, status=404)
        api(task_route + "/resume", {}, status=404)
        witness = api("/_fixture/observations")
        expect(witness == {"task": task, "files": baseline, "other_files_unchanged": True,
                           "approved": [], "applied": [], "completions": 0},
               "workspace refusal changed fixture files or approvals")
    expect(ledger.events(task) == before, "workspace refusal changed the task audit")
    return pid


def run():
    token = secrets.token_urlsafe(36)
    with (TemporaryDirectory(prefix=_PREFIX) as folder,
          TemporaryDirectory(prefix=_PREFIX) as incoming,
          TemporaryDirectory(prefix=_PREFIX) as alternate):
        root, transfer, other = map(Path, (folder, incoming, alternate))
        workspace = seed_fixture(root)
        identity = workspace.stat().st_ino, workspace.stat().st_dev
        original, restored = _DATABASES
        baseline = {name: "baseline" for name in CASE.changed}
        first_only = baseline | {CASE.changed[0]: "expected"}
        complete = {name: "expected" for name in CASE.changed}

        with process(root, original, token) as (first_pid, api):
            task = api("/tasks", {"prompt": CASE.prompt, "allow_file_write": True})["id"]
            task_route = f"/tasks/{task}"
            State(Ledger(root / original)).backup(root / "stale.sqlite")
            review_one = require_card(api(task_route + "/resume", {}), 0)
            witness = api("/_fixture/observations")
            expect(witness == {"task": task, "files": baseline, "other_files_unchanged": True,
                               "approved": [], "applied": [], "completions": 0}, "changed before first approval")

        original_ledger = Ledger(root / original)
        original_audit = original_ledger.events(task)
        State(original_ledger).backup(root / _SNAPSHOT)
        exact = snapshot_bytes(root / _SNAPSHOT)
        anchor = pin(exact)
        copy_snapshot(root / _SNAPSHOT, transfer / _SNAPSHOT, anchor)
        (root / _SNAPSHOT).unlink()

        private_bytes(transfer / "damaged.sqlite", exact[:-1] + bytes([exact[-1] ^ 1]))
        old = snapshot_bytes(root / "stale.sqlite")
        private_bytes(transfer / "stale.sqlite", old)
        for name in ("damaged.sqlite", "stale.sqlite"):
            try:
                copy_snapshot(transfer / name, root / restored, anchor)
            except RehearsalError as exc:
                expect(str(exc) == "snapshot pin mismatch", "snapshot refusal had the wrong cause")
            else:
                raise RehearsalError("unreviewed bytes were accepted")
            expect(not (root / restored).exists() and not list(root.glob(".snapshot-*")),
                   "rejected input wrote recovery state")

        seed_fixture(other)
        copy_snapshot(transfer / _SNAPSHOT, other / restored, anchor)
        different_pid = require_hidden_review(other, token, task, task_route, review_one, baseline)
        (other / restored).unlink()

        # Replace the directory at the exact original path as well as testing
        # the separate path. Keep the original directory inode alive.
        held = root / "held-pricing"
        workspace.rename(held)
        try:
            replacement = seed_fixture(root)
            expect(replacement.stat().st_ino != identity[0], "replacement reused the original directory inode")
            copy_snapshot(transfer / _SNAPSHOT, root / restored, anchor)
            replacement_pid = require_hidden_review(root, token, task, task_route, review_one, baseline)
            (root / restored).unlink()
        finally:
            if workspace.exists():
                workspace.rename(root / "replaced-pricing")
            held.rename(workspace)

        copy_snapshot(transfer / _SNAPSHOT, root / restored, anchor)
        expect(snapshot_bytes(root / restored) == exact, "portable snapshot changed during publication")

        with process(root, restored, token) as (second_pid, api):
            expect(require_card(api(task_route), 0) == review_one, "first review changed after restore")
            expect(api("/_fixture/observations") == witness, "restored snapshot changed files or approvals")
            one = review_one["operation"]
            api(task_route + "/approval", {"operation": one, "decision": "allow"})
            expect(api("/_fixture/observations")["files"] == baseline, "approval alone wrote a file")
            review_two = require_card(api(task_route + "/resume", {}), 1)
            two = review_two["operation"]
            expect(one != two, "two different patches shared one approval")
            witness = api("/_fixture/observations")
            expect(witness == {"task": task, "files": first_only, "other_files_unchanged": True,
                               "approved": [one], "applied": [one], "completions": 0},
                   "second file changed before second approval")

        with process(root, restored, token) as (third_pid, api):
            expect(require_card(api(task_route), 1) == review_two, "second review changed after another restart")
            expect(api("/_fixture/observations") == witness, "restart replayed a completed operation")
            api(task_route + "/approval", {"operation": two, "decision": "allow"})
            expect(api("/_fixture/observations")["files"] == first_only, "second approval alone wrote a file")
            for _ in range(2):
                expect(api(task_route + "/resume", {})["state"] == "COMPLETE", "task failed to complete")
            final = api("/_fixture/observations")
            expect(final == {"task": task, "files": complete, "other_files_unchanged": True,
                             "approved": [one, two], "applied": [one, two], "completions": 1},
                   "final disk or audit outcome was incorrect")

        expect(len({first_pid, different_pid, replacement_pid, second_pid, third_pid}) == 5,
               "service process was not independently recreated")
        expect(original_ledger.events(task) == original_audit
               and original_ledger.get(task)["state"] == "WAITING_APPROVAL", "original ledger changed after restore")
        expect((workspace.stat().st_ino, workspace.stat().st_dev) == identity,
               "this drill must preserve the original workspace identity")
        return {"suite": "xenteck-local-sqlite-review-restore", "fixture_only": True,
                "api_processes": 3, "restored_sqlite_snapshot": True, "same_workspace_identity": True,
                "portable_snapshot_verified": True, "rejected_snapshots_before_publish": 2,
                "workspace_refusals": 2, "workspace_probe_processes": 2,
                "identical_reviews_recovered": 2, "reviewed_edits": len(final["applied"]),
                "final_files": final["files"], "other_files_unchanged": final["other_files_unchanged"],
                "completions": final["completions"], "original_ledger_unchanged": True}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--child", nargs=3, help=argparse.SUPPRESS)
    args = cli.parse_args(argv)
    try:
        if args.child:
            serve(Path(args.child[0]), args.child[1], int(args.child[2]))
        else:
            print(json.dumps(run(), indent=2, ensure_ascii=True))
    except RehearsalError as exc:
        cli.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
