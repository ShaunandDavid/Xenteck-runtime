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

# The runtime's docker for the cut-off create case: `create` really runs, then the wrapper
# records what the daemon made and waits before handing the container id back.
HOLD_CREATE = '''#!{python}
import json, os, subprocess, sys, time
args = sys.argv[1:]
rest = args
while rest and (rest[0] == "--config" or rest[0].startswith("--host=")):
    rest = rest[2:] if rest[0] == "--config" else rest[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(rest[:1]) + "\\n")
if rest[:1] == ["create"]:
    done = subprocess.run([{docker!r}, *args], capture_output=True)
    record = {{"name": rest[rest.index("--name") + 1], "code": done.returncode,
               "id": done.stdout.decode("ascii", "replace").strip()}}
    with open({created!r} + ".part", "w") as out:
        json.dump(record, out)
    os.rename({created!r} + ".part", {created!r})
    time.sleep(60)  # the daemon has made the container; its id is not handed back yet
    sys.stdout.buffer.write(done.stdout)
    sys.exit(done.returncode)
os.execv({docker!r}, [{docker!r}, *args])
'''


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

    async def test_direct_peers_refuse_held_transport_and_allow_new_stdio_read_after_clearance(self):
        try:
            from xenteck.mcp_http import HttpReadPeer
            from xenteck.mcp_local import LocalPeer
            from xenteck.mcp_reference import LocalReferences, ReferencePolicy
        except ImportError:
            self.skipTest("optional MCP SDK required")
        (self.workspace / "note.txt").write_text("synthetic read")
        args = ("-m", "xenteck.mcp_local", "--workspace", str(self.workspace))
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            local = LocalPeer(sys.executable, args, frozenset({"read_text"}))
            policy = ReferencePolicy(resources=frozenset({"manual"}))
            refs = LocalReferences(sys.executable, args, policy, (("read_text", None),))
            http = HttpReadPeer("http://127.0.0.1:8877/mcp", "fixed-synthetic-token-for-loopback-only")
            self.hold()
            with (patch("xenteck.mcp_local.stdio_client") as stdio,
                  patch("xenteck.mcp_reference.stdio_client") as reference,
                  patch("xenteck.mcp_http.streamable_http_client") as network):
                for attempt in (local.call("read_text", {"path": "note.txt"}),
                                http.call("read_text", {"path": "note.txt"}),
                                http.reference(policy, "discover"), refs.request("read", "manual"),
                                refs.tool_contract("read_text", verify=False)):
                    with self.assertRaises(GovernanceHeld):
                        await attempt
                for transport in (stdio, reference, network):
                    transport.assert_not_called()
            self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
            with patch("xenteck.mcp_local.stdio_client") as stdio:
                with self.assertRaises(GovernanceHeld):
                    await local.call("read_text", {"path": "note.txt"})
                stdio.assert_not_called()
            local = LocalPeer(sys.executable, args, frozenset({"read_text"}))
            with self.assertRaises(PermissionError):
                await local.call("write_text", {"path": "note.txt"})
            result = await local.call("read_text", {"path": "note.txt"})
            self.assertEqual([part.text for part in result.content], ["synthetic read"])
        self.assertEqual(self.gate.open_generation()["blocking"], [])

    async def test_bound_http_server_refuses_tool_resource_and_prompt_after_launcher_context_exits(self):
        try:
            import httpx
            from xenteck.mcp_http import HttpReadPeer, create_http_app
            from xenteck.mcp_reference import ReferencePolicy
        except ImportError:
            self.skipTest("optional MCP SDK required")
        token = "fixed-synthetic-token-for-loopback-only"
        peer = HttpReadPeer("http://127.0.0.1:8877/mcp", token)
        (self.workspace / "note.txt").write_text("synthetic page")
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps({"resources": {"manual": "note.txt"},
                                       "prompts": {"help": {"path": "note.txt", "parameters": []}}}))
        policy = ReferencePolicy(frozenset({"manual"}), frozenset({"help"}))
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            app = create_http_app(self.workspace, token, catalog=catalog)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            read = await peer.reference(policy, "read", "manual", transport=transport)
            self.assertEqual(read["text"], "synthetic page")
            self.hold()
            with patch.object(Workspace, "read") as source:
                for request in (peer.call("read_text", {"path": "note.txt"}, transport=transport),
                                peer.reference(policy, "read", "manual", transport=transport),
                                peer.reference(policy, "prompt", "help", {}, transport=transport)):
                    with self.assertRaises(ValueError):
                        await request
                source.assert_not_called()
        self.assertEqual(self.gate.open_generation()["blocking"], [])

    async def test_hold_between_listing_pages_refuses_next_request_in_same_turn(self):
        try:
            from mcp import types
            from xenteck.mcp_local import approved_call
        except ImportError:
            self.skipTest("optional MCP SDK required")
        from unittest.mock import AsyncMock, Mock

        async def page():
            self.hold()
            return types.ListToolsResult(tools=[], nextCursor="next-page")

        session = Mock(initialize=AsyncMock(), list_tools=AsyncMock(side_effect=page), call_tool=AsyncMock())
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            with self.assertRaises(GovernanceHeld):
                await approved_call(session, "read_text", {"path": "note.txt"})
        session.list_tools.assert_awaited_once_with()
        session.call_tool.assert_not_awaited()
        [lease] = json.loads(self.control("status").stdout)["blocking"]
        self.assertEqual((lease["lane"], lease["status"]), ("connector", "unverified"))
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        self.assertEqual(self.control("submit", self.envelope("reconcile", lease["id"] + ":" + "a" * 64, 1)).returncode, 0)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)

    async def test_held_pty_write_checks_after_writable_notification(self):
        from xenteck import pty_rehearsal as pty

        reader, writer = os.pipe2(os.O_NONBLOCK)
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)

        async def ready(fd, writing):
            self.assertEqual((fd, writing), (writer, True))
            self.hold()

        async def send(fence):
            await pty._Terminal(writer, fence).send(b"FIXTURE\n")

        with patch.object(pty, "_ready", side_effect=ready):
            with self.assertRaises(GovernanceHeld):
                await governed_surface.run(self.gate, "terminal", send, generation=0)
        with self.assertRaises(BlockingIOError):
            os.read(reader, 1)

    async def test_pty_stale_generation_refuses_backend_and_ambiguous_create_stays_blocking(self):
        from xenteck import pty_rehearsal as pty

        self.hold()
        self.gate.submit(*self.signed("clear", "human_clearance", 1))
        image = "python@sha256:" + "a" * 64
        with patch.object(pty, "socket_identity") as socket:
            for generation in (0, None, True):
                with self.assertRaises(GovernanceHeld):
                    await pty.qualify(image, "/usr/bin/docker", governance_config=str(self.config), generation=generation)
            socket.assert_not_called()

        calls = []
        async def daemon(args, limit):
            op = args[4]
            calls.append(op)
            if op == "image":
                return 0, ("sha256:" + "b" * 64).encode()
            if op == "create":
                self.hold()
                await asyncio.Event().wait()
            self.assertEqual(op, "ps")
            return 0, b""

        with (patch.object(pty, "socket_identity", return_value="fixed"),
              patch.object(pty.ProjectTests, "docker", side_effect=daemon)):
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(pty.qualify(image, "/usr/bin/docker",
                                       governance_config=str(self.config), generation=2), 5)
        self.assertEqual(calls, ["image", "create", "ps"])
        [lease] = self.gate.open_generation()["blocking"]
        self.assertEqual((lease["lane"], lease["status"]), ("terminal", "unverified"))

    @unittest.skipUnless(os.environ.get("XENTECK_GOVERNED_BASH_DOCKER") == "1", "requires native Docker")
    async def test_real_create_cut_off_by_a_hold_stays_blocking_while_its_container_exists(self):
        """The ambiguous-create case with a real Docker daemon. A hold lands after the daemon
        has made the PTY container but before the runtime has its id. The runtime removes
        nothing it never saw; the terminal lease stays unverified; an independent Docker
        client lists that container, created and never started; clearance waits for signed
        review, which settles it after the operator removes the container."""
        from xenteck import pty_rehearsal as pty

        docker = "/usr/bin/docker"
        own = [docker, "--host=unix:///var/run/docker.sock"]
        log, created, wrapper = self.root / "calls.jsonl", self.root / "created.json", self.root / "docker"
        wrapper.write_text(HOLD_CREATE.format(python=sys.executable, log=str(log), created=str(created),
                                              docker=docker))
        wrapper.chmod(0o755)
        rehearsal = asyncio.create_task(pty.qualify("python@" + bash_job._BASE, str(wrapper),
                                                    governance_config=str(self.config), generation=0))
        self.addCleanup(rehearsal.cancel)
        for _ in range(600):
            if created.exists() or rehearsal.done():
                break
            await asyncio.sleep(0.02)
        self.assertTrue(created.exists(), "the daemon never made the PTY container")
        made = json.loads(created.read_text())
        identity = made["id"]
        self.addCleanup(subprocess.run, own + ["rm", "--force", identity], capture_output=True, timeout=10)
        self.assertEqual(made["code"], 0)
        self.assertRegex(identity, r"\A[0-9a-f]{64}\Z")
        trigger = await asyncio.to_thread(self.control, "submit", self.envelope("trigger", "threshold_reached", 0))
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(rehearsal, 20)
        # The runtime looked for its container by name and removed nothing it had not verified.
        self.assertEqual([json.loads(line)[0] for line in log.read_text().splitlines()], ["image", "create", "ps"])
        seen = subprocess.run(own + ["inspect", "--format", "{{.State.Status}} {{.Name}}", identity],
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(seen.stdout.split(), ["created", "/" + made["name"]])
        leases = json.loads(self.control("status").stdout)["blocking"]
        self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("terminal", "unverified")])
        [lease] = leases
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 2)
        subprocess.run(own + ["rm", "--force", identity], check=True, capture_output=True, timeout=10)
        listed = subprocess.run(own + ["ps", "--all", "--quiet", "--no-trunc", "--filter", "id=" + identity],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(listed.stdout.strip(), "")
        evidence = lease["id"] + ":" + "c" * 64
        self.assertEqual(self.control("submit", self.envelope("reconcile", evidence, 0)).returncode, 2)
        self.assertEqual(self.control("submit", self.envelope("reconcile", evidence, 1)).returncode, 0)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
        self.assertEqual(json.loads(self.control("status").stdout)["blocking"], [])
        print("A hold cut off a real PTY create before the runtime saw the container's id; the terminal lease "
              "stayed unverified while an independent Docker client listed that created, never-started container")

    @unittest.skipUnless(os.environ.get("XENTECK_GOVERNED_BASH_DOCKER") == "1", "requires native Docker")
    async def test_real_interactive_owner_stops_at_hold_and_exact_container_disappears(self):
        from xenteck import pty_rehearsal as pty

        observer = pty._check_observer
        observed = []
        async def trigger_at_running(directory, state):
            await observer(directory, state)
            if state == "running":
                binding = json.loads((directory / pty._BINDING).read_text())
                observed.append(binding["container_id"])
                result = self.control("submit", self.envelope("trigger", "threshold_reached", 0))
                self.assertEqual(result.returncode, 0, result.stderr)
                # Owner is still attached and waiting. Only the governance watcher can interrupt this wait.
                await asyncio.Event().wait()

        with patch.object(pty, "_check_observer", side_effect=trigger_at_running):
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(pty.qualify("python@" + bash_job._BASE, "/usr/bin/docker",
                                       governance_config=str(self.config), generation=0, observe_lifecycle=True), 25)
        [identity] = observed
        self.assertRegex(identity, "^[0-9a-f]{64}$")
        absent = subprocess.check_output(["/usr/bin/docker", "--host=unix:///var/run/docker.sock", "ps",
                                          "-aq", "--no-trunc", "--filter", "id=" + identity], timeout=5)
        self.assertEqual(absent.strip(), b"")
        self.assertEqual(json.loads(self.control("status").stdout)["blocking"], [])
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 0)).returncode, 2)
        self.assertEqual(self.control("submit", self.envelope("clear", "human_clearance", 1)).returncode, 0)
        print("Interactive Bash hold interrupted the attached owner and an independent Docker client verified removal")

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
