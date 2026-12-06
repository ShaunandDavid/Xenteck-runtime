"""Portable verification of the data-transfer component of the Compose drill."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from scripts.compose_checkpoint_fixture import RehearsalRefused, backup, restore
from xenteck.ledger import Ledger
from xenteck.state import State
from xenteck.workspace import Workspace


class ComposeCheckpointFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root / "state").mkdir(mode=0o700)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir(mode=0o700)
        self.db = self.root / "state/ledger.sqlite"
        self.ledger = Ledger(self.db)
        State(self.ledger)
        self.task = self.ledger.create("pending", workspace=Workspace(self.workspace).identity())
        with self.ledger.transaction() as db:
            db.execute("UPDATE task SET state='WAITING_APPROVAL' WHERE id=?", (self.task,))

    def rotate_state(self):
        directory = self.db.parent
        original = self.root / "original-state"
        directory.rename(original)
        directory.mkdir(mode=0o700)
        return original / self.db.name

    def test_online_wal_snapshot_moves_only_the_exact_older_ledger(self):
        with closing(self.ledger.connect()) as live:
            live.execute("BEGIN")
            live.execute("SELECT count(*) FROM task").fetchone()  # Hold an older read snapshot.
            checkpoint_only = self.ledger.create("already committed", workspace=Workspace(self.workspace).identity())
            self.assertTrue(self.db.with_suffix(".sqlite-wal").exists())
            data = backup(self.root)
            original_only = self.ledger.create("later marker", workspace=Workspace(self.workspace).identity())
        original = self.rotate_state()
        pin = sha256(data).hexdigest()
        damaged = data[:-1] + bytes([data[-1] ^ 1])
        with self.assertRaisesRegex(RehearsalRefused, "fingerprint mismatch"):
            restore(self.root, BytesIO(damaged), pin)
        self.assertEqual(list(self.db.parent.iterdir()), [])
        restore(self.root, BytesIO(data), pin)
        self.assertEqual(self.db.read_bytes(), data)
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro&immutable=1", uri=True)) as copied:
            self.assertEqual(copied.execute("SELECT state FROM task WHERE id=?", (self.task,)).fetchone(),
                             ("WAITING_APPROVAL",))
            self.assertEqual(copied.execute("SELECT id FROM task WHERE id=?", (checkpoint_only,)).fetchone(),
                             (checkpoint_only,))
            self.assertIsNone(copied.execute("SELECT id FROM task WHERE id=?", (original_only,)).fetchone())
        with closing(sqlite3.connect(original.as_uri() + "?mode=ro", uri=True)) as source:
            self.assertEqual(source.execute("SELECT id FROM task WHERE id=?", (original_only,)).fetchone(),
                             (original_only,))

    def test_restore_refuses_nonempty_volume_and_replaced_workspace(self):
        data = backup(self.root)
        with self.assertRaisesRegex(RehearsalRefused, "not empty"):
            restore(self.root, BytesIO(data), sha256(data).hexdigest())
        self.rotate_state()
        self.workspace.rename(self.root / "previous-workspace")
        self.workspace.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError, "no tasks bound"):
            restore(self.root, BytesIO(data), sha256(data).hexdigest())
        self.assertEqual(list(self.db.parent.iterdir()), [])

    def test_pinned_non_database_and_oversized_transfer_never_publish(self):
        self.rotate_state()
        for blob, wanted in ((b"x" * 1024, "not a SQLite"), (b"x" * (2 * 1024 * 1024 + 1), "fingerprint")):
            with self.subTest(size=len(blob)), self.assertRaisesRegex(ValueError, wanted):
                restore(self.root, BytesIO(blob), sha256(blob).hexdigest())
            self.assertEqual(list(self.db.parent.iterdir()), [])
