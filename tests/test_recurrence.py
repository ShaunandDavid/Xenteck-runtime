from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from xenteck.ledger import Conflict, Ledger
from xenteck.recurring import ANSWER, PROFILE, Recurrence, open_private_state
from xenteck.state import State
from xenteck.workspace import Workspace


class RecurringFixture(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = root / "project"
        self.workspace.mkdir()
        self.sample = self.workspace / "unchanged.txt"
        self.sample.write_bytes(b"keep me")
        self.other = root / "other"
        self.other.mkdir()
        self.private = root / "private"
        self.private.mkdir(mode=0o700)
        self.path = self.private / "state.sqlite"
        self.identity = Workspace(self.workspace).identity()
        self.now = 1000
        self.ledger = Ledger(self.path)
        self.path.chmod(0o600)
        self.state = State(self.ledger, clock=lambda: self.now)
        self.repeat = Recurrence(self.state, self.identity)

    def run_cli(self, *args, workspace=None, database=None, extra=()):
        backend = ["--db", str(database or self.path)]
        return subprocess.run(
            [sys.executable, "-m", "xenteck.cli", *backend, "--workspace",
             str(workspace or self.workspace), *extra, *map(str, args)],
            capture_output=True, text=True, timeout=10, check=False,
        )

    def cli_json(self, *args):
        p = self.run_cli(*args)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_coalesces_without_queue_growth_and_reopens(self):
        key = self.repeat.add(1100, 2000, 60, approve_fixture=True)["id"]
        self.assertEqual(self.repeat.tick(key)["outcome"], "not_due")
        self.now = 1310
        first = self.repeat.tick(key)
        self.assertEqual((first["outcome"], first["slot"], first["next_due"]), ("enqueued", 1280, 1340))
        self.assertEqual(self.repeat.tick(key)["outcome"], "not_due")
        self.now = 1450
        reopened = Recurrence(State(Ledger(self.path), clock=lambda: self.now), self.identity)
        self.assertEqual(reopened.tick(key)["outcome"], "previous_open")
        self.assertEqual(len(self.state.jobs(self.identity)), 1)
        claimed = self.state.claim(workspace=self.identity, profiles=[PROFILE])
        self.assertEqual(claimed["id"], first["job_id"])
        self.state.finish(claimed["id"], claimed["lease"])
        second = reopened.tick(key)
        self.assertEqual((second["outcome"], second["slot"]), ("enqueued", 1400))
        self.assertNotEqual(second["task_id"], first["task_id"])
        self.now = 1200
        self.assertEqual(reopened.tick(key)["outcome"], "not_due")
        self.assertEqual(len(self.state.jobs(self.identity)), 2)

    def test_pause_resume_cancel_expiry_and_replaced_workspace(self):
        key = self.repeat.add(1000, 1250, 60, approve_fixture=True)["id"]
        self.assertEqual(self.repeat.change(key, "pause")["status"], "paused")
        self.now = 1120
        self.assertEqual(self.repeat.tick(key)["outcome"], "paused")
        self.assertEqual(self.state.jobs(self.identity), [])
        self.repeat.change(key, "resume")
        first = self.repeat.tick(key)
        self.assertEqual(first["slot"], 1120)
        self.repeat.change(key, "cancel")
        self.now = 1180
        self.assertEqual(self.repeat.tick(key)["outcome"], "cancelled")
        self.assertEqual(self.state.jobs(self.identity)[0]["state"], "PENDING")
        with self.assertRaises(Conflict):
            self.repeat.change(key, "resume")
        expired = self.repeat.add(1180, 1250, 60, approve_fixture=True)["id"]
        self.now = 1250
        self.assertEqual(self.repeat.tick(expired)["outcome"], "expired")
        self.workspace.rename(self.workspace.with_name("original"))
        self.workspace.mkdir()
        replacement = Recurrence(self.state, Workspace(self.workspace).identity())
        with self.assertRaises(Conflict):
            replacement.inspect(key)

    def test_expired_single_attempt_is_not_replayed(self):
        key = self.repeat.add(1000, 1300, 60, approve_fixture=True)["id"]
        first = self.repeat.tick(key)
        self.assertEqual(self.state.claim(1, workspace=self.identity, profiles=[PROFILE])["id"], first["job_id"])
        self.now = 1060
        self.assertEqual(self.repeat.tick(key)["outcome"], "previous_open")
        self.assertIsNone(self.state.claim(1, workspace=self.identity, profiles=[PROFILE]))
        self.assertEqual(self.state.jobs(self.identity)[0]["state"], "EXHAUSTED")
        second = self.repeat.tick(key)
        self.assertEqual((second["outcome"], second["slot"]), ("enqueued", 1060))
        self.assertNotEqual(first["task_id"], second["task_id"])
        self.assertEqual(self.ledger.get(first["task_id"])["state"], "NEW")

    def test_rolls_back_task_queue_and_slot_together_on_late_failure(self):
        key = self.repeat.add(1000, 1200, 60, approve_fixture=True)["id"]
        original = self.ledger._append

        def fail_late(db, task, kind, payload):
            if kind == "recurring_fixture_tick":
                raise RuntimeError("synthetic failed audit")
            return original(db, task, kind, payload)

        with patch.object(self.ledger, "_append", side_effect=fail_late):
            with self.assertRaisesRegex(RuntimeError, "failed audit"):
                self.repeat.tick(key)
        self.assertEqual(self.ledger.list(), [])
        self.assertEqual(self.state.jobs(self.identity), [])
        self.assertEqual(self.repeat.inspect(key)["next_due"], 1000)
        self.assertEqual(self.repeat.tick(key)["outcome"], "enqueued")

    def test_independent_clients_race_one_tick_and_worker_reopens_exact_job(self):
        now = int(time())
        key = self.cli_json("recurring", "create", now - 125, now + 180, 60, "--approve-fixture")["id"]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.cli_json("recurring", "tick", key), range(2)))
        self.assertEqual([r["outcome"] for r in results].count("enqueued"), 1)
        accepted = next(r for r in results if r["outcome"] == "enqueued")
        self.assertEqual({r["task_id"] for r in results}, {accepted["task_id"]})
        self.assertEqual(self.ledger.get(accepted["task_id"])["scopes"], "[]")
        self.assertEqual(self.run_cli("recurring", "tick", key, workspace=self.other).returncode, 2)
        self.now = now - 120  # Make both ordinary leases already expired at the CLI clock.
        unrelated = self.ledger.create("Other job", workspace=self.identity)
        pending = self.state.schedule(unrelated, 0, max_attempts=1)
        lease = self.state.claim(lease_seconds=1, workspace=self.identity, profiles=["fixture"])
        self.assertEqual(lease["id"], pending)
        self.assertEqual(self.cli_json("worker-once"), {"job": None})
        # The ordinary worker can reconcile its own lease but does not own the recurrence.
        unrelated2 = self.ledger.create("Other job", workspace=self.identity)
        pending2 = self.state.schedule(unrelated2, 0, max_attempts=1)
        self.assertEqual(self.state.claim(lease_seconds=1, workspace=self.identity, profiles=["fixture"])["id"], pending2)
        self.assertEqual(self.cli_json("recurring", "work-once"), {"job": accepted["job_id"], "outcome": "DONE"})
        self.assertEqual(self.cli_json("recurring", "work-once"), {"job": None})
        self.assertEqual({j["id"]: j["state"] for j in self.state.jobs(self.identity)}[pending2], "RUNNING")
        stored = self.cli_json("status", accepted["task_id"])
        self.assertEqual((stored["state"], stored["answer"], stored["turns"]), ("COMPLETE", ANSWER, 1))
        events = self.ledger.events(accepted["task_id"])
        self.assertEqual([e["payload"] for e in events if e["kind"] == "recurring_fixture_tick"],
                         [{"schedule": key, "slot": accepted["slot"], "job": accepted["job_id"]}])
        self.assertFalse(any(e["kind"].startswith("tool_") for e in events))
        self.assertEqual(list(self.workspace.iterdir()), [self.sample])
        self.assertEqual(self.sample.read_bytes(), b"keep me")
        print("Real SQLite recurrence clients queued one slot and a separate worker ran it once")

    def test_disappearing_private_sidecar_gets_one_fresh_observation(self):
        sidecar = self.path.with_name(self.path.name + "-wal")
        sidecar.touch(mode=0o600)
        lstat = Path.lstat
        observations = []

        def disappeared(path):
            if path == sidecar:
                observations.append(path.name)
                if len(observations) == 1:
                    fields = list(lstat(path))
                    path.unlink()
                    fields[3] = 0  # The sampled inode lost its final directory entry.
                    return os.stat_result(fields)
            return lstat(path)

        with patch.object(Path, "lstat", disappeared):
            reopened = open_private_state(self.path, self.workspace)
        self.assertEqual(observations, [sidecar.name, sidecar.name])
        self.assertEqual(reopened.ledger.list(self.identity), [])

    def test_sidecar_retry_refuses_persistent_churn_and_unsafe_replacement(self):
        sidecar = self.path.with_name(self.path.name + "-wal")
        lstat = Path.lstat
        for replacement in (None, "public", "symlink", "hardlink"):
            with self.subTest(replacement=replacement):
                sidecar.touch(mode=0o600)
                fields = list(lstat(sidecar))
                fields[3] = 0
                observations = []

                def sample(path):
                    if path != sidecar:
                        return lstat(path)
                    observations.append(path.name)
                    if len(observations) == 1 and replacement is not None:
                        path.unlink()
                        if replacement == "public":
                            path.touch(mode=0o600)
                            path.chmod(0o644)
                        elif replacement == "symlink":
                            path.symlink_to(self.path)
                        else:
                            os.link(self.path, path)
                    if len(observations) == 1 or replacement is None:
                        return os.stat_result(fields)
                    return lstat(path)

                with patch.object(Path, "lstat", sample), patch("xenteck.recurring.Ledger") as ledger:
                    with self.assertRaisesRegex(ValueError, "private, non-linked regular files"):
                        open_private_state(self.path, self.workspace)
                    ledger.assert_not_called()
                self.assertEqual(len(observations), 3 if replacement is None else 2)
                sidecar.unlink()

    def test_main_database_never_gets_the_sidecar_retry(self):
        lstat = Path.lstat
        observed = []

        def sample(path):
            meta = lstat(path)
            if path == self.path:
                observed.append(path.name)
                fields = list(meta)
                fields[3] = 0
                return os.stat_result(fields)
            return meta

        with patch.object(Path, "lstat", sample), patch("xenteck.recurring.Ledger") as ledger:
            with self.assertRaisesRegex(ValueError, "private, non-linked regular files"):
                open_private_state(self.path, self.workspace)
            ledger.assert_not_called()
        self.assertEqual(observed, [self.path.name])

    def test_refuses_invalid_operator_bounds_backends_and_storage(self):
        for inputs in ((1000, 2000, 59), (1000, 2000, 86401),
                       (1000, 1000, 60), (999, 1000, 60), (1000, 3_000_000, 60)):
            with self.subTest(inputs=inputs), self.assertRaises(ValueError):
                self.repeat.add(*inputs, approve_fixture=True)
        args = ("recurring", "create", int(time()), int(time()) + 180, 60)
        self.assertEqual(self.run_cli(*args).returncode, 2)
        args += ("--approve-fixture",)
        self.assertEqual(self.run_cli(*args, extra=("--local-model", "unused")).returncode, 2)
        self.assertEqual(self.run_cli(*args, database=self.workspace / "unsafe.sqlite").returncode, 2)
        alias = self.private / "linked.sqlite"
        alias.symlink_to(self.path)
        self.assertEqual(self.run_cli(*args, database=alias).returncode, 2)
        alias.unlink()
        os.link(self.path, alias)
        self.assertEqual(self.run_cli(*args, database=alias).returncode, 2)
        alias.unlink()
        self.private.chmod(0o755)
        self.assertEqual(self.run_cli(*args).returncode, 2)
        self.private.chmod(0o700)
        self.assertEqual(self.ledger.list(), [])


if __name__ == "__main__":
    unittest.main()
