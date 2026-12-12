"""Drive a second client without giving it Docker or terminal access."""
import asyncio
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_pty_rehearsal import IDENTITY, IMAGE, IMAGE_ID, LIVE, inspection_doc
from xenteck.pty_handoff import Continuation, WINDOW, submit
from xenteck.pty_rehearsal import _SOCKET, _exchange, _rehearse
from xenteck.sandbox import SandboxUnavailable

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {"status": "isolated_bash_pty_handoff_fixture", "operator_shell_enabled": False,
            "outcome": "state_preserved", "input_records": 2, "container_removed": True,
            "continuation_consumed": True}
SUBMITTED = {"submitted": True, "outcome_confirmed": False, "operator_shell_enabled": False}


def command(*values):
    return [sys.executable, "-B", "-m", "xenteck.pty_rehearsal", *values]


def environment(**extras):
    return dict(os.environ, PYTHONPATH=str(ROOT / "src"), **extras)


class LocalMailbox(unittest.IsolatedAsyncioTestCase):
    async def test_later_cli_has_no_docker_and_can_submit_once(self):
        async def cli(*values):
            result = await asyncio.create_subprocess_exec(*command(*values), env=environment(PATH=""),
                                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            out, err = await asyncio.wait_for(result.communicate(), 8)
            return result.returncode, out, err

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mailbox"
            owner = Continuation(path)
            loop = asyncio.get_running_loop()
            event = loop.create_future()
            waiting = asyncio.create_task(owner.wait(event.set_result))
            try:
                request = await asyncio.wait_for(event, 2)
                self.assertFalse(waiting.done())
                pin = request["continuation_sha256"]
                bad = await cli("--continue-turn", str(path), "--expect", "0" * 64)
                self.assertEqual(bad[:2], (2, b""))
                self.assertFalse((path / "continue.json").exists())
                args = ("--continue-turn", str(path), "--expect", pin)
                replies = await asyncio.gather(cli(*args), cli(*args))
                self.assertEqual(sorted(r[0] for r in replies), [0, 2])
                self.assertEqual(json.loads(next(r[1] for r in replies if r[0] == 0)), SUBMITTED)
                await asyncio.wait_for(waiting, 2)
                stale = await cli(*args)
                self.assertEqual(stale[:2], (2, b""))
                with self.assertRaisesRegex(ValueError, "once"):
                    await owner.wait(lambda _: self.fail("published a second ticket"))
            finally:
                waiting.cancel()
                await asyncio.gather(waiting, return_exceptions=True)

    async def test_expired_owner_and_replaced_or_copied_ticket_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mailbox"
            clone = path.with_name("copied")
            clone.mkdir(mode=0o700)
            owner = Continuation(path)
            now = 200 * 10**9

            def clock():
                return now

            def announced(request):
                nonlocal now
                pin = request["continuation_sha256"]
                shutil.copyfile(path / "waiting.json", clone / "waiting.json")
                (clone / "waiting.json").chmod(0o600)
                with self.assertRaisesRegex(ValueError, "window or pin"):
                    submit(clone, pin, clock=clock)
                alias = path.with_name("alias")
                alias.symlink_to(path, target_is_directory=True)
                with self.assertRaises(OSError):
                    submit(alias, pin, clock=clock)
                now += WINDOW * 10**9
                with self.assertRaisesRegex(ValueError, "window or pin"):
                    submit(path, pin, clock=clock)

            with self.assertRaisesRegex(SandboxUnavailable, "deadline"):
                await owner.wait(announced, clock=clock)
            self.assertFalse((path / "continue.json").exists())

    async def test_owner_rechecks_isolation_after_later_client_and_cleans_on_drift(self):
        for drift in (False, True):
            with self.subTest(drift=drift), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "handoff"
                handoff = Continuation(path)
                calls, sent = [], []
                box = {}

                async def docker(args, _limit):
                    op, *rest = args
                    calls.append(op)
                    if op == "create":
                        box["name"] = rest[rest.index("--name") + 1]
                        box["state"] = "created"
                        return 0, IDENTITY.encode()
                    if op == "inspect":
                        doc = inspection_doc()
                        doc["Name"] = "/" + box["name"]
                        state = box["state"]
                        doc["State"] = {"Status": state, "Running": state == "running", "ExitCode": 0}
                        if drift and calls.count("inspect") == 3:
                            doc["HostConfig"]["NetworkMode"] = "bridge"
                        return 0, json.dumps([doc]).encode()
                    if op == "rm":
                        self.assertEqual(rest, ["--force", IDENTITY])
                    if op == "ps":
                        self.assertTrue(rest[-1] in {f"id={IDENTITY}", f"name=^/{box['name']}$"})
                    return 0, b""

                class Terminal:
                    async def send(self, value):
                        sent.append(value)

                    async def line(self):
                        return ["READY 7", "FIRST 7 FIRST", "DONE 7 FIRST SECOND"][len(sent)]

                    async def finish(self):
                        box["state"] = "exited"

                async def attached(_base, identity, scenario, callback, *, prefix, fence=None):
                    self.assertEqual(identity, IDENTITY)
                    box["state"] = "running"
                    return await _exchange(Terminal(), scenario, "FIRST", "SECOND", callback)

                def announce(request):
                    self.assertEqual(sent, [b"FIRST\n"])
                    self.assertEqual(submit(path, request["continuation_sha256"]), SUBMITTED)

                with (patch("xenteck.pty_rehearsal.socket_identity", return_value="owned"),
                      patch("xenteck.pty_rehearsal.ProjectTests.docker", side_effect=docker),
                      patch("xenteck.pty_rehearsal._attached", side_effect=attached)):
                    action = _rehearse([], _SOCKET, "owned", IMAGE, IMAGE_ID, "two_turns",
                                       handoff=handoff, announce=announce)
                    if drift:
                        with self.assertRaisesRegex(SandboxUnavailable, "isolation"):
                            await action
                        self.assertEqual(sent, [b"FIRST\n"])
                    else:
                        self.assertEqual(await action, {key: EXPECTED[key] for key in
                                         ("outcome", "input_records", "container_removed", "continuation_consumed")})
                        self.assertEqual(sent, [b"FIRST\n", b"SECOND\n"])
                self.assertEqual(calls[-3:], ["rm", "ps", "ps"])

    async def test_distinct_inputs_and_combination_are_refused_without_backend(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "mailbox")
            for args in (("--continue-turn", path), ("--image", IMAGE, "--expect", "a" * 64),
                         ("--image", IMAGE, "--handoff-directory", path, "--background-jobs"),
                         ("--continue-turn", path, "--expect", "a" * 64, "--command", "ignored")):
                with self.subTest(args=args):
                    result = subprocess.run(command(*args), env=environment(PATH=""),
                                            capture_output=True, timeout=8, text=True)
                    self.assertEqual((result.returncode, result.stdout), (2, ""))
                    self.assertNotIn("Local Docker is required", result.stderr)


@unittest.skipUnless(LIVE, "requires pinned Docker/Bash fixture")
class DockerHandoff(unittest.TestCase):
    def test_real_owner_verifies_same_bash_after_cli_continuation_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mailbox"
            with subprocess.Popen(command("--image", LIVE, "--handoff-directory", str(path)),
                                  env=environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True) as owner:
                try:
                    with selectors.DefaultSelector() as wait:
                        wait.register(owner.stdout, selectors.EVENT_READ)
                        self.assertTrue(wait.select(20), "owner did not publish a bounded readiness record")
                    ready = json.loads(owner.stdout.readline())
                    self.assertEqual(ready["phase"], "waiting_for_fixture_continuation")
                    self.assertIsNone(owner.poll())
                    client = subprocess.run(command("--continue-turn", str(path), "--expect",
                                                    ready["continuation_sha256"]), env=environment(PATH=""),
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual(client.returncode, 0, client.stderr)
                    self.assertEqual(json.loads(client.stdout), SUBMITTED)
                    out, err = owner.communicate(timeout=25)
                    self.assertEqual(owner.returncode, 0, err)
                    self.assertEqual(json.loads(out), EXPECTED)
                finally:
                    # Let the verified owner's deadline/cleanup finish rather than killing Docker mid-cleanup.
                    if owner.poll() is None:
                        owner.communicate(timeout=50)
            print("Real isolated Bash PTY paused for one later local client, retained the same Bash, and verified cleanup")
