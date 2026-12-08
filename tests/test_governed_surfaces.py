"""Standalone actuator admission and isolated hold control evidence."""
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck import bash_job, docker_batch, governed_surface
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.workspace import Workspace


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra required")
class GovernedSurfaces(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        store = self.root / "control"
        store.mkdir(mode=0o700)
        self.system = uuid4().hex
        self.keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in self.keys]
        self.gate = HoldCoordinator.initialize(store / "hold.sqlite", self.system, *public)
        self.config = store / "launch.json"
        self.config.touch(mode=0o600)
        self.config.write_text(json.dumps({"system": self.system, "store": str(self.gate.path),
                                          "governance_key": public[0].hex(), "human_key": public[1].hex()}))

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", *args], env=env,
                              capture_output=True, timeout=10, text=True)

    def control(self, *args):
        return self.cli("governance-control", "--config", str(self.config), *args)

    def signed(self, action, detail, key):
        current = self.gate.open_generation()["generation"]
        command = ControlCommand(self.system, current, action, detail, uuid4().hex, int(time()) + 45)
        return command, self.keys[key].sign(command.signable())

    def envelope(self, action, detail, key):
        command, signature = self.signed(action, detail, key)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command), "signature": signature.hex()}))
        return str(path)

    def hold(self):
        self.gate.submit(*self.signed("trigger", "required_unanimity_failed", 0))

    def test_control_channel_keeps_notifications_and_signed_clearance_available(self):
        trigger = self.control("submit", self.envelope("trigger", "threshold_reached", 0))
        self.assertEqual((trigger.returncode, json.loads(trigger.stdout)["generation"]), (0, 1))
        before = self.control("notifications")
        self.assertEqual(json.loads(before.stdout)["notifications"][0]["cause"], "threshold_reached")
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 0)).returncode, 2)
        self.assertEqual(self.gate.open_generation()["cause"], "threshold_reached")
        approved = self.envelope("clear", "human_clearance", 1)
        self.assertEqual(self.control("submit", approved).returncode, 0)
        self.assertEqual(self.control("submit", approved).returncode, 2)
        self.assertEqual(json.loads(self.control("notifications").stdout), json.loads(before.stdout))
        self.assertEqual(json.loads(self.control("notifications", "--after-generation", "1").stdout),
                         {"notifications": []})
        self.assertEqual(self.gate.admit(), 2)
        print("Independent local control read retained notices during hold and accepted only signed clearance")

    def test_inherited_hold_fences_terminal_connector_and_project_cli_without_backend(self):
        self.hold()
        env = dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config))
        for name, ext in (("bash-job", "sh"), ("powershell-job", "ps1")):
            with self.subTest(command=name):
                prefix = (name, "--workspace", str(self.workspace))
                (self.workspace / f"job.{ext}").write_text("echo ready\n")
                preview = self.cli(*prefix, "preview", "--script", f"job.{ext}", env=env)
                self.assertEqual(preview.returncode, 0, preview.stderr)
                pin = json.loads(preview.stdout)["run_sha256"]
                refused = self.cli(*prefix, "--governance-generation", "0", "run", "--script", f"job.{ext}",
                                   "--approve", pin, env=env)
                self.assertEqual((refused.returncode, refused.stdout), (2, ""))
                self.assertIn("execution is held", refused.stderr)
        store = self.root / "connectors"
        store.mkdir(mode=0o700)
        prefix = ("connectors", "--store", str(store))
        self.assertEqual(self.cli(*prefix, "enroll", "fixture", "fixture-search", env=env).returncode, 0)
        self.assertEqual(self.cli(*prefix, "status", "fixture", env=env).returncode, 0)
        refused = self.cli(*prefix, "search", "fixture", "python", env=env)
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))
        self.assertIn("execution is held", refused.stderr)
        refused = self.cli("project-tests", "--workspace", str(self.workspace), "--image", "python@sha256:" + "a" * 64,
                           "--docker", "/not-a-docker-backend", "--governance-generation", "0", "--approve", "a" * 64,
                           "--", "tests/test_fixture.py", env=env)
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))
        self.assertIn("execution is held", refused.stderr)
        other = self.cli(*prefix, "--governance-config", str(self.config) + ".other", "search", "fixture", "python", env=env)
        self.assertIn("cannot replace", other.stderr)

    async def test_old_terminal_review_generation_stays_invalid_after_clearance(self):
        self.hold()
        self.gate.submit(*self.signed("clear", "human_clearance", 1))
        observed = []

        async def invoke(fence):
            observed.append(fence)
            return True

        for generation in (None, 0):
            with self.assertRaises(GovernanceHeld):
                await governed_surface.run(self.gate, "terminal", invoke, generation=generation)
        self.assertEqual(observed, [])
        self.assertTrue(await governed_surface.run(self.gate, "terminal", invoke, generation=2))

    async def test_unconfirmed_create_does_not_turn_empty_readback_into_proven_cleanup(self):
        entered = asyncio.Event()
        script = "echo ready\n"
        (self.workspace / "job.sh").write_text(script)
        workspace = Workspace(self.workspace)
        approved, _ = await bash_job._review(workspace, "job.sh", [], 15)
        calls = []

        async def daemon(args, limit):
            operation = args[4]
            calls.append(operation)
            if operation == "image":
                return 0, json.dumps([{"Id": bash_job._AMD64, "Architecture": "amd64", "Os": "linux",
                                       "RepoDigests": ["python@" + bash_job._BASE],
                                       "RootFS": {"Type": "layers", "Layers": list(bash_job._LAYERS)}}]).encode()
            if operation == "create":
                entered.set()
                await asyncio.sleep(30)
            if operation in {"rm", "ps"}:
                return 0, b""
            self.fail(f"unexpected daemon call {operation}")

        async def runner(fence):
            return await bash_job.run(workspace, "job.sh", [], 15, approved["run_sha256"], fence=fence)

        with (patch.object(docker_batch, "socket_identity", return_value="bound-socket"),
              patch.object(docker_batch.ProjectTests, "docker", side_effect=daemon)):
            task = asyncio.create_task(governed_surface.run(self.gate, "terminal", runner, generation=0))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                self.hold()
                with self.assertRaises(GovernanceHeld):
                    await asyncio.wait_for(task, 5)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(calls, ["image", "create", "rm", "ps"])
        [lease] = self.gate.open_generation()["blocking"]
        self.assertEqual((lease["lane"], lease["status"]), ("terminal", "unverified"))
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)

    @unittest.skipUnless(os.environ.get("XENTECK_GOVERNED_BASH_DOCKER") == "1", "requires native Docker")
    async def test_real_bash_stops_and_exact_container_is_absent_under_hold(self):
        (self.workspace / "job.sh").write_text("printf 'governed-ready\\n'\nsleep 35\n")
        workspace = Workspace(self.workspace)
        selected, _ = await bash_job._review(workspace, "job.sh", [], 15)
        argv = [sys.executable, "-m", "xenteck.cli", "bash-job", "--workspace", str(workspace.root),
                "--governance-config", str(self.config), "--governance-generation", "0", "run",
                "--script", "job.sh", "--approve", selected["run_sha256"], "--stream"]
        process = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.PIPE)
        docker = ["/usr/bin/docker", "--host=unix:///var/run/docker.sock"]
        container = None
        try:
            line = await asyncio.wait_for(process.stdout.readline(), 12)
            self.assertIn("governed-ready", json.loads(line)["text"])
            running = subprocess.check_output(docker + ["ps", "--no-trunc", "--quiet",
                                                        "--filter", "label=" + bash_job._LABEL + "=v1"],
                                              text=True, timeout=5).splitlines()
            self.assertEqual(len(running), 1)
            container = running[0]
            self.hold()
            stdout, stderr = await asyncio.wait_for(process.communicate(), 12)
            self.assertEqual(process.returncode, 2, stderr.decode())
            self.assertNotIn(b'"type": "result"', stdout)
            observed = subprocess.check_output(docker + ["ps", "-aq", "--no-trunc", "--filter", "id=" + container],
                                               text=True, timeout=5)
            self.assertEqual(observed, "")
            self.assertEqual(self.gate.open_generation()["blocking"], [])
            self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
            print("Native governed Bash stopped, and an independent Docker client verified the exact container was absent")
        finally:
            if process.returncode is None:
                process.kill()
                await process.communicate()
            if container is not None:
                subprocess.run(docker + ["rm", "--force", container], capture_output=True, timeout=5)
