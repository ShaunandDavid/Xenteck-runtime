"""Exercise the operator Node snapshot CLI on generated, never-executed files."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class NodeTestSnapshot(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.area = Path(tmp.name).resolve()
        self.root = self.area / "workspace"
        self.root.mkdir()
        (self.root / "test").mkdir()
        self.entry = self.root / "test/order.test.cjs"
        self.entry.write_bytes(b"throw new Error('preview-only');\r\n")
        self.source = self.root / "totals.mjs"
        self.source.write_text("export const source = 'private source payload';\n", encoding="utf-8")

    def cli(self, command, *args, root=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "node-tests", "--workspace",
                               str(root or self.root), command, *args],
                              capture_output=True, text=True, timeout=10)

    def selection(self):
        return ["--test", "test/order.test.cjs", "--source", "totals.mjs"]

    def preview(self, *selection):
        done = self.cli("preview", *(selection or self.selection()))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_cli_captures_exact_bytes_and_never_executes_modules(self):
        before = [p.read_bytes() for p in (self.entry, self.source)]
        report = self.preview()
        self.assertEqual(report["status"], "preview")
        self.assertIs(report["execution_enabled"], False)
        manifest = report["manifest"]
        self.assertEqual(manifest["purpose"], "node_test_selection_preview")
        self.assertEqual(manifest["total_bytes"], sum(map(len, before)))
        self.assertEqual(manifest["files"], [
            {"path": path, "role": role, "bytes": len(data), "sha256": sha256(data).hexdigest()}
            for path, role, data in zip(("test/order.test.cjs", "totals.mjs"), ("test", "source"), before)
        ])
        self.assertNotIn(str(self.root), json.dumps(report))
        self.assertNotIn("private source payload", json.dumps(report))
        verified = self.cli("verify", "--expect", report["snapshot_sha256"], *self.selection())
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertEqual(json.loads(verified.stdout), report | {"status": "matches_preview"})
        self.assertEqual(before, [p.read_bytes() for p in (self.entry, self.source)])
        self.assertEqual(set(p.name for p in self.root.iterdir()), {"test", "totals.mjs"})

    def test_cli_rejects_changed_selection_bytes_and_workspace(self):
        digest = self.preview()["snapshot_sha256"]
        other = self.area / "other"
        other.mkdir()
        (other / "test").mkdir()
        (other / self.entry.relative_to(self.root)).write_bytes(self.entry.read_bytes())
        (other / self.source.name).write_bytes(self.source.read_bytes())
        same = self.cli("verify", "--expect", digest, *self.selection(), root=other)
        fewer = self.cli("verify", "--expect", digest, "--test", "test/order.test.cjs")
        self.source.write_bytes(b"export const source = 2;\n")
        changed = self.cli("verify", "--expect", digest, *self.selection())
        for denial in (same, fewer, changed):
            self.assertEqual(denial.returncode, 3)
            self.assertEqual(denial.stdout, "")
            self.assertIn("preview again", denial.stderr)

    def test_preview_is_order_independent_but_only_reads_selected_files(self):
        other = self.root / "other.mjs"
        other.write_bytes(b"export const other = 5;\n")
        left = self.preview(*self.selection(), "--source", "other.mjs")
        right = self.preview("--source", "other.mjs", *self.selection())
        self.assertEqual(left, right)
        (self.root / "package.json").write_text("{not valid JSON", encoding="utf-8")
        (self.root / "ignored.cjs").write_text("throw Error('not included')", encoding="utf-8")
        self.assertEqual(self.preview(*self.selection(), "--source", "other.mjs"), left)

    def test_rejects_outside_paths_links_and_non_modules(self):
        outside = self.area / "elsewhere.mjs"
        outside.write_bytes(b"export const x = 1;\n")
        (self.root / "linked.mjs").symlink_to(outside)
        (self.root / "hard.mjs").hardlink_to(outside)
        (self.root / "linkeddir").symlink_to(self.area, target_is_directory=True)
        alias = self.area / "alias"
        alias.symlink_to(self.area, target_is_directory=True)
        for name in ("../elsewhere.mjs", str(outside), ".env.mjs", "package.json",
                     "linked.mjs", "hard.mjs", "linkeddir/elsewhere.mjs", "totals.js"):
            with self.subTest(name=name):
                denied = self.cli("preview", "--test", "test/order.test.cjs", "--source", name)
                self.assertEqual(denied.returncode, 2)
                self.assertEqual(denied.stdout, "")
        via_alias = self.cli("preview", *self.selection(), root=alias / "workspace")
        self.assertEqual(via_alias.returncode, 2)

    def test_denies_aliases_wrong_roles_invalid_data_and_limits(self):
        for args in (
            self.selection() + ["--source", "TOTALS.mjs"],
            ["--test", "totals.mjs"],
            self.selection() + ["--source", "test/order.test.cjs"],
            self.selection() + [argument for i in range(23) for argument in ("--source", f"f{i}.mjs")],
        ):
            with self.subTest(args=args):
                self.assertEqual(self.cli("preview", *args).returncode, 2)
        for content in (b"\xff", b"\0", b"x" * 65_537):
            self.source.write_bytes(content)
            self.assertEqual(self.cli("preview", *self.selection()).returncode, 2)
        args = ["--test", "test/order.test.cjs"]
        for i in range(4):
            p = self.root / f"large{i}.mjs"
            p.write_bytes(b"x" * 65_536)
            args += ["--source", p.name]
        self.assertEqual(self.cli("preview", *args).returncode, 2)
        self.assertEqual(self.cli("verify", "--expect", "bad", *self.selection()).returncode, 2)

    def test_no_execution_command_exists(self):
        result = self.cli("run", *self.selection())
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
