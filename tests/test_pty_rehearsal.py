"""Verify the fixed PTY protocol and, when enabled, the real Docker lifecycle."""
import asyncio
from copy import deepcopy
import json
import os
import pty
import shutil
import subprocess
import sys
import tty
import unittest

from xenteck.pty_rehearsal import (
    _CMD, _ENV, _MEMORY, _Terminal, _create, _exchange, _verified,
)
from xenteck.sandbox import SandboxUnavailable

NAME = "xenteck-pty-" + "1" * 32
IMAGE = "python@sha256:" + "2" * 64
IDENTITY = "3" * 64
IMAGE_ID = "sha256:" + "4" * 64
LIVE = os.getenv("XENTECK_TEST_SANDBOX_IMAGE")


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
        observed = {"Id": IDENTITY, "Name": "/" + NAME, "Image": IMAGE_ID, "Mounts": [],
                    "State": {"Status": "created"}, "Config": {"Tty": True, "OpenStdin": True, "StdinOnce": True,
                    "Env": [f"{key}={val}" for key, val in _ENV.items()],
                    "WorkingDir": "/", "User": "65534:65534", "Entrypoint": ["/bin/bash"], "Cmd": _CMD,
                    "Labels": {"org.xenteck.purpose": "terminal-pty-fixture"}},
                    "HostConfig": {"NetworkMode": "none", "IpcMode": "none", "ReadonlyRootfs": True,
                    "Privileged": False, "CapDrop":["ALL"], "SecurityOpt":["no-new-privileges"],
                    "PidsLimit":32, "NanoCpus":500_000_000, "Memory":_MEMORY, "MemorySwap":_MEMORY,
                    "LogConfig":{"Type":"none"}, "PidMode":""}}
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


@unittest.skipUnless(LIVE, "requires real pinned Docker and Bash")
class DockerPTY(unittest.TestCase):
    def test_real_pinned_docker_observes_state_denials_and_verified_cleanup(self):
        self.assertTrue(shutil.which("docker"), "Docker fixture was enabled but the CLI is unavailable")
        result = subprocess.run([sys.executable, "-m", "xenteck.pty_rehearsal", "--image", LIVE],
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "status":"isolated_bash_pty_fixture", "operator_shell_enabled":False,
            "cases":{
                "two_turns":{"outcome":"state_preserved","input_records":2,"container_removed":True},
                "eof":{"outcome":"eof","input_records":1,"container_removed":True},
                "invalid":{"outcome":"invalid_refused","input_records":2,"container_removed":True},
                "deadline":{"outcome":"deadline","input_records":1,"container_removed":True},
            },
        })
        print("Real isolated Bash PTY preserved two inputs in one process and removed all four fixture containers")
