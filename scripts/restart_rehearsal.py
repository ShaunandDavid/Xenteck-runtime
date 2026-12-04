"""Restore a disposable SQLite review into fresh local operator service processes."""
import argparse
from contextlib import contextmanager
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
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from scripts.review_fixture import CASE, reopen_fixture, seed_fixture
from xenteck.ledger import Ledger
from xenteck.state import State

_PREFIX = "xenteck-restart-rehearsal-"
_DATABASES = ("original.sqlite", "restored.sqlite")


class RehearsalError(RuntimeError):
    pass


def expect(condition, reason):
    if not condition:
        raise RehearsalError(reason)


def review_request(port, token, route, body=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET" if body is None else "POST", route,
                           body=None if body is None else json.dumps(body).encode(),
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        response = connection.getresponse()
        raw = response.read(32_769)
        expect(response.status in {200, 201} and len(raw) <= 32_768, "local fixture request failed")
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
        yield child.pid, lambda path, body=None: review_request(port, token, path, body)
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


def run():
    token = secrets.token_urlsafe(36)
    with TemporaryDirectory(prefix=_PREFIX) as folder:
        root = Path(folder)
        workspace = seed_fixture(root)
        identity = workspace.stat().st_ino, workspace.stat().st_dev
        original, restored = _DATABASES
        baseline = {name: "baseline" for name in CASE.changed}
        first_only = baseline | {CASE.changed[0]: "expected"}
        complete = {name: "expected" for name in CASE.changed}

        with process(root, original, token) as (first_pid, api):
            task = api("/tasks", {"prompt": CASE.prompt, "allow_file_write": True})["id"]
            task_route = f"/tasks/{task}"
            review_one = require_card(api(task_route + "/resume", {}), 0)
            witness = api("/_fixture/observations")
            expect(witness == {"task": task, "files": baseline, "other_files_unchanged": True,
                               "approved": [], "applied": [], "completions": 0}, "changed before first approval")

        original_ledger = Ledger(root / original)
        original_audit = original_ledger.events(task)
        State(original_ledger).backup(root / restored)
        expect(stat.S_IMODE((root / restored).stat().st_mode) == 0o600, "backup must remain private")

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

        expect(len({first_pid, second_pid, third_pid}) == 3, "service process was not independently recreated")
        expect(original_ledger.events(task) == original_audit
               and original_ledger.get(task)["state"] == "WAITING_APPROVAL", "original ledger changed after restore")
        expect((workspace.stat().st_ino, workspace.stat().st_dev) == identity,
               "this drill must preserve the original workspace identity")
        return {"suite": "xenteck-local-sqlite-review-restore", "fixture_only": True,
                "api_processes": 3, "restored_sqlite_snapshot": True, "same_workspace_identity": True,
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
