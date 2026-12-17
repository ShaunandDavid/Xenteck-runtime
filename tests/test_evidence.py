"""The tamper-evident record (run plan v7 item 15, B5; docs/DECISIONS.md "The tamper-evident record").

Pass line (SQLite, every run):
"Tamper-evident record: every new event carried a link to the one before; verify named the first
broken link after an edited payload, an edited time, a deleted event, two swapped events and an
event written without a link; a store from before the change kept working and its old events were
reported as unchained from before the change; a signed export of one task checked out against the
operator's public key, and a changed export, a different key and a store changed after the export
were each refused."

Second pass line (PostgreSQL, the postgres CI job):
"Tamper-evident record on PostgreSQL: a v9 store migrated to v10 kept its old events as unchained
from before the change, new events were linked, verify named an edited payload, and a signed export
checked out against the store."

What it does not show: anyone who can write the store can rebuild every link after an edit, so the
chain alone catches edits that did not rebuild it. A signed export pins what the store held when it
was exported; `check --db` against that export catches a later rewrite, a deleted tail or a deleted
task. Nothing here is a signature on the live store.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import unittest
from unittest.mock import patch

from xenteck import evidence, ledger_chain
from xenteck.ledger import Ledger
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:  # the optional approval extra
    Ed25519PrivateKey = None

PASS = ("Tamper-evident record: every new event carried a link to the one before; verify named the first broken "
        "link after an edited payload, an edited time, a deleted event, two swapped events and an event written "
        "without a link; a store from before the change kept working and its old events were reported as unchained "
        "from before the change; a signed export of one task checked out against the operator's public key, and a "
        "changed export, a different key and a store changed after the export were each refused.")
PG_PASS = ("Tamper-evident record on PostgreSQL: a v9 store migrated to v10 kept its old events as unchained from "
           "before the change, new events were linked, verify named an edited payload, and a signed export checked "
           "out against the store.")

# The event table and append exactly as they were before the change (ledger.py at 1e87176).
OLD_SCHEMA = """
CREATE TABLE task(
  id TEXT PRIMARY KEY, state TEXT NOT NULL, profile TEXT NOT NULL,
  max_turns INT NOT NULL, turns INT NOT NULL DEFAULT 0, revision INT NOT NULL DEFAULT 0,
  prompt TEXT NOT NULL, workspace TEXT NOT NULL, scopes TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE event(
  id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES task(id),
  seq INT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL,
  UNIQUE(task_id, seq));
"""
OLD_APPEND = """INSERT INTO event(task_id, seq, kind, payload, created)
SELECT ?, COALESCE(MAX(seq), 0)+1, ?, ?, ? FROM event WHERE task_id=?"""


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = evidence.main(list(argv)) or 0
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def report(*argv):
    code, out, err = run(*argv)
    return code, (json.loads(out) if out.strip() else None), err


def write_key(folder, key=None, mode=0o600):
    key = key or Ed25519PrivateKey.generate()
    path = Path(folder) / f"evidence-{os.urandom(4).hex()}.pem"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    path.chmod(mode)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    return path, public


class Store:
    """A private folder with a ledger and a workspace, as an operator would have them."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="xt-evidence-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.root.chmod(0o700)
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.keys = self.root / "keys"
        self.keys.mkdir(mode=0o700)
        self.out = self.root / "exports"
        self.out.mkdir(mode=0o700)
        self.work = self.root / "workspace"
        self.work.mkdir(mode=0o700)
        self.db = self.state / "ledger.db"
        # The operator's command line runs with umask 077 (cli.main), so its store is private.
        self.addCleanup(os.umask, os.umask(0o077))

    def sql(self, statement, params=()):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(statement, params)
            db.commit()

    def old_store(self):
        """A store written by the runtime before the change: one task with three unlinked events."""
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(OLD_SCHEMA)
            db.execute("INSERT INTO task VALUES(lower(hex(randomblob(16))),'NEW','fixture',8,0,0,'old','old-ws','[]',0)")
            old = db.execute("SELECT id FROM task").fetchone()[0]
            for kind, payload in (("state", {"from": None, "to": "NEW"}), ("note", {"n": 1}), ("note", {"n": 2})):
                db.execute(OLD_APPEND, (old, kind, json.dumps(payload), 1.5, old))
            db.commit()
        self.db.chmod(0o600)
        return old

    def busy_task(self, ledger, *, workspace=None):
        task = ledger.create("evidence fixture", workspace=workspace or Workspace(self.work).identity())
        row = ledger.change(ledger.get(task), target="PLANNING")
        row = ledger.change(row, target="RUNNING", records=(
            ("tool_started", {"operation": "a" * 64, "name": "file.read"}),
            ("tool_result", {"operation": "a" * 64, "name": "file.read", "status": "ok", "content": "\"caf\u00e9\""}),
        ))
        ledger.network(task, {"host": "example.test", "outcome": "refused"})
        ledger.change(row, target="CANCELLED")
        return task


class ChainOnSQLite(Store, unittest.TestCase):
    def test_every_new_event_is_linked_and_verify_passes(self):
        ledger = Ledger(self.db)
        tasks = [self.busy_task(ledger) for _ in range(3)]
        with closing(ledger.connect()) as db:
            rows = db.execute("SELECT task_id, seq, chain FROM event ORDER BY task_id, seq").fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(row["chain"] and len(row["chain"]) == 64 for row in rows))
        code, result, err = report("verify", "--db", str(self.db))
        self.assertEqual(code, 0, err)
        self.assertTrue(result["verified"])
        self.assertEqual((result["tasks"], result["events"], result["linked"], result["before_chain"]),
                         (3, len(rows), len(rows), 0))
        self.assertIsNone(result["first_broken"])
        code, one, err = report("verify", "--db", str(self.db), "--task", tasks[1])
        self.assertEqual(code, 0, err)
        self.assertEqual(one["task"], tasks[1])
        last = max(row["seq"] for row in rows if row["task_id"] == tasks[1])
        self.assertEqual(one["head"]["seq"], last)
        # The read is read-only: nothing in the store changed.
        with closing(ledger.connect()) as db:
            self.assertEqual(rows, db.execute("SELECT task_id, seq, chain FROM event ORDER BY task_id, seq").fetchall())

    def test_verify_names_the_first_broken_link(self):
        edits = {
            "an edited payload": ("UPDATE event SET payload=? WHERE task_id=? AND seq=3", ('{"from":"PLANNING"}',), 3),
            "an edited time": ("UPDATE event SET created=created+1 WHERE task_id=? AND seq=4", (), 4),
            "a deleted event": ("DELETE FROM event WHERE task_id=? AND seq=2", (), 2),
            "two swapped events": (None, (), 3),
            "an event without a link": ("INSERT INTO event(task_id, seq, kind, payload, created) "
                                        "VALUES(?, 8, 'state', '{}', 0)", (), 8),
        }
        for name, (statement, params, seq) in edits.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                Path(folder).chmod(0o700)
                self.db = Path(folder) / "ledger.db"
                ledger = Ledger(self.db)
                untouched = self.busy_task(ledger)
                task = self.busy_task(ledger)
                if statement is None:
                    with closing(sqlite3.connect(self.db)) as db:
                        db.execute("UPDATE event SET seq=-1 WHERE task_id=? AND seq=3", (task,))
                        db.execute("UPDATE event SET seq=3 WHERE task_id=? AND seq=4", (task,))
                        db.execute("UPDATE event SET seq=4 WHERE task_id=? AND seq=-1", (task,))
                        db.commit()
                else:
                    self.sql(statement, (*params, task))
                code, result, err = report("verify", "--db", str(self.db))
                self.assertEqual(code, 1, err)
                self.assertFalse(result["verified"])
                self.assertEqual(result["first_broken"]["task"], task)
                self.assertEqual(result["first_broken"]["seq"], seq, result["first_broken"])
                self.assertEqual([b["task"] for b in result["broken"]], [task])
                code, alone, _ = report("verify", "--db", str(self.db), "--task", untouched)
                self.assertEqual(code, 0)
                self.assertTrue(alone["verified"])

    def test_concurrent_writers_keep_one_chain(self):
        ledger = Ledger(self.db)
        task = ledger.create("concurrent", workspace=Workspace(self.work).identity())

        def write(n):
            for i in range(25):
                Ledger(self.db).network(task, {"writer": n, "i": i})

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(write, range(4)))
        code, result, err = report("verify", "--db", str(self.db), "--task", task)
        self.assertEqual(code, 0, err)
        self.assertEqual((result["events"], result["linked"]), (101, 101))

    def test_a_task_with_no_record_is_named(self):
        ledger = Ledger(self.db)
        self.busy_task(ledger)
        task = self.busy_task(ledger)
        self.sql("DELETE FROM event WHERE task_id=?", (task,))
        code, result, _ = report("verify", "--db", str(self.db))
        self.assertEqual(code, 1)
        self.assertEqual((result["first_broken"]["task"], result["first_broken"]["seq"]), (task, 1))
        self.assertIn("no record", result["first_broken"]["reason"])
        self.assertEqual(result["broken_tasks"], 1)

    def test_a_store_from_before_the_change_keeps_working(self):
        old = self.old_store()
        # Before the runtime opens it: read-only, every event is from before the change.
        code, result, err = report("verify", "--db", str(self.db))
        self.assertEqual(code, 0, err)
        self.assertEqual((result["events"], result["linked"], result["before_chain"]), (3, 0, 3))
        # The runtime opens it, keeps working and links what it writes from now on.
        ledger = Ledger(self.db)
        self.assertEqual([e["seq"] for e in ledger.events(old)], [1, 2, 3])
        ledger.change(ledger.get(old), target="CANCELLED")
        fresh = self.busy_task(ledger)
        code, result, err = report("verify", "--db", str(self.db))
        self.assertEqual(code, 0, err)
        self.assertEqual(result["before_chain"], 3)
        self.assertEqual(result["linked"], result["events"] - 3)
        code, older, _ = report("verify", "--db", str(self.db), "--task", old)
        self.assertEqual((older["before_chain"], older["linked"], older["head"]["seq"]), (3, 1, 4))
        self.assertIn("unchained from before the change", older["note"])
        code, newer, _ = report("verify", "--db", str(self.db), "--task", fresh)
        self.assertEqual(newer["before_chain"], 0)
        # The first link seals the old events: an old event edited after that breaks it.
        self.sql("UPDATE event SET payload='{\"n\":9}' WHERE task_id=? AND seq=2", (old,))
        code, result, _ = report("verify", "--db", str(self.db), "--task", old)
        self.assertEqual(code, 1)
        self.assertEqual(result["first_broken"]["seq"], 4)
        # Opening it again does not change anything that was there.
        Ledger(self.db)
        self.assertEqual(report("verify", "--db", str(self.db), "--task", fresh)[0], 0)


@unittest.skipIf(Ed25519PrivateKey is None, "the optional approval extra (cryptography) is not installed")
class SignedExport(Store, unittest.TestCase):
    def export(self, task, key, name="task.json"):
        return report("export", "--db", str(self.db), "--task", task, "--key", str(key),
                      "--out", str(self.out / name))

    def test_a_signed_export_checks_out_and_tampering_is_refused(self):
        ledger = Ledger(self.db)
        task = self.busy_task(ledger)
        other = self.busy_task(ledger)
        key, public = write_key(self.keys)
        code, result, err = self.export(task, key)
        self.assertEqual(code, 0, err)
        exported = self.out / "task.json"
        self.assertEqual(stat.S_IMODE(exported.stat().st_mode), 0o600)
        self.assertEqual(result["public_key"], public)
        document = json.loads(exported.read_text())
        self.assertEqual(document["task"]["id"], task)
        self.assertEqual([e["seq"] for e in document["events"]], [e["seq"] for e in ledger.events(task)])
        self.assertNotIn(other, exported.read_text())
        # Checked with the operator's public key, alone and against the store.
        code, checked, err = report("check", str(exported), "--public-key", public)
        self.assertEqual(code, 0, err)
        self.assertTrue(checked["signature_valid"] and checked["verified"])
        code, checked, err = report("check", str(exported), "--public-key", public, "--db", str(self.db))
        self.assertEqual(code, 0, err)
        self.assertEqual(checked["store"]["outcome"], "matches")
        # A different key.
        _, stranger = write_key(self.keys)
        code, checked, _ = report("check", str(exported), "--public-key", stranger)
        self.assertEqual(code, 1)
        self.assertFalse(checked["signature_valid"])
        # A changed export: the payload of one event, with its link left alone.
        changed = json.loads(exported.read_text())
        before = changed["events"][4]["payload"]
        changed["events"][4]["payload"] = before.replace("RUNNING", "FAILED")
        self.assertNotEqual(before, changed["events"][4]["payload"])
        forged = self.out / "forged.json"
        forged.write_text(json.dumps(changed))
        code, checked, _ = report("check", str(forged), "--public-key", public)
        self.assertEqual(code, 1)
        self.assertFalse(checked["signature_valid"])
        # A store changed after the export, even with every link rebuilt: the export catches it.
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE event SET payload=? WHERE task_id=? AND seq=2", ('{"from":"NEW","to":"PLANNING","x":1}', task))
            db.execute("DELETE FROM event WHERE task_id=? AND seq=(SELECT MAX(seq) FROM event WHERE task_id=?)",
                       (task, task))
            rows = db.execute("SELECT seq, kind, payload, created FROM event WHERE task_id=? ORDER BY seq",
                              (task,)).fetchall()
            prev = ledger_chain.GENESIS
            for seq, kind, payload, created in rows:
                prev = ledger_chain.link(task, seq, kind, payload, created, prev)
                db.execute("UPDATE event SET chain=? WHERE task_id=? AND seq=?", (prev, task, seq))
            db.commit()
        self.assertEqual(report("verify", "--db", str(self.db), "--task", task)[0], 0)
        code, checked, _ = report("check", str(exported), "--public-key", public, "--db", str(self.db))
        self.assertEqual(code, 1)
        self.assertEqual(checked["store"]["outcome"], "differs")
        self.assertEqual(checked["store"]["first_difference"]["seq"], 2)
        # A deleted task.
        code, alone, _ = self.export(other, key, "other.json")
        self.assertEqual(code, 0)
        self.sql("DELETE FROM event WHERE task_id=?", (other,))
        self.sql("DELETE FROM task WHERE id=?", (other,))
        code, checked, _ = report("check", str(self.out / "other.json"), "--public-key", public, "--db", str(self.db))
        self.assertEqual(code, 1)
        self.assertEqual(checked["store"]["outcome"], "task missing")
        print(PASS)

    def test_a_re_signed_export_and_an_old_event_changed_after_export_are_refused(self):
        old = self.old_store()
        ledger = Ledger(self.db)
        ledger.change(ledger.get(old), target="CANCELLED")
        key, public = write_key(self.keys)
        self.assertEqual(self.export(old, key, "old.json")[0], 0)
        exported = self.out / "old.json"
        document = json.loads(exported.read_text())
        self.assertEqual([e["chain"] is None for e in document["events"]], [True, True, True, False])
        self.assertEqual(report("check", str(exported), "--public-key", public, "--db", str(self.db))[0], 0)
        # Someone re-signs a changed export with a key of their own and puts that key in it.
        stranger = Ed25519PrivateKey.generate()
        del document["signature"]
        document["events"][1]["payload"] = '{"n":7}'
        document["public_key"] = evidence.public_hex(stranger)
        document["signature"] = stranger.sign(evidence.DOMAIN + evidence.canonical(document)).hex()
        resigned = self.out / "resigned.json"
        resigned.write_text(json.dumps(document))
        code, checked, _ = report("check", str(resigned), "--public-key", public)
        self.assertEqual(code, 1)
        self.assertFalse(checked["signature_valid"])
        # An old event, which has no link of its own, changed in the store after the export.
        self.sql("UPDATE event SET payload='{\"n\":8}' WHERE task_id=? AND seq=2", (old,))
        code, checked, _ = report("check", str(exported), "--public-key", public, "--db", str(self.db))
        self.assertEqual(code, 1)
        self.assertEqual(checked["store"]["first_difference"], {"seq": 2, "reason": "differs from the export"})

    def test_the_evidence_key_and_the_export_stay_private_and_outside_every_workspace(self):
        ledger = Ledger(self.db)
        task = self.busy_task(ledger)
        loose, _ = write_key(self.keys, mode=0o644)
        inside, _ = write_key(self.work)
        good, _ = write_key(self.keys)
        open_folder = self.root / "open"
        open_folder.mkdir(mode=0o755)
        open_folder.chmod(0o755)
        shared, _ = write_key(open_folder)
        link = self.keys / "link.pem"
        link.symlink_to(good)
        for name, key in (("loose", loose), ("inside", inside), ("shared folder", shared), ("link", link)):
            with self.subTest(name):
                code, result, err = self.export(task, key, f"{name}.json")
                self.assertEqual(code, 2, err)
                self.assertFalse((self.out / f"{name}.json").exists())
        # The export file: new, in a private folder, outside every workspace.
        self.assertEqual(self.export(task, good, "first.json")[0], 0)
        self.assertEqual(self.export(task, good, "first.json")[0], 2)
        code, _, err = report("export", "--db", str(self.db), "--task", task, "--key", str(good),
                              "--out", str(self.work / "leak.json"))
        self.assertEqual(code, 2)
        self.assertFalse((self.work / "leak.json").exists())
        code, _, err = report("export", "--db", str(self.db), "--task", task, "--key", str(good),
                              "--out", str(open_folder / "open.json"))
        self.assertEqual(code, 2)
        # An unknown task.
        code, _, err = report("export", "--db", str(self.db), "--task", "0" * 32, "--key", str(good),
                              "--out", str(self.out / "none.json"))
        self.assertEqual(code, 2)
        self.assertIn("no such task", err)


class LinkFunction(unittest.TestCase):
    def test_link_binds_every_field_and_the_one_before(self):
        base = ("t" * 32, 2, "state", '{"to":"RUNNING"}', 1765950000.123456, "b" * 64)
        first = ledger_chain.link(*base)
        self.assertRegex(first, r"\A[0-9a-f]{64}\Z")
        self.assertEqual(first, ledger_chain.link(*base))
        for i, changed in enumerate(("u" * 32, 3, "note", '{"to":"FAILED"}', 1765950000.123457, "c" * 64)):
            with self.subTest(field=i):
                values = list(base)
                values[i] = changed
                self.assertNotEqual(first, ledger_chain.link(*values))


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1",
                     "run with XENTECK_RUN_POSTGRES_TESTS=1 in a socket-enabled Linux test environment")
class ChainOnPostgres(unittest.TestCase):
    def test_a_migrated_store_links_new_events_and_exports(self):
        import pgserver
        from xenteck import postgres
        temp = tempfile.TemporaryDirectory(prefix="xtpg-")
        self.addCleanup(temp.cleanup)
        server = pgserver.get_server(Path(temp.name) / "db", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        dsn = server.get_uri(database="postgres")
        # A store at v9, before the change, with one task written the old way.
        with patch.object(postgres, "SCHEMA_VERSION", 9):
            postgres.PostgresLedger(dsn, migrate=True)
        legacy = postgres.PostgresLedger.__new__(postgres.PostgresLedger)
        legacy._config = postgres.validated_conninfo(dsn)
        with legacy.transaction() as db:
            db.execute("INSERT INTO task(id,state,profile,max_turns,prompt,workspace,scopes,created) "
                       "VALUES(md5('old'),'NEW','fixture',8,'old','old-ws','[]',0)")
            old = db.execute("SELECT id FROM task").fetchone()["id"]
            for n in range(3):
                db.execute(OLD_APPEND, (old, "note", json.dumps({"n": n}), 2.5, old))
        self.assertEqual(postgres.SCHEMA_VERSION, 10)
        with self.assertRaises(ValueError):
            postgres.PostgresLedger(dsn)
        ledger = postgres.PostgresLedger(dsn, migrate=True)
        ledger.change(ledger.get(old), target="CANCELLED")
        work = Path(temp.name) / "workspace"
        work.mkdir()
        fresh = Store.busy_task(self, ledger, workspace=Workspace(work).identity())
        environment = {"XENTECK_POSTGRES_DSN": dsn}
        with patch.dict(os.environ, environment):
            code, result, err = report("verify", "--postgres")
            self.assertEqual(code, 0, err)
            self.assertEqual(result["before_chain"], 3)
            self.assertEqual(result["linked"], result["events"] - 3)
            code, older, _ = report("verify", "--postgres", "--task", old)
            self.assertEqual((older["before_chain"], older["linked"]), (3, 1))
            if Ed25519PrivateKey is not None:
                keys = Path(temp.name) / "keys"
                keys.mkdir(mode=0o700)
                out = Path(temp.name) / "out"
                out.mkdir(mode=0o700)
                key, public = write_key(keys)
                code, _, err = report("export", "--postgres", "--task", fresh, "--key", str(key),
                                      "--out", str(out / "fresh.json"))
                self.assertEqual(code, 0, err)
                code, checked, err = report("check", str(out / "fresh.json"), "--public-key", public, "--postgres")
                self.assertEqual(code, 0, err)
                self.assertEqual(checked["store"]["outcome"], "matches")
            with ledger.transaction() as db:
                db.execute("UPDATE event SET payload='{}' WHERE task_id=? AND seq=2", (fresh,))
            code, result, _ = report("verify", "--postgres")
            self.assertEqual(code, 1)
            self.assertEqual((result["first_broken"]["task"], result["first_broken"]["seq"]), (fresh, 2))
        print(PG_PASS)


if __name__ == "__main__":
    unittest.main()
