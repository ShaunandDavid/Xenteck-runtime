"""Search actual operator test receipts without requiring an execution backend."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck import execution_receipt
from xenteck.workspace import Workspace


class ReceiptSearch(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        world = self.base / "world"
        world.mkdir()
        self.workspace = Workspace(world)
        self.store = self.base / "private"
        self.store.mkdir(mode=0o700)
        self.snapshot = "a" * 64

    def make(self, name, *, state=None, day=1, snapshot=None):
        when = f"2026-12-{day:02}T02:00:00+00:00"
        with patch.object(execution_receipt, "_now", return_value=when):
            receipt = execution_receipt.ExecutionReceipt(self.store / name, self.workspace, snapshot or self.snapshot)
            receipt.bind("b" * 64, "c" * 64)
            receipt.observe("SENSITIVE-RAW-TEST-OUTPUT")
            if state:
                receipt.finish(state)
        return receipt

    def invoke(self, *options, store=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "project-tests",
                               "search-receipts", str(self.store if store is None else store), *options],
                              capture_output=True, text=True, timeout=8)

    def query(self, *options):
        result = self.invoke(*options)
        self.assertEqual(result.returncode, 0, result.stderr)
        for private in ("SENSITIVE", str(self.base), self.snapshot, "b" * 64, "c" * 64,
                        "run_id", "container_id", "observed_utf8"):
            self.assertNotIn(private, result.stdout)
        self.assertEqual(result.stderr, "")
        value = json.loads(result.stdout)
        self.assertEqual(value["source"], "local_receipts_only")
        return value

    def rejected(self, *options, store=None):
        result = self.invoke(*options, store=store)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(str(self.base), result.stderr)
        self.assertNotIn("SENSITIVE", result.stderr)
        return result.stderr

    def test_snapshot_outcome_pages_have_stable_ties_and_no_replay(self):
        self.make("old", state="failed")
        self.make("same-day-z", state="failed", day=2)
        self.make("same-day-a", state="failed", day=2)
        self.make("new", state="failed", day=3)
        self.make("passed", state="passed", day=3)
        self.make("other", state="failed", day=3, snapshot="d" * 64)
        self.make("unfinished", day=3)
        before = {entry: entry.read_bytes() for entry in self.store.glob("*/*.json")}
        options = ("--snapshot", self.snapshot, "--state", "failed", "--limit", "2")
        first = self.query(*options)
        self.assertEqual(first, self.query(*options))
        second = self.query(*options, "--cursor", first["next_cursor"])
        self.assertEqual(first["matching"], 4)
        self.assertEqual(second["matching"], 4)
        self.assertEqual(second["next_cursor"], None)
        self.assertEqual([r["receipt"] for r in first["receipts"] + second["receipts"]],
                         ["new", "same-day-a", "same-day-z", "old"])
        self.assertEqual(first["receipts"][0], {
            "receipt": "new", "state": "failed", "exit_code": 1,
            "started_at": "2026-12-03T02:00:00+00:00", "ended_at": "2026-12-03T02:00:00+00:00",
        })
        self.assertEqual(before, {entry: entry.read_bytes() for entry in self.store.glob("*/*.json")})
        print("Independent CLI pages found exact saved test outcomes without logs, Docker, or replay", flush=True)

    def test_unknown_not_incomplete_and_no_snapshot_attribution_without_valid_record(self):
        pending = self.make("pending")
        corrupt = self.make("corrupt", state="failed")
        (corrupt.directory / "result.json").write_text("SENSITIVE-BROKEN")
        linked = self.make("linked")
        (linked.directory / "result.json").symlink_to(pending.directory / "start.json")
        hard = self.make("hard", state="failed")
        (self.base / "hardlink").hardlink_to(hard.directory / "result.json")
        (self.store / "recipient").symlink_to(pending.directory, target_is_directory=True)
        (self.store / "not-a-directory").write_text("SENSITIVE-UNRELATED")
        (self.store / "unsafe name").mkdir(mode=0o700)
        all_rows = self.query()
        self.assertEqual(all_rows["unclassified"], 3)
        self.assertEqual([(r["receipt"], r["state"]) for r in all_rows["receipts"]],
                         [("pending", "incomplete"), ("corrupt", "unknown"),
                          ("hard", "unknown"), ("linked", "unknown")])
        self.assertEqual(self.query("--state", "unknown")["receipts"], all_rows["receipts"][1:])
        selected = self.query("--snapshot", self.snapshot)
        self.assertEqual(selected["unclassified"], 3)
        self.assertEqual(selected["receipts"], all_rows["receipts"][:1])
        self.assertEqual(self.query("--state", "incomplete")["receipts"], selected["receipts"])
        self.rejected("--snapshot", self.snapshot, "--state", "unknown")

    def test_cursor_refuses_changed_filter_outcome_or_copied_store(self):
        pending = self.make("pending", day=3)
        self.make("old", state="failed")
        options = ("--limit", "1")
        cursor = self.query(*options)["next_cursor"]
        self.assertIsNotNone(cursor)
        self.rejected(*options, "--state", "failed", "--cursor", cursor)
        self.rejected(*options, "--snapshot", self.snapshot, "--cursor", cursor)
        self.rejected("--limit", "2", "--cursor", cursor)
        copy = self.base / "copied"
        shutil.copytree(self.store, copy)
        self.rejected(*options, "--cursor", cursor, store=copy)
        pending.finish("passed")
        self.assertIn("restart", self.rejected(*options, "--cursor", cursor))
        cursor = self.query(*options)["next_cursor"]
        self.make("new", state="passed", day=4)
        self.assertIn("restart", self.rejected(*options, "--cursor", cursor))

    def test_search_reads_only_two_metadata_names_and_refuses_store_change(self):
        self.make("saved", state="passed")
        calls = []
        read = execution_receipt._read

        def observed(directory, name, **kwargs):
            calls.append(name)
            value = read(directory, name, **kwargs)
            if name == "result.json":
                (self.store / "late").mkdir(mode=0o700)
            return value

        with patch.object(execution_receipt, "_read", side_effect=observed):
            with self.assertRaisesRegex(ValueError, "store changed"):
                execution_receipt.search_receipts(self.store)
        self.assertEqual(calls, ["start.json", "result.json"])

    def test_bounds_and_scope_are_enforced_without_creating_any_store(self):
        missing = self.base / "absent"
        self.rejected(store=missing)
        self.assertFalse(missing.exists())
        alias = self.base / "alias"
        alias.symlink_to(self.store, target_is_directory=True)
        self.rejected(store=alias)
        self.rejected(store="relative")
        self.store.chmod(0o755)
        self.rejected()
        self.store.chmod(0o700)
        for options in (("--state", "running"), ("--snapshot", "a" * 63), ("--limit", "0"),
                        ("--limit", "25"), ("--cursor", "r1.129." + "a" * 64)):
            self.rejected(*options)
        for i in range(129):
            (self.store / f"nonreceipt-{i}").touch()
        self.assertIn("more than 128", self.rejected())
