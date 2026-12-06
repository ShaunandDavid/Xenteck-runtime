"""OpenSSH interoperability against a fixed disposable AsyncSSH loopback peer."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from xenteck import ssh_rehearsal as fixture


class SSHRehearsalContract(unittest.TestCase):
    def test_ssh_options_are_closed_and_never_select_user_config_or_remote_targets(self):
        root = Path("/private/test-ssh")
        for case in fixture._CASES:
            args = fixture._ssh_args(case, 40012, root)
            self.assertEqual(args[:6], ["/usr/bin/ssh", "-F", "/dev/null", "-T", "-p", "40012"])
            for flag in ("StrictHostKeyChecking=yes", "IdentityAgent=none", "IdentitiesOnly=yes",
                         "UpdateHostKeys=no", "ProxyCommand=none", "ControlMaster=no"):
                self.assertIn(flag, args)
            self.assertIn("xenteck-fixture@127.0.0.1", args)
        rejects = [("arbitrary-command", 40012), ("status", 0), ("status", "40012")]
        for case, port in rejects:
            with self.assertRaises(ValueError):
                fixture._ssh_args(case, port, root)

    def test_cli_refuses_an_external_target_and_raw_diagnostics_are_not_success(self):
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "ssh-rehearsal",
                                 "--host", "192.0.2.1"], timeout=8, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertFalse(fixture._check("forward", (255, b"", b"connection refused")))
        self.assertFalse(fixture._check("wrong_host", (255, b"", b"Permission denied")))
        self.assertFalse(fixture._check("status", (0, fixture.RESPONSE + b"extra\n", b"")))


@unittest.skipUnless(os.environ.get("XENTECK_SSH_LOOPBACK_TEST") == "1",
                     "requires opt-in real loopback SSH test")
class RealSSHRehearsal(unittest.IsolatedAsyncioTestCase):
    def check_dependencies(self):
        self.assertTrue(fixture.SSH.is_file(), "system OpenSSH required for live fixture")
        self.assertIsNotNone(importlib.util.find_spec("asyncssh"), "lock and install test-ssh extra")

    async def test_real_cli_accepts_only_pinned_status_and_removes_listener_and_keys(self):
        self.check_dependencies()
        child = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "xenteck.cli", "ssh-rehearsal",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        async with asyncio.timeout(20):
            out, err = await child.communicate()
        self.assertEqual(child.returncode, 0, err.decode())
        self.assertEqual(json.loads(out), {
            "status": "ssh_loopback_fixture", "authenticated_status": True,
            "wrong_host_refused": True, "wrong_client_refused": True, "other_command_refused": True,
            "interactive_shell_refused": True, "forward_refused": True,
            "listener_removed": True, "fixture_keys_removed": True, "live_remote_enabled": False,
        })
        self.assertNotIn(b"PRIVATE KEY", out + err)
        print("Real OpenSSH accepted only pinned fixture status, rejected wrong keys and forwarding, and cleaned up")

    async def test_interrupted_fixture_still_closes_real_listener_and_removes_keys(self):
        self.check_dependencies()
        observed = []

        async def stop(case, port, directory):
            observed.append((port, directory))
            self.assertTrue((directory / "client").exists())
            raise TimeoutError("synthetic interruption")

        with patch.object(fixture, "_client", new=stop):
            with self.assertRaisesRegex(TimeoutError, "synthetic interruption"):
                await fixture.qualify()
        (port, directory), = observed
        self.assertFalse(directory.exists())
        with self.assertRaises(ConnectionRefusedError):
            await asyncio.wait_for(asyncio.open_connection(fixture.HOST, port), timeout=2)
