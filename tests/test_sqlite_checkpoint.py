"""Use a real SQLite backup across independent CLI processes."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from xenteck.ledger import Ledger
from xenteck.sqlite_checkpoint import inspect
from xenteck.state import State
from xenteck.workspace import Workspace


class SQLiteCheckpoint(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "workspace"
        self.other = self.root / "other-workspace"
        self.backups = self.root / "backups"
        self.stage = self.root / "staging"
        for path in (self.work, self.other, self.backups, self.stage):
            path.mkdir(mode=0o700)
        self.source = self.backups / "saved.db"
        self.target = self.stage / "restoration-candidate.db"
        self.live = self.root / "live.db"
        self.ledger = Ledger(self.live)
        state = State(self.ledger)
        self.identity = Workspace(self.work).identity()
        self.task = self.ledger.create("private prompt [fixture]", workspace=self.identity)
        other = self.ledger.create("foreign private prompt", workspace=Workspace(self.other).identity())
        state.schedule(self.task, 100)
        state.schedule(other, 100)
        with self.ledger.transaction() as db:
            db.execute("UPDATE task SET state='WAITING_APPROVAL' WHERE id=?", (self.task,))
            db.execute("UPDATE job SET state='RUNNING', lease=?, lease_until=101 WHERE task_id=?",
                       ("private lease", self.task))
            db.execute("INSERT INTO approval(task_id,operation,expires) VALUES (?,?,?)",
                       (self.task, "private operation", time() + 300))
        state.backup(self.source)

    def cli(self, *args, workspace=None):
        invocation = [sys.executable, "-B", "-m", "xenteck.cli", "sqlite-checkpoint", *map(str, args),
                      "--workspace", str(workspace or self.work)]
        return subprocess.run(invocation, env=os.environ.copy(), capture_output=True, text=True, timeout=12)

    def file_state(self, path):
        return path.read_bytes(), path.stat().st_mtime_ns

    def test_real_backup_inspection_and_staging_preserves_exact_bytes_and_does_not_resume(self):
        before = self.file_state(self.source)
        live = self.ledger.get(self.task), self.ledger.events(self.task)
        result = self.cli("inspect", self.source)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report, {
            "mode": "inspected", "sha256": sha256(before[0]).hexdigest(), "sqlite_integrity": "passed",
            "workspace_saved_counts": {"task_rows": 1, "waiting_approval_task_rows": 1,
                                       "running_job_rows": 1, "pending_job_rows": 0},
            "workspace_rebound": False, "worker_started": False, "authorizes_resume": False,
        })
        self.assertFalse(self.target.exists())
        confirmed = self.cli("stage", self.source, "--expect", report["sha256"], "--destination", self.target)
        self.assertEqual(confirmed.returncode, 0, confirmed.stderr)
        self.assertEqual(json.loads(confirmed.stdout), report | {"mode": "staged"})
        self.assertEqual(self.target.read_bytes(), before[0])
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(self.target.stat().st_ino, self.source.stat().st_ino)
        self.assertEqual(list(self.stage.iterdir()), [self.target])
        self.assertEqual(self.file_state(self.source), before)
        self.assertEqual((self.ledger.get(self.task), self.ledger.events(self.task)), live)
        for private in (str(self.root), self.task, "private prompt", "foreign private", "private operation", "private lease"):
            self.assertNotIn(private, result.stdout + confirmed.stdout)
        reread = self.cli("inspect", self.target)
        self.assertEqual(reread.returncode, 0, reread.stderr)
        self.assertEqual(json.loads(reread.stdout), report)
        print("Independent SQLite CLI inspected and staged an exact private backup without resuming a worker")

    def test_stale_hash_and_unbound_workspace_refuse_without_creating_any_destination(self):
        pin = sha256(self.source.read_bytes()).hexdigest()
        unknown = self.root / "recreated"
        unknown.mkdir(mode=0o700)
        scope = self.cli("inspect", self.source, workspace=unknown)
        self.assertEqual(scope.returncode, 0, scope.stderr)
        self.assertEqual(json.loads(scope.stdout)["workspace_saved_counts"]["task_rows"], 0)
        for expected, work in (("d" * 64, self.work), (pin, unknown)):
            refused = self.cli("stage", self.source, "--expect", expected, "--destination", self.target,
                               workspace=work)
            self.assertEqual(refused.returncode, 2, refused.stderr)
            self.assertEqual(refused.stdout, "")
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_existing_target_and_sidecars_are_not_overwritten_or_adopted(self):
        pin = sha256(self.source.read_bytes()).hexdigest()
        for picked in (self.target, self.target.with_suffix(".db-wal")):
            picked.write_text("important")
            refused = self.cli("stage", self.source, "--expect", pin, "--destination", self.target)
            self.assertEqual(refused.returncode, 2, refused.stderr)
            self.assertEqual(picked.read_text(), "important")
            self.assertEqual(list(self.stage.iterdir()), [picked])
            picked.unlink()
        wal = self.source.with_suffix(".db-wal")
        wal.symlink_to(self.target)
        refused = self.cli("inspect", self.source)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertEqual(refused.stdout, "")
        self.assertTrue(wal.is_symlink())

    def test_alias_hardlink_public_mode_corrupt_and_unrelated_database_are_refused(self):
        alias = self.backups / "alias.db"
        alias.symlink_to(self.source)
        self.assertEqual(self.cli("inspect", alias).returncode, 2)
        alias.unlink()
        os.link(self.source, alias)
        self.assertEqual(self.cli("inspect", self.source).returncode, 2)
        alias.unlink()
        self.source.chmod(0o644)
        self.assertEqual(self.cli("inspect", self.source).returncode, 2)
        self.source.chmod(0o600)
        bad = self.backups / "bad.db"
        bad.write_bytes(b"SQLite format 3\0".ljust(1024, b"\0"))
        bad.chmod(0o600)
        self.assertEqual(self.cli("inspect", bad).returncode, 2)
        bad.unlink()
        with closing(sqlite3.connect(bad)) as db:
            db.execute("CREATE TABLE nonruntime (note TEXT)")
        bad.chmod(0o600)
        self.assertEqual(self.cli("inspect", bad).returncode, 2)

    def test_replacement_after_capture_refuses_to_publish_even_if_bytes_match(self):
        from xenteck.sqlite_checkpoint import _audit

        def exchange(data, identity):
            copy = self.source.with_suffix(".copy")
            copy.write_bytes(data)
            copy.chmod(0o600)
            copy.replace(self.source)
            return _audit(data, identity)

        with patch("xenteck.sqlite_checkpoint._audit", side_effect=exchange):
            with self.assertRaisesRegex(ValueError, "changed"):
                inspect(self.source, self.work, expect=sha256(self.source.read_bytes()).hexdigest(),
                        destination=self.target)
        self.assertFalse(self.target.exists())

    def test_workspace_replacement_and_oversized_checkpoint_are_refused(self):
        digest = sha256(self.source.read_bytes()).hexdigest()
        self.work.rename(self.root / "old-workspace")
        self.work.mkdir(mode=0o700)
        refused = self.cli("stage", self.source, "--expect", digest, "--destination", self.target)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertFalse(self.target.exists())
        with self.source.open("r+b") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        refused = self.cli("inspect", self.source)
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertEqual(refused.stdout, "")

    def test_invalid_foreign_keys_refuse_even_when_sqlite_file_is_readable(self):
        with closing(sqlite3.connect(self.source)) as db:
            db.execute("DELETE FROM task WHERE id=?", (self.task,))
            db.commit()
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertIsNotNone(db.execute("PRAGMA foreign_key_check").fetchone())
        result = self.cli("inspect", self.source)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")

    def compare(self, candidate=None, *, task=None, workspace=None, expected=None, reference=None):
        reference = reference or self.source
        candidate = candidate or self.target
        return self.cli("compare-task", reference, candidate, "--task", task or self.task,
                        "--reference-sha256", sha256(reference.read_bytes()).hexdigest(),
                        "--candidate-sha256", expected or sha256(candidate.read_bytes()).hexdigest(),
                        workspace=workspace)

    def verdict(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertFalse(report["worker_started"])
        self.assertFalse(report["authorizes_resume"])
        for secret in (str(self.root), self.task, "private prompt", "private operation", "private lease"):
            self.assertNotIn(secret, result.stdout)
        return report["comparison"]

    def test_independent_cli_compares_exact_recovery_points_without_granting_resume(self):
        pin = sha256(self.source.read_bytes()).hexdigest()
        stage = self.cli("stage", self.source, "--expect", pin, "--destination", self.target)
        self.assertEqual(stage.returncode, 0, stage.stderr)
        before = self.file_state(self.source), self.file_state(self.target)
        self.assertEqual(self.verdict(self.compare()), {
            "presence": "both", "event_history": "identical", "same_task_record": True,
            "same_approval_records": True, "same_job_records": True,
        })
        self.assertEqual((self.file_state(self.source), self.file_state(self.target)), before)
        later = self.stage / "after-review.db"
        self.ledger.approve(self.task, "private operation", "deny", "private operator")
        with self.ledger.transaction() as db:
            db.execute("UPDATE job SET state='PENDING', lease=NULL WHERE task_id=?", (self.task,))
        State(self.ledger).backup(later)
        self.assertEqual(self.verdict(self.compare(later)), {
            "presence": "both", "event_history": "candidate_extends_reference", "same_task_record": True,
            "same_approval_records": False, "same_job_records": False,
        })
        self.assertEqual(self.verdict(self.compare(self.source, reference=later))["event_history"],
                         "reference_extends_candidate")
        print("Independent SQLite CLI compared two pinned recovery points without disclosing history or granting resume")

    def test_compare_distinguishes_divergent_history_from_same_history_with_queue_change(self):
        with self.ledger.transaction() as db:
            db.execute("UPDATE job SET state='PENDING' WHERE task_id=?", (self.task,))
        State(self.ledger).backup(self.target)
        queue_only = self.verdict(self.compare())
        self.assertEqual(queue_only["event_history"], "identical")
        self.assertFalse(queue_only["same_job_records"])
        divergent = self.stage / "diverged.db"
        with self.ledger.transaction() as db:
            db.execute("UPDATE event SET payload=? WHERE task_id=? AND seq=1",
                       ('{"different":"private data"}', self.task))
        State(self.ledger).backup(divergent)
        self.assertEqual(self.verdict(self.compare(divergent))["event_history"], "diverged")

    def test_comparison_refuses_stale_pins_and_does_not_expose_other_workspaces(self):
        fresh = self.ledger.create("new task", workspace=self.identity)
        State(self.ledger).backup(self.target)
        candidate_only = self.verdict(self.compare(task=fresh))
        self.assertEqual(candidate_only, {"presence": "candidate_only", "event_history": None,
                                          "same_task_record": None, "same_approval_records": None,
                                          "same_job_records": None})
        self.assertEqual(self.verdict(self.compare(self.source, task=fresh,
                                                   reference=self.target))["presence"], "reference_only")
        self.assertEqual(self.verdict(self.compare(task=fresh, workspace=self.other))["presence"], "neither")
        for bad in (self.compare(expected="e" * 64), self.compare(task="prefix")):
            self.assertEqual(bad.returncode, 2, bad.stderr)
            self.assertEqual(bad.stdout, "")

    def test_compare_refuses_replacement_after_read_even_when_bytes_match(self):
        from xenteck.sqlite_checkpoint import _event_prefix, compare_task

        data = self.source.read_bytes()
        self.target.write_bytes(data)
        self.target.chmod(0o600)
        pin = sha256(data).hexdigest()

        def exchange(*args):
            copy = self.stage / "replacement.db"
            copy.write_bytes(data)
            copy.chmod(0o600)
            copy.replace(self.target)
            return _event_prefix(*args)

        with patch("xenteck.sqlite_checkpoint._event_prefix", side_effect=exchange):
            with self.assertRaisesRegex(ValueError, "changed"):
                compare_task(self.source, self.target, self.work, task_id=self.task,
                             reference_sha256=pin, candidate_sha256=pin)

    def test_compare_rejects_a_sequence_gap_in_integrity_valid_database(self):
        with self.ledger.transaction() as db:
            db.execute("UPDATE event SET seq=2 WHERE task_id=? AND seq=1", (self.task,))
        State(self.ledger).backup(self.target)
        result = self.compare()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
