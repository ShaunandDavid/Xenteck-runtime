"""Two real disposable CLI workspaces using the same private SQLite database."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.ledger import Ledger


class CLIWorkspaceRouting(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root / "queue.sqlite"
        self.left, self.right = self.root / "left", self.root / "right"
        for workspace in (self.left, self.right):
            workspace.mkdir()
            (workspace / "input.txt").write_text(f"local text for {workspace.name}\n")

    def call(self, workspace, *argv, raw=False):
        command = [sys.executable, "-m", "xenteck.cli", "--db", str(self.db)]
        if workspace is not None:
            command += ["--workspace", str(workspace)]
        result = subprocess.run(command + list(argv), capture_output=True, text=True, timeout=15)
        if raw:
            return result
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def queue(self, workspace):
        task = self.call(workspace, "start", "--queue-only", "--allow-file-write", "fixed queue fixture")["id"]
        job = self.call(workspace, "schedule", task, "0")["job"]
        return task, job

    def test_independently_reopened_workers_keep_reviews_sources_and_writes_separate(self):
        ta, ja = self.queue(self.left)
        tb, jb = self.queue(self.right)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.call, self.left, "worker-once")
            second = pool.submit(self.call, self.right, "worker-once")
            self.assertEqual(first.result(), {"job": ja, "outcome": "WAITING_OPERATOR"})
            self.assertEqual(second.result(), {"job": jb, "outcome": "WAITING_OPERATOR"})
        self.assertFalse((self.left / "result.txt").exists())
        self.assertFalse((self.right / "result.txt").exists())
        a_review = self.call(self.left, "status", ta)["approval"]
        b_review = self.call(self.right, "status", tb)["approval"]
        a_op, b_op = a_review["operation"], b_review["operation"]
        self.assertEqual(a_review["arguments"], b_review["arguments"])
        self.assertNotEqual(a_op, b_op)
        for target, digest in ((tb, b_op), (ta, b_op)):
            blocked = self.call(self.left, "approve", target, digest, "allow", raw=True)
            self.assertEqual(blocked.returncode, 2)
            self.assertEqual(blocked.stdout, "")
        self.call(self.left, "approve", ta, a_op, "allow")
        self.assertEqual(self.call(self.right, "worker-once"), {"job": None})
        self.assertFalse((self.right / "result.txt").exists())
        self.assertEqual(self.call(self.left, "worker-once"), {"job": ja, "outcome": "DONE"})
        self.assertEqual((self.left / "result.txt").read_text(), "fixture complete\n")
        self.assertFalse((self.right / "result.txt").exists())
        self.call(self.right, "approve", tb, b_op, "allow")
        self.assertEqual(self.call(self.right, "worker-once"), {"job": jb, "outcome": "DONE"})
        self.assertEqual((self.right / "result.txt").read_text(), "fixture complete\n")
        for workspace, task in ((self.left, ta), (self.right, tb)):
            data = [e["payload"] for e in self.call(workspace, "events", task) if e["kind"] == "tool_result"]
            self.assertEqual(json.loads(data[0]["content"]), f"local text for {workspace.name}\n")
            self.assertEqual(self.call(workspace, "worker-once"), {"job": None})
        print("Independent CLI workers kept source reads reviews and writes bound to two disposable workspaces")

    def test_foreign_missing_and_unbound_commands_do_not_disclose_or_mutate(self):
        task, job = self.queue(self.left)
        self.assertEqual(self.call(self.left, "worker-once"), {"job": job, "outcome": "WAITING_OPERATOR"})
        original = self.call(self.left, "events", task)
        operation = self.call(self.left, "status", task)["approval"]["operation"]
        error = self.call(self.left, "status", "0" * 32, raw=True).stderr
        self.assertIn("task is not available in the selected workspace", error)
        for view in (self.right, None):
            for args in (("status", task), ("events", task), ("resume", task), ("cancel", task),
                         ("approve", task, operation, "deny")):
                response = self.call(view, *args, raw=True)
                self.assertEqual((response.returncode, response.stdout), (2, ""))
                self.assertEqual(response.stderr, error)
        self.assertEqual(self.call(self.left, "events", task), original)
        self.assertFalse((self.left / "result.txt").exists())
        self.assertFalse((self.right / "result.txt").exists())

    def test_inventory_defaults_to_exact_workspace_and_replacement_cannot_rebind_task(self):
        ta, _ = self.queue(self.left)
        tb, _ = self.queue(self.right)
        unbound = Ledger(self.db).create("unbound inventory fixture")
        for workspace, task in ((self.left, ta), (self.right, tb), (None, unbound)):
            self.assertEqual([row["id"] for row in self.call(workspace, "list")], [task])
        rows = self.call(None, "list", "--all-workspaces")
        self.assertEqual({row["id"] for row in rows}, {ta, tb, unbound})
        self.assertTrue(all(set(row) == {"id", "state", "turns", "created"} for row in rows))
        self.assertEqual(self.call(self.left, "list", "--all-workspaces", raw=True).returncode, 2)
        self.left.rename(self.root / "retired")
        self.left.mkdir()
        self.assertEqual(self.call(self.left, "list"), [])
        self.assertEqual(self.call(self.left, "cancel", ta, raw=True).returncode, 2)
        self.assertEqual(Ledger(self.db).get(ta)["state"], "NEW")
