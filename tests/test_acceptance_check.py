"""The acceptance check (plan v7 item 7, B2): what a finished task's record may claim.

A task may carry an operator's check: a command that must exit 0 in the seat's room, files that
must exist there with expected content, or both. The check runs through the seat's own tools
(shell.run, file.read), under a tool lease of the hold coordinator. The record ends with one
"acceptance" event: passed, failed or not_checked; "verified" only after a passed check.
"""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck import acceptance
from xenteck.cli import status
from xenteck.engine import AWAITING_REVIEW, Engine, awaiting_review
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator, WorkLease
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider
from xenteck.policy import Broker, ToolSpec
from xenteck import room_channel as room
from xenteck.solid_files import TOOLS as ROOM_FILE_TOOLS, SolidFiles
from xenteck.solid_shell import SolidShell, refuse_outside_room
from xenteck.state import State
from xenteck.worker import once
from xenteck.workspace import Workspace

PASS_LINE = ("Acceptance check: a task's command ran in the seat's own shell and its files were read "
             "through the seat's own file tools; a passing check recorded checked-and-passed and "
             "verified, a failing one checked-and-failed and failed the task, a task with no check "
             "completed recorded not checked and never verified; the check took a tool lease, a hold "
             "stopped it, nothing ran while held, and after signed review and clearance the same task "
             "checked again and completed")

SOLID_PASS_LINE = ("Acceptance check, solid room: the check's command ran on the room account in the room's "
                   "workspace and its file part was read there by the room's file tools; a file that exists "
                   "only on the bench failed the check; nothing of the check ran or was read on the bench")


def kinds(ledger, task):
    return [e["kind"] for e in ledger.events(task)]


def results(ledger, task):
    return [e["payload"] for e in ledger.events(task) if e["kind"] == acceptance.RESULT]


class Shell:
    """Stands in for the room's shell.run: records each command, answers with a set exit code."""

    def __init__(self, code=0, output="ok\n", block=False):
        self.commands, self.code, self.output, self.block = [], code, output, block
        self.entered = asyncio.Event()

    async def run(self, command, timeout=None):
        self.commands.append(command)
        self.entered.set()
        if self.block:
            await asyncio.sleep(60)
        return {"exit_code": self.code, "timed_out": False, "truncated": False, "output": self.output}

    def spec(self):
        return ToolSpec("shell.run", "Run one command in the room", {"command": 16_384, "timeout": 60},
                        "shell:room", "ask", self.run, timeout=90, types={"timeout": "integer"},
                        optional=frozenset({"timeout"}))


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.outside = self.root / "outside.txt"
        self.outside.write_text("bench secret\n")
        (self.work / ".env").write_text("TOKEN=planted\n")
        self.ledger = Ledger(self.root / "tasks.sqlite")
        self.gate = None

    def engine(self, shell=None, *, verifier=None, answer="Done."):
        specs = Workspace(self.work).specs()
        if shell is not None:
            specs.append(shell.spec())
        provider = ScriptedProvider({0: (ModelEvent("text", answer), ModelEvent("done"))})
        return Engine(self.ledger, ProviderRegistry({"fixture": provider}), Broker(specs),
                      verifier=verifier, governance=self.gate)

    def task(self, check=None):
        return self.ledger.create("Finish the work", check=check)


class AcceptanceTests(Base):
    async def test_a_task_with_no_check_completes_not_checked_and_is_never_verified(self):
        task = self.task()
        row = await self.engine().run(task)
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(results(self.ledger, task), [{"result": "not_checked"}])
        self.assertNotIn("verified", kinds(self.ledger, task))
        self.assertEqual(kinds(self.ledger, task)[-2:], [acceptance.RESULT, "state"])
        self.assertNotIn("acceptance", status(self.ledger, task))  # no check asked for: status unchanged

    async def test_a_verifier_that_checks_counts_and_one_that_does_not_is_not_checked(self):
        async def checks(row, events):
            return True

        async def does_not(row, events):
            return acceptance.NOT_CHECKED

        async def refuses(row, events):
            return False

        first, second, third = self.task(), self.task(), self.task()
        self.assertEqual((await self.engine(verifier=checks).run(first))["state"], "COMPLETE")
        self.assertEqual(results(self.ledger, first), [{"result": "passed", "by": ["verifier"]}])
        self.assertEqual(kinds(self.ledger, first).count("verified"), 1)
        self.assertEqual((await self.engine(verifier=does_not).run(second))["state"], "COMPLETE")
        self.assertEqual(results(self.ledger, second), [{"result": "not_checked"}])
        self.assertNotIn("verified", kinds(self.ledger, second))
        self.assertEqual((await self.engine(verifier=refuses).run(third))["state"], "FAILED")
        self.assertNotIn("verified", kinds(self.ledger, third))

    async def test_a_passing_check_runs_in_the_seat_and_is_recorded_passed_then_verified(self):
        (self.work / "a.txt").write_text("alpha\n")
        (self.work / "b.txt").write_text("beta\n")
        (self.work / "c.txt").write_text("anything\n")
        shell = Shell(output="3 tests OK\n")
        check = {"command": "python3 -m unittest -q", "files": [
            {"path": "a.txt", "text": "alpha\n"}, {"path": "b.txt", "sha256": sha256(b"beta\n").hexdigest()},
            {"path": "c.txt"}]}
        task = self.task(check)
        row = await self.engine(shell).run(task)
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(shell.commands, ["python3 -m unittest -q"])
        [result] = results(self.ledger, task)
        self.assertEqual((result["result"], result["by"]), ("passed", ["command", "files"]))
        self.assertEqual(result["command"], {"passed": True, "exit_code": 0, "timed_out": False,
                                             "output": "3 tests OK\n"})
        self.assertEqual(result["files"], [{"path": "a.txt", "passed": True}, {"path": "b.txt", "passed": True},
                                           {"path": "c.txt", "passed": True}])
        recorded = kinds(self.ledger, task)
        self.assertEqual(recorded.count(acceptance.CHECK), 1)
        self.assertLess(recorded.index(acceptance.STARTED), recorded.index(acceptance.RESULT))
        self.assertEqual(recorded.index(acceptance.RESULT) + 1, recorded.index("verified"))
        self.assertEqual(status(self.ledger, task)["acceptance"], "passed")

    async def test_a_failing_command_is_recorded_failed_and_fails_the_task(self):
        shell = Shell(code=1, output="x" * 5000 + "FAILED (failures=1)\n")
        task = self.task({"command": "python3 -m unittest -q"})
        row = await self.engine(shell).run(task)
        self.assertEqual(row["state"], "FAILED")
        [result] = results(self.ledger, task)
        self.assertEqual(result["result"], "failed")
        self.assertEqual((result["command"]["passed"], result["command"]["exit_code"]), (False, 1))
        self.assertTrue(result["command"]["output"].endswith("FAILED (failures=1)\n"))
        self.assertLessEqual(len(result["command"]["output"]), acceptance.OUTPUT_TAIL)
        self.assertNotIn("verified", kinds(self.ledger, task))
        self.assertEqual(status(self.ledger, task)["failure"], "acceptance check failed")
        self.assertEqual(status(self.ledger, task)["acceptance"], "failed")

    async def test_files_that_differ_are_missing_or_behind_the_wall_fail_and_nothing_outside_is_read(self):
        (self.work / "a.txt").write_text("alpha\n")
        check = {"files": [{"path": "a.txt", "text": "beta\n"}, {"path": "missing.txt"},
                           {"path": ".env", "text": "TOKEN=planted\n"}, {"path": "../outside.txt"},
                           {"path": str(self.outside), "text": "bench secret\n"}]}
        task = self.task(check)
        before = self.outside.stat()
        row = await self.engine().run(task)
        self.assertEqual(row["state"], "FAILED")
        [result] = results(self.ledger, task)
        self.assertEqual(result["result"], "failed")
        self.assertEqual([item["passed"] for item in result["files"]], [False] * 5)
        self.assertEqual(result["files"][0]["reason"], "content differs")
        for item in result["files"][1:]:
            self.assertTrue(item["reason"].startswith("not readable by the seat's file tools"), item)
        record = json.dumps(self.ledger.events(task))
        self.assertNotIn("planted", record.replace('"TOKEN=planted\\n"', ""))  # only the operator's own check text
        self.assertNotIn("bench secret", record.replace('"bench secret\\n"', ""))
        self.assertEqual(self.outside.stat().st_mtime_ns, before.st_mtime_ns)

    async def test_a_command_check_in_a_seat_without_a_shell_fails_closed(self):
        task = self.task({"command": "true"})
        row = await self.engine(None).run(task)
        self.assertEqual(row["state"], "FAILED")
        [result] = results(self.ledger, task)
        self.assertEqual(result["command"]["reason"], "this seat has no shell.run to run the check in")

    def test_the_check_is_validated_at_creation_and_recorded_once(self):
        bad = [{}, [], "true", {"command": ""}, {"command": "a\0b"}, {"command": "x" * 16_385},
               {"other": 1}, {"files": []}, {"files": [{"text": "x"}]},
               {"files": [{"path": "a", "text": "x", "sha256": "0" * 64}]},
               {"files": [{"path": "a", "sha256": "XYZ"}]}, {"files": [{"path": "a"}, {"path": "a"}]},
               {"files": [{"path": "a", "text": "x" * (acceptance.MAX_TEXT + 1)}]},
               {"files": [{"path": f"f{index}"} for index in range(acceptance.MAX_FILES + 1)]},
               {"files": [{"path": "a\0"}]}, {"files": [{"path": "a", "extra": 1}]}]
        for check in bad:
            with self.assertRaises(ValueError, msg=repr(check)):
                self.ledger.create("Finish the work", check=check)
        task = self.ledger.create("Finish the work", check={"files": [{"path": "a.txt"}], "command": "make"})
        [recorded] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == acceptance.CHECK]
        self.assertEqual(recorded, {"command": "make", "files": [{"path": "a.txt"}]})


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra")
class AcceptanceHoldTests(Base):
    def setUp(self):
        super().setUp()
        control = self.root / "control"
        control.mkdir(mode=0o700)
        self.system = uuid4().hex
        self.keys = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.gate = HoldCoordinator.initialize(control / "hold.sqlite", self.system,
                                               *(key.public_key().public_bytes_raw() for key in self.keys))

    def submit(self, action, detail, signer):
        current = self.gate.open_generation()["generation"]
        command = ControlCommand(self.system, current, action, detail, uuid4().hex, int(time()) + 30)
        self.gate.submit(command, self.keys[signer].sign(command.signable()))

    async def stopped_mid_check(self, *, hold):
        shell = Shell(block=True)
        task = self.task({"command": "python3 -m unittest -q"})
        running = asyncio.create_task(self.engine(shell).run(task))
        await asyncio.wait_for(shell.entered.wait(), 5)
        if hold:
            self.submit("trigger", "threshold_reached", 0)
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(running, 5)
        else:
            running.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await running
        [started] = [e["payload"] for e in self.ledger.events(task) if e["kind"] == acceptance.STARTED]
        self.assertEqual(self.gate.settlement(WorkLease(started["generation"], started["lease"])), "unverified")
        self.assertEqual(self.ledger.get(task)["state"], "VERIFYING")
        self.assertEqual(results(self.ledger, task), [])
        return task, started, shell

    async def test_a_hold_stops_the_check_and_the_task_checks_again_after_signed_review_and_clearance(self):
        task, started, shell = await self.stopped_mid_check(hold=True)
        [blocking] = self.gate.open_generation()["blocking"]
        self.assertEqual((blocking["id"], blocking["lane"]), (started["lease"], "tool"))
        with self.assertRaises(GovernanceHeld):
            await self.engine(Shell()).run(task)  # held: nothing runs, the task is unchanged
        self.assertEqual(self.ledger.get(task)["state"], "VERIFYING")
        self.submit("reconcile", started["lease"] + ":" + "c" * 64, 1)
        self.submit("clear", "human_clearance", 1)
        again = Shell()
        row = await self.engine(again).run(task)
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual((shell.commands, again.commands), (["python3 -m unittest -q"], ["python3 -m unittest -q"]))
        self.assertEqual([r["result"] for r in results(self.ledger, task)], ["passed"])
        self.assertEqual(kinds(self.ledger, task).count(acceptance.STARTED), 2)
        self.assertEqual(kinds(self.ledger, task)[-2:], ["verified", "state"])
        self.assertEqual(self.gate.open_generation().get("blocking", []), [])
        print(PASS_LINE)

    async def test_a_check_whose_lease_is_unreviewed_waits_and_is_not_claimed_again(self):
        task, started, _ = await self.stopped_mid_check(hold=False)
        state = State(self.ledger)
        shell = Shell()
        engine = self.engine(shell)
        key = state.schedule(task, time(), workspace=engine.workspace)
        self.assertEqual(await once(state, engine), {"job": key, "outcome": "WAITING_OPERATOR"})
        self.assertEqual(await once(state, engine), {"job": None})
        row = await self.engine(shell).run(task)
        self.assertEqual(row["state"], "VERIFYING")
        self.assertEqual(shell.commands, [])
        waiting = {"name": acceptance.NAME, "operation": started["operation"], "lease": started["lease"],
                   "generation": started["generation"], "status": "unverified"}
        self.assertEqual([e["payload"] for e in self.ledger.events(task) if e["kind"] == AWAITING_REVIEW], [waiting])
        self.assertEqual(awaiting_review(self.ledger.get(task), self.ledger.events(task)), waiting)
        self.assertEqual(status(self.ledger, task)["awaiting_review"], waiting)
        self.submit("reconcile", started["lease"] + ":" + "d" * 64, 1)
        self.assertEqual((await self.engine(shell).run(task))["state"], "COMPLETE")
        self.assertEqual(shell.commands, ["python3 -m unittest -q"])
        self.assertIsNone(awaiting_review(self.ledger.get(task), self.ledger.events(task)))
        self.assertEqual(await once(state, engine), {"job": key, "outcome": "DONE"})


@unittest.skipUnless(os.environ.get("XENTECK_TEST_ROOM"), "needs a test room: sudo bash scripts/test_room.sh up DIR USER")
class RealSolidRoomCheck(unittest.IsolatedAsyncioTestCase):
    """Integration-tested on one machine (a second account behind a real sshd, marked a test room):
    the check follows the seat into the solid room and never runs on the bench (P4, P5)."""

    async def test_the_check_runs_in_the_solid_room_and_never_on_the_bench(self):
        env = os.environ
        uid = int(env["XENTECK_TEST_ROOM_UID"])
        self.assertNotEqual(uid, os.getuid())
        settings = room.RoomSettings(
            host=env["XENTECK_TEST_ROOM_HOST"], port=int(env["XENTECK_TEST_ROOM_PORT"]),
            user=env["XENTECK_TEST_ROOM_USER"], known_hosts=Path(env["XENTECK_TEST_ROOM_KNOWN_HOSTS"]),
            identity=Path(env["XENTECK_TEST_ROOM_IDENTITY"]), test_room=True,
            network=env.get("XENTECK_TEST_ROOM_NETWORK", "open"), workspace="accept-" + os.urandom(4).hex())
        root = Path(self.enterContext(TemporaryDirectory()))
        work = root / "work"
        work.mkdir()
        (work / "notes.txt").write_text("bench file\n")
        ws = Workspace(work)
        shell = SolidShell(room.RoomChannel(settings), seconds=60)
        keep = {spec.name for spec in (shell.spec(), *shell.job_specs())} | ROOM_FILE_TOOLS
        files = SolidFiles(shell.channel).serve(ws.specs())  # as build_runtime serves them (A4)
        ledger = Ledger(root / "seat.sqlite")
        provider = ScriptedProvider({0: (ModelEvent("text", "Done."), ModelEvent("done"))})
        engine = Engine(ledger, ProviderRegistry({"fixture": provider}),
                        Broker([*refuse_outside_room(files, keep), shell.spec(), *shell.job_specs()]),
                        workspace=ws.identity())
        engine.releases.append(shell.release)
        marker = "xt-accept-" + os.urandom(4).hex()
        command = f'test "$(id -u)" = {uid} && printf {marker} > checked.txt'
        passed = ledger.create("check in the room", workspace=ws.identity(),
                               check={"command": command, "files": [{"path": "checked.txt", "text": marker}]})
        row = await engine.run(passed)
        [result] = results(ledger, passed)
        self.assertEqual((row["state"], result["result"], result["by"]), ("COMPLETE", "passed", ["command", "files"]),
                         result)
        self.assertEqual(await shell.channel.get("checked.txt", 100), marker.encode())
        refused = ledger.create("check a file in the room", workspace=ws.identity(),
                                check={"command": "true", "files": [{"path": "notes.txt", "text": "bench file\n"}]})
        row = await engine.run(refused)
        [result] = results(ledger, refused)
        self.assertEqual((row["state"], result["result"], result["command"]["passed"]), ("FAILED", "failed", True))
        self.assertEqual(result["files"], [{"path": "notes.txt", "passed": False,
                                            "reason": "not readable by the seat's file tools: FileNotFoundError"}])
        self.assertEqual(sorted(p.name for p in work.iterdir()), ["notes.txt"])
        self.assertNotIn("verified", kinds(ledger, refused))
        print(SOLID_PASS_LINE)


class AcceptanceCliTests(unittest.TestCase):
    def test_the_command_line_records_the_operators_check_and_refuses_a_command_without_a_shell(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "work").mkdir()
            base = [sys.executable, "-m", "xenteck.cli", "--db", str(root / "tasks.sqlite"),
                    "--workspace", str(root / "work")]

            def cli(*args):
                return subprocess.run(base + list(args), capture_output=True, text=True, timeout=30)

            refused = cli("start", "Fix it", "--queue-only", "--check-command", "make test")
            self.assertEqual(refused.returncode, 2)
            self.assertIn("needs the seat's shell", refused.stderr)
            made = cli("start", "Fix it", "--queue-only", "--check-file", "a.txt",
                       "--check-text", "b.txt", "beta\n")
            self.assertEqual(made.returncode, 0, made.stderr)
            task = json.loads(made.stdout)["id"]
            events = json.loads(cli("events", task).stdout)
            [check] = [e["payload"] for e in events if e["kind"] == acceptance.CHECK]
            self.assertEqual(check, {"files": [{"path": "a.txt"}, {"path": "b.txt", "text": "beta\n"}]})


if __name__ == "__main__":
    unittest.main()
