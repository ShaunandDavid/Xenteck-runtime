"""Verify the fixed PTY protocol and, when enabled, the real Docker lifecycle."""
import asyncio
from copy import deepcopy
import json
import os
import pty
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tty
import unittest
from unittest.mock import AsyncMock, patch

from xenteck.pty_rehearsal import (
    _BACKGROUND_CMD, _BINDING, _CMD, _ENV, _MEMORY, _Terminal, _background_exchange, _create, _exchange,
    _verified, observe_session,
)
from xenteck.sandbox import SandboxUnavailable

NAME = "xenteck-pty-" + "1" * 32
IMAGE = "python@sha256:" + "2" * 64
IDENTITY = "3" * 64
IMAGE_ID = "sha256:" + "4" * 64
LIVE = os.getenv("XENTECK_TEST_SANDBOX_IMAGE")


def inspection_doc():
    return {"Id": IDENTITY, "Name": "/" + NAME, "Image": IMAGE_ID, "Mounts": [],
                    "State": {"Status": "created"}, "Config": {"Tty": True, "OpenStdin": True, "StdinOnce": True,
                    "Env": [f"{key}={val}" for key, val in _ENV.items()],
                    "WorkingDir": "/", "User": "65534:65534", "Entrypoint": ["/bin/bash"], "Cmd": _CMD,
                    "Labels": {"org.xenteck.purpose": "terminal-pty-fixture"}},
                    "HostConfig": {"NetworkMode": "none", "IpcMode": "none", "ReadonlyRootfs": True,
                    "Privileged": False, "CapDrop":["ALL"], "SecurityOpt":["no-new-privileges"],
                    "PidsLimit":32, "NanoCpus":500_000_000, "Memory":_MEMORY, "MemorySwap":_MEMORY,
                    "LogConfig":{"Type":"none"}, "PidMode":""}}

class PTYContract(unittest.TestCase):
    def test_create_uses_only_the_fixed_preloaded_no_mount_profile(self):
        args = _create(["/usr/bin/docker"], NAME, IMAGE)
        self.assertEqual(args[-5:], [IMAGE, *_CMD])
        for value in ("--pull=never", "--interactive", "--tty", "--network=none", "--ipc=none",
                      "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                      "--user=65534:65534", "--memory=128m", "--memory-swap=128m"):
            self.assertIn(value, args)
        self.assertFalse(any(x.startswith(("--mount", "--volume", "--privileged", "--publish")) for x in args))
        for bad in ("python:latest", "busybox@sha256:" + "0" * 64, "python@sha256:XYZ"):
            with self.assertRaises(ValueError):
                _create([], NAME, bad)
        with self.assertRaises(ValueError):
            _create([], "someone-elses-container", IMAGE)
        result = subprocess.run([sys.executable, "-m", "xenteck.pty_rehearsal",
                                 "--image", IMAGE, "--command", "echo refusal"],
                                capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized arguments", result.stderr)

    def test_inspection_rejects_mount_privilege_and_pin_drift(self):
        observed = inspection_doc()
        _verified(observed, IDENTITY, NAME, IMAGE_ID)
        for area, field, value in (
                (None, "Mounts", [{"Source":"/tmp"}]), (None, "Image", IMAGE),
                ("Config", "Env", observed["Config"]["Env"] + ["PRIVATE_TOKEN=fixture"]),
                ("Config", "Tty", False), ("Config", "Cmd", ["-c", "exit 0"]),
                ("HostConfig", "NetworkMode", "bridge"), ("HostConfig", "Privileged", True),
                ("HostConfig", "CapDrop", []), ("HostConfig", "MemorySwap", -1),
                ("State", "Status", "running")):
            with self.subTest(field=field):
                changed = deepcopy(observed)
                (changed if area is None else changed[area])[field] = value
                with self.assertRaises(SandboxUnavailable):
                    _verified(changed, IDENTITY, NAME, IMAGE_ID)


class PTYFlow(unittest.IsolatedAsyncioTestCase):
    async def test_real_local_pseudoterminal_frames_output_and_rejects_controls_without_shell(self):
        master, slave = pty.openpty()
        try:
            tty.setraw(slave)
            os.set_blocking(master, False)
            terminal = _Terminal(master)
            os.write(slave, b"READY 1\r\n\r\nNEXT\r\n")
            self.assertEqual(await asyncio.wait_for(terminal.line(), 1), "READY 1")
            self.assertEqual(await asyncio.wait_for(terminal.line(), 1), "NEXT")
            await asyncio.wait_for(terminal.send(b"Z2\n"), 1)
            self.assertEqual(os.read(slave, 100), b"Z2\n")
            with self.assertRaises(ValueError):
                await terminal.send(b"not allowed\n")
            os.write(slave, b"\x1b[2J\r\n")
            with self.assertRaisesRegex(SandboxUnavailable, "unsupported"):
                await asyncio.wait_for(terminal.line(), 1)
        finally:
            os.close(master)
            os.close(slave)

    async def test_output_limits_and_trailing_data_fail_closed(self):
        master, slave = pty.openpty()
        try:
            tty.setraw(slave)
            os.set_blocking(master, False)
            terminal = _Terminal(master)
            terminal.received = 4096
            os.write(slave, b"one more byte")
            with self.assertRaisesRegex(SandboxUnavailable, "byte budget"):
                await asyncio.wait_for(terminal.line(), 1)
            os.write(slave, b"unexpected")
            os.close(slave)
            slave = None
            terminal = _Terminal(master)
            with self.assertRaisesRegex(SandboxUnavailable, "trailing"):
                await asyncio.wait_for(terminal.finish(), 1)
        finally:
            os.close(master)
            if slave is not None:
                os.close(slave)

    async def test_exchanges_wait_for_receipts_and_reject_changed_process(self):
        class Connection:
            def __init__(inner, pid):
                inner.pid = pid
                inner.written = []
                inner.reads = 0

            async def line(inner):
                inner.reads += 1
                expected_inputs = [[], [b"A\n"], [b"A\n", b"B\n"]][inner.reads - 1]
                self.assertEqual(inner.written, expected_inputs)
                return ["READY 7", f"FIRST {inner.pid} A", "DONE 7 A B"][inner.reads - 1]

            async def send(inner, data):
                inner.written.append(data)

            async def finish(inner):
                self.assertEqual(inner.reads, 3)

        self.assertEqual(await _exchange(Connection(7), "two_turns", "A", "B"),
                         {"outcome":"state_preserved", "input_records":2})
        with self.assertRaisesRegex(SandboxUnavailable, "same Bash"):
            await _exchange(Connection(8), "two_turns", "A", "B")


class PTYObserver(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.directory = Path(private.name)
        self.binding = dict(name=NAME, container_id=IDENTITY, image_id=IMAGE_ID, endpoint_sha256="5" * 64)
        self.write_binding()

    def write_binding(self):
        path = self.directory / _BINDING
        path.write_text(json.dumps(self.binding))
        path.chmod(0o600)

    async def observe_with(self, *replies, endpoint=None):
        with (patch("xenteck.pty_rehearsal.socket_identity", return_value=endpoint or "5" * 64),
              patch("xenteck.pty_rehearsal.ProjectTests.docker",
                    new_callable=AsyncMock, side_effect=replies) as docker):
            answer = await observe_session(self.directory, "/usr/bin/docker")
            return answer, [c.args[0][4:] for c in docker.await_args_list]

    async def test_exact_identity_and_policy_report_only_approved_state_words(self):
        for state in ("created", "running", "exited", "paused"):
            doc = inspection_doc()
            doc["State"]["Status"] = state
            actual, calls = await self.observe_with((0, json.dumps([doc]).encode()))
            self.assertEqual(state if state != "paused" else "unknown", actual)
            self.assertEqual(calls, [["inspect", "--type=container", IDENTITY]])
        for change in ({"Id": "0" * 64}, {"Name": "/replacement"}, {"Image": "sha256:" + "f" * 64},
                       {"Mounts": [{"Source": "/should-not-be-visible"}]}):
            actual, _ = await self.observe_with((0, json.dumps([inspection_doc() | change]).encode()))
            self.assertEqual("unknown", actual)

    async def test_not_listed_is_distinct_from_stale_backend_or_same_name_replacement(self):
        absent, calls = await self.observe_with((1, b""), (0, b""), (0, b""))
        self.assertEqual("not_listed", absent)
        self.assertEqual(calls[1:], [
            ["ps", "--all", "--no-trunc", "--format={{.ID}}", "--filter", subject]
            for subject in (f"id={IDENTITY}", f"name=^/{NAME}$")
        ])
        self.assertEqual(("unknown", []), await self.observe_with(endpoint="6" * 64))
        self.assertEqual("unknown", (await self.observe_with((1, b""), (1, b"")))[0])
        self.assertEqual("unknown", (await self.observe_with((1, b""), (0, IDENTITY.encode())))[0])
        self.assertEqual("unknown", (await self.observe_with((1, b""), (0, b""), (0, b"6" * 64)))[0])
        self.assertEqual("unknown", (await self.observe_with((0, b"not-json")))[0])

    async def test_public_linked_or_unpinned_bindings_never_query_daemon(self):
        path = self.directory / _BINDING
        with patch("xenteck.pty_rehearsal.ProjectTests.docker", new_callable=AsyncMock) as docker:
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                await observe_session(self.directory, "/usr/bin/docker")
            third_party = self.directory / "other.json"
            path.rename(third_party)
            path.symlink_to(third_party)
            with self.assertRaises(OSError):
                await observe_session(self.directory, "/usr/bin/docker")
            path.unlink()
            self.binding["container_id"] = "other-container"
            self.write_binding()
            with self.assertRaisesRegex(ValueError, "invalid private PTY"):
                await observe_session(self.directory, "/usr/bin/docker")
            docker.assert_not_awaited()


@unittest.skipUnless(LIVE, "requires real pinned Docker and Bash")
class DockerPTY(unittest.TestCase):
    def test_real_pinned_docker_observes_state_denials_and_verified_cleanup(self):
        self.assertTrue(shutil.which("docker"), "Docker fixture was enabled but the CLI is unavailable")
        with tempfile.TemporaryDirectory() as private:
            directory = str(Path(private) / "lifecycle")
            result = subprocess.run([
                sys.executable, "-m", "xenteck.pty_rehearsal", "--image", LIVE, "--evidence-directory", directory,
            ], capture_output=True, text=True, timeout=90)
            if result.returncode == 0:
                reopened = subprocess.run([
                    sys.executable, "-m", "xenteck.pty_rehearsal", "--read-evidence", directory,
                ], capture_output=True, text=True, timeout=8)
                self.assertEqual(reopened.returncode, 0, reopened.stderr)
                self.assertEqual(json.loads(reopened.stdout), {
                    "state": "verified", "historical_only": True, "outcome": "state_preserved",
                    "observations": ["created", "running", "exited", "not_listed"],
                })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "status":"isolated_bash_pty_fixture", "operator_shell_enabled":False,
            "cases":{
                "two_turns":{"outcome":"state_preserved","input_records":2,"container_removed":True,
                             "separate_client_states":["created", "running", "exited", "not_listed"]},
                "eof":{"outcome":"eof","input_records":1,"container_removed":True},
                "invalid":{"outcome":"invalid_refused","input_records":2,"container_removed":True},
                "deadline":{"outcome":"deadline","input_records":1,"container_removed":True},
            },
        })
        print("Real isolated Bash PTY preserved two inputs in one process and removed all four fixture containers")
        print("Independent PTY observer verified created, running, exited and not listed without process control")
        print("Independent process reopened the private two-turn PTY lifecycle evidence after cleanup")


class BackgroundPTYFlow(unittest.IsolatedAsyncioTestCase):
    NONCE = "A0A0A0A0A0"
    CHALLENGE = "B1B1B1B1B1"

    def connection(self, final, *, changes=None):
        # Each awaited record is bound to exactly the prior owner input.
        planned = [(None, "READY 7"), (self.NONCE, f"BACKGROUND 7 8 {self.NONCE}"),
                   (self.CHALLENGE, f"FOREGROUND 7 8 {self.NONCE} {self.CHALLENGE}"), final]
        if changes:
            for index, line in changes.items():
                planned[index] = (planned[index][0], line)
        check = self

        class Connection:
            def __init__(self):
                self.previous, self.reads, self.finished = None, 0, False

            async def line(self):
                expect, response = planned[self.reads]
                check.assertEqual(self.previous, expect)
                self.reads += 1
                return response

            async def send(self, data):
                self.previous = data.decode("ascii").removesuffix("\n")

            async def finish(self):
                check.assertEqual(self.reads, len(planned))
                self.finished = True

        return Connection()

    async def test_closed_background_protocol_completes_cancels_or_refuses(self):
        for case, action, outcome, child_code, shell_code in (
            ("background_wait", "WAIT", "completed", 0, 0),
            ("background_cancel", "CANCEL", "cooperatively_cancelled", 23, 0),
            ("background_refused", "OTHER", "invalid_refused", 23, 21),
        ):
            with self.subTest(case=case):
                last = (f"REFUSED 7 8 {self.NONCE} 23" if shell_code
                        else f"REAPED 7 8 {self.NONCE} {action} {child_code}")
                conn = self.connection((action, last))
                report = await _background_exchange(conn, case, self.NONCE, self.CHALLENGE)
                self.assertTrue(conn.finished)
                self.assertEqual(report, {"outcome": outcome, "foreground_while_child_active": True,
                                          "child_exit_code": child_code, "child_reaped": True,
                                          "pty_exit_code": shell_code})

    async def test_crossed_sessions_changed_child_or_missing_reap_are_refused(self):
        last = ("WAIT", f"REAPED 7 8 {self.NONCE} WAIT 0")
        for changes, expected in (
            ({1: f"BACKGROUND 7 7 {self.NONCE}"}, "child handshake"),
            ({1: f"BACKGROUND 7 8 {self.CHALLENGE}"}, "child handshake"),
            ({2: f"FOREGROUND 9 8 {self.NONCE} {self.CHALLENGE}"}, "exact child"),
            ({2: f"FOREGROUND 7 9 {self.NONCE} {self.CHALLENGE}"}, "exact child"),
            ({3: f"REAPED 7 8 {self.NONCE} WAIT 23"}, "owner reaping"),
            ({3: f"REAPED 7 8 {self.NONCE} CANCEL 0"}, "owner reaping"),
        ):
            with self.subTest(changes=changes):
                conn = self.connection(last, changes=changes)
                with self.assertRaisesRegex(SandboxUnavailable, expected):
                    await _background_exchange(conn, "background_wait", self.NONCE, self.CHALLENGE)
                self.assertFalse(conn.finished)
        dup = self.connection(last)
        with self.assertRaises(ValueError):
            await _background_exchange(dup, "background_wait", self.NONCE, self.NONCE)
        self.assertEqual(dup.reads, 0)

    async def test_closed_launch_adds_no_mount_or_process_control_authority(self):
        self.assertEqual(_create([], NAME, IMAGE, background=True)[:-4],
                         _create([], NAME, IMAGE)[:-4])
        doc = inspection_doc()
        doc["Config"]["Cmd"] = _BACKGROUND_CMD
        _verified(doc, IDENTITY, NAME, IMAGE_ID, background=True)
        with self.assertRaises(SandboxUnavailable):
            _verified(doc, IDENTITY, NAME, IMAGE_ID)
        doc["HostConfig"]["PidMode"] = "host"
        with self.assertRaises(SandboxUnavailable):
            _verified(doc, IDENTITY, NAME, IMAGE_ID, background=True)

    async def test_background_mode_does_not_bind_to_saved_lifecycle_or_other_socket(self):
        from xenteck.pty_rehearsal import qualify
        with patch("xenteck.pty_rehearsal.socket_identity") as peek:
            for kwargs in ({"observe_lifecycle": True}, {"evidence_directory": "/should-not-write"},
                           {"socket": "/not/the/standard/docker.sock"}):
                with self.assertRaises(ValueError):
                    await qualify(IMAGE, "/usr/bin/docker", background_jobs=True, **kwargs)
            peek.assert_not_called()


@unittest.skipUnless(LIVE, "requires real pinned Docker and Bash")
class DockerBackgroundPTY(unittest.TestCase):
    def test_real_owner_session_runs_while_child_is_active_and_reaps_exact_worker(self):
        self.assertTrue(shutil.which("docker"))
        result = subprocess.run([sys.executable, "-m", "xenteck.pty_rehearsal", "--image", LIVE,
                                 "--background-jobs"], capture_output=True, text=True, timeout=65)
        self.assertEqual(result.returncode, 0, result.stderr)
        shared = {"foreground_while_child_active": True, "child_reaped": True, "container_removed": True}
        self.assertEqual(json.loads(result.stdout), {
            "status": "isolated_bash_background_fixture", "operator_shell_enabled": False,
            "cases": {
                "background_wait": shared | {"outcome": "completed", "child_exit_code": 0, "pty_exit_code": 0},
                "background_cancel": shared | {"outcome": "cooperatively_cancelled", "child_exit_code": 23,
                                               "pty_exit_code": 0},
                "background_refused": shared | {"outcome": "invalid_refused", "child_exit_code": 23,
                                                "pty_exit_code": 21},
            },
        })
        print("Real isolated Bash PTY responded with a child active, then waited, cancelled and refused with exact reaping")
