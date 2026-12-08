"""Private workspace names select the existing boundary, never a new grant."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.workspace_profile import load


class CLIWorkspaceProfile(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.root / "queue.sqlite"
        self.a, self.b, self.config = [self.root / name for name in ("a", "b", "profiles")]
        for path in (self.a, self.b, self.config):
            path.mkdir(mode=0o700)
        (self.a / "input.txt").write_text("original workspace\n")
        (self.b / "input.txt").write_text("different workspace\n")
        self.alpha, self.beta = self.config / "alpha.json", self.config / "beta.json"

    def invoke(self, *args, status=0):
        command = [sys.executable, "-m", "xenteck.cli", *map(str, args)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        if status:
            self.assertEqual(result.stdout, "")
            return result.stderr
        return json.loads(result.stdout)

    def select(self, profile, *args, **options):
        return self.invoke("--db", self.db, "--workspace-profile", profile, *args, **options)

    def new(self, workspace, name):
        return self.invoke("workspace-profile", "create", "--file", name, "--workspace", workspace)

    def start(self, workspace):
        return self.invoke("--db", self.db, "--workspace", workspace, "start", "--allow-file-write",
                           "fixture needing review")

    def test_reopen_two_cli_profiles_crossed_review_refusal_and_exact_write(self):
        self.assertEqual(self.new(self.a, self.alpha), {"profile": "alpha"})
        self.new(self.b, self.beta)
        a, b = [self.start(r) for r in (self.a, self.b)]
        self.assertEqual(self.select(self.alpha, "status", a["id"]), a)
        self.assertEqual(self.select(self.beta, "status", b["id"]), b)
        self.assertEqual([x["id"] for x in self.select(self.alpha, "list")], [a["id"]])
        self.assertFalse((self.a / "result.txt").exists())
        operation = a["approval"]["operation"]
        for cmd in [("events", a["id"]), ("resume", a["id"]),
                    ("approve", a["id"], operation, "allow")]:
            self.assertIn("task is not available", self.select(self.beta, *cmd, status=2))
        self.select(self.alpha, "approve", a["id"], operation, "allow")
        self.assertEqual(self.select(self.alpha, "resume", a["id"])["state"], "COMPLETE")
        self.assertEqual((self.a / "result.txt").read_text(), "fixture complete\n")
        self.assertFalse((self.b / "result.txt").exists())
        self.assertEqual(self.select(self.beta, "status", b["id"]), b)
        print("Independent CLI launches reopened exact named workspaces without crossing reviews or writes")

    def test_replaced_root_refused_before_opening_uncreated_database(self):
        self.new(self.a, self.alpha)
        self.a.rename(self.root / "retired")
        self.a.mkdir()
        self.assertIn("original directory", self.select(self.alpha, "list", status=2))
        self.assertFalse(self.db.exists())

    def test_loaded_profile_never_reads_replacement_or_linked_ancestor(self):
        inner = self.a / "checkout"
        inner.mkdir()
        (inner / "file").write_text("original")
        self.new(inner, self.alpha)
        workspace = load(self.alpha)
        self.assertEqual(workspace.read_text("file"), "original")
        self.a.rename(self.root / "retired")
        (self.b / "checkout").mkdir()
        (self.b / "checkout" / "file").write_text("wrong")
        self.a.symlink_to(self.b, target_is_directory=True)
        with self.assertRaises(OSError):
            workspace.read_text("file")
        self.a.unlink()
        self.a.mkdir()
        (self.a / "checkout").mkdir()
        with self.assertRaisesRegex(ValueError, "original directory"):
            workspace.read_text("file")

    def test_no_overwrite_implicit_scope_security_fields_or_in_workspace_profiles(self):
        self.new(self.a, self.alpha)
        original = self.alpha.read_bytes()
        self.invoke("workspace-profile", "create", "--file", self.alpha, "--workspace", self.b, status=2)
        self.assertEqual(self.alpha.read_bytes(), original)
        self.assertEqual(self.alpha.stat().st_mode & 0o777, 0o600)
        self.select(self.alpha, "list", "--all-workspaces", status=2)
        self.select(self.alpha, "start", "no silent task creation", status=2)
        self.invoke("--db", self.db, "--workspace-profile", self.alpha,
                    "--workspace", self.a, "list", status=2)
        self.invoke("--db", self.db, "--workspace-profile", self.alpha, "--git-read", "list", status=2)
        self.invoke("workspace-profile", "create", "--file", self.a / "inside.json",
                    "--workspace", self.a, status=2)
        self.alpha.chmod(0o644)
        self.select(self.alpha, "list", status=2)
        self.alpha.chmod(0o600)
        self.beta.symlink_to(self.alpha)
        self.select(self.beta, "list", status=2)
        self.alpha.write_text(original.decode()[:-1] + ', "grant": "files:write"}')
        self.assertIn("invalid fields", self.select(self.alpha, "list", status=2))
        self.assertFalse(self.db.exists())
