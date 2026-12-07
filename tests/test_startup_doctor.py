"""Local state diagnostics do not open a database or start dependencies."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.ledger import Ledger
from xenteck import startup_doctor as doctor
from xenteck.workspace_profile import create


class StartupDoctor(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "PRIVATE_WORKSPACE"
        self.state = self.root / "PRIVATE_STATE"
        self.work.mkdir()
        self.state.mkdir(mode=0o700)
        self.db = self.state / "PRIVATE_NAME.sqlite"

    def call(self, *args, want=0):
        command = [sys.executable, "-m", "xenteck.cli", "doctor", "--db", str(self.db), *args]
        outcome = subprocess.run(command, check=False, env=os.environ | {"XENTECK_POSTGRES_DSN": "PRIVATE_DSN"},
                                 capture_output=True, text=True, timeout=10)
        self.assertEqual(outcome.returncode, want, outcome.stderr)
        self.assertEqual(outcome.stderr, "")
        self.assertNotIn("PRIVATE_", outcome.stdout)
        return json.loads(outcome.stdout)

    def read(self, *, db=None, surface="cli", profile=None):
        return doctor.inspect(workspace=None if profile else self.work, profile=profile,
                              database=db if db is not None else self.db, surface=surface)

    @staticmethod
    def rows(report):
        return {row["check"]: row for row in report["checks"]}

    def test_new_and_existing_through_real_cli_are_read_only_and_redacted(self):
        report = self.call("--workspace", str(self.work))
        self.assertTrue(report["ready_to_attempt"])
        self.assertEqual(self.rows(report)["state_file"]["observed"], "new")
        self.assertEqual(list(self.state.iterdir()), [])
        old = os.umask(0o077)
        try:
            ledger = Ledger(self.db)
            ledger.create("PRIVATE_CONTENT")
        finally:
            os.umask(old)
        snapshots = {p.name:p.read_bytes() for p in self.state.iterdir()}
        report = self.call("--workspace", str(self.work))
        self.assertTrue(report["ready_to_attempt"])
        self.assertEqual(self.rows(report)["state_file"]["observed"], "existing_sqlite_header")
        self.assertTrue(all(value is False for value in report["boundaries"].values()))
        self.assertEqual({p.name:p.read_bytes() for p in self.state.iterdir()}, snapshots)
        print("Real startup doctor checked new and existing private SQLite paths without opening SQLite, launching a service, or writing state",
              flush=True)

    def test_sidecars_and_links_fail_closed_without_reading_rejected_files(self):
        wal = self.state / (self.db.name + "-wal")
        wal.write_bytes(b"PRIVATE_WAL")
        wal.chmod(0o600)
        rows = self.rows(self.call("--workspace", str(self.work), want=2))
        self.assertEqual(rows["state_neighborhood"]["result"], "blocked")
        wal.unlink()
        secret = self.state / "not-sqlite.bin"
        secret.write_bytes(b"PRIVATE_NOT_THE_DB")
        secret.chmod(0o600)
        self.db.symlink_to(secret)
        with patch("xenteck.startup_doctor.os.fdopen", side_effect=AssertionError("rejected file opened")):
            self.assertEqual(self.rows(self.read())["state_file"]["result"], "blocked")
        self.db.unlink()
        os.link(secret, self.db)
        with patch("xenteck.startup_doctor.os.fdopen", side_effect=AssertionError("rejected file opened")):
            self.assertFalse(self.read()["ready_to_attempt"])
        self.db.unlink()
        self.db.write_bytes(b"PRIVATE_CONTENT_BAD_HEADER")
        self.db.chmod(0o600)
        self.assertEqual(self.rows(self.read())["state_file"]["result"], "blocked")
        self.db.write_bytes(doctor._MAGIC)
        lock = self.state / (self.db.name + ".locks")
        lock.mkdir(mode=0o755)
        self.assertEqual(self.rows(self.read())["state_neighborhood"]["result"], "blocked")
        self.assertEqual(secret.read_bytes(), b"PRIVATE_NOT_THE_DB")

    def test_profile_refuses_workspace_replacement_and_state_in_tool_root(self):
        profile = self.state / "workspace.json"
        create(profile, self.work)
        self.assertEqual(self.rows(self.read(profile=profile))["workspace"]["observed"], "profile")
        inside = self.work / "state.sqlite"
        self.assertEqual(self.rows(self.read(db=inside))["state_selection"]["result"], "blocked")
        self.assertFalse(inside.exists())
        self.work.rename(self.root / "previous")
        self.work.mkdir()
        rows = self.rows(self.call("--workspace-profile", str(profile), want=2))
        self.assertEqual(rows["workspace"]["result"], "blocked")
        self.assertNotIn("state_file", rows)

    def test_missing_packages_are_actionable_without_backend_invocation(self):
        with (patch("xenteck.startup_doctor.version", side_effect=doctor.PackageNotFoundError),
              patch("sqlite3.connect", side_effect=AssertionError("database opened")),
              patch("socket.create_connection", side_effect=AssertionError("network used")),
              patch("subprocess.Popen", side_effect=AssertionError("subprocess started"))):
            report = self.read(surface="terminal")
            self.assertFalse(report["ready_to_attempt"])
            row = self.rows(report)["surface"]
            self.assertEqual(row["observed"]["missing_distributions"], ["textual"])
            self.assertIn("locked environment", row["next"])
            self.assertTrue(self.read()["ready_to_attempt"])
        self.assertFalse(self.db.exists())
        self.state.chmod(0o755)
        self.assertEqual(self.rows(self.read())["state_parent"]["result"], "blocked")

    def test_concurrent_state_file_replacement_invalidates_observation(self):
        self.db.write_bytes(doctor._MAGIC)
        self.db.chmod(0o600)
        replacement = self.state / "next.sqlite"
        replacement.write_bytes(doctor._MAGIC)
        replacement.chmod(0o600)
        check = doctor._header

        def replacing(parent, name, snapshot):
            result = check(parent, name, snapshot)
            os.replace(replacement, self.db)
            return result

        with patch("xenteck.startup_doctor._header", side_effect=replacing):
            report = self.read()
        self.assertFalse(report["ready_to_attempt"])
        self.assertEqual(self.rows(report)["selection_stable"]["result"], "blocked")
