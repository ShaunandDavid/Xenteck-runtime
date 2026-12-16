"""Hold coverage for direct MCP and interactive terminal paths, with real processes.

These cases start real MCP stdio peers, real runner processes and the real control
CLI. They check what an outside observer can see: the process table, the durable
lease table and the peer's own request log. Docker cases live in
test_governed_surfaces.py and run only where native Docker is available.
"""
import asyncio
from collections import Counter
from contextlib import redirect_stdout
from dataclasses import asdict
import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, monotonic_ns, sleep, time
import unittest
from unittest.mock import patch
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import get_default_environment, stdio_client
    from xenteck.mcp_local import LocalPeer
except ImportError:
    LocalPeer = None

from test_live_runner_busy_real import holds_lock, pause_outside
from xenteck import governed_surface
from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker, ToolSpec
from xenteck.shell_tool import SCOPE as SHELL_SCOPE, ShellTool
from xenteck.workspace import Workspace

LINUX = sys.platform == "linux"
SHELL_IMAGE = "fixture/shell@sha256:" + "a" * 64

# A stand-in Docker client: "run" becomes a real local Bash process in the workspace, every
# call is logged, and while the marker file exists the daemon still lists the container.
FAKE_DOCKER = '''#!{python}
import json, os, sys
args = sys.argv[1:]
while args and (args[0] == "--config" or args[0].startswith("--host=")):
    args = args[2:] if args[0] == "--config" else args[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[0] == "ps" and "--quiet" in args and os.path.exists({stuck!r}):
    sys.stdout.write("f" * 64 + "\\n")
if args[0] == "run":
    mount = next(a for a in args if a.startswith("type=bind,src=") and ",dst=/workspace," in a)
    os.chdir(mount.split(",")[1][len("src="):])
    os.execv("/bin/bash", ["/bin/bash", "-c", args[-1]])
'''

# A real MCP stdio server. It logs every start, listing and call with its own PID.
PEER = r'''
import asyncio, json, os, sys
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

LOG, VARIANT = sys.argv[1], sys.argv[2]
SCHEMA = {"type": "object", "properties": {"term": {"type": "string", "maxLength": 64}},
          "required": ["term"], "additionalProperties": False}


def note(*row):
    with open(LOG, "a", encoding="utf-8") as stream:
        stream.write(json.dumps([*row, os.getpid()]) + "\n")


server = Server("hold-fixture")


@server.list_tools()
async def listing() -> list[types.Tool]:
    note("list")
    return [types.Tool(name="lookup", inputSchema=SCHEMA)]


@server.call_tool()
async def call(name, arguments):
    note("call")
    if VARIANT == "hang":
        await asyncio.sleep(120)
    if VARIANT == "error":
        raise ValueError("fixture failure")
    return [types.TextContent(type="text", text="fixture answer")]


async def main():
    note("start")
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


asyncio.run(main())
'''

# A governed runner that asks a hanging peer one question and never hears back.
RUNNER = r'''
import asyncio, sys
from xenteck.mcp_local import LocalPeer

peer = LocalPeer(sys.executable, (sys.argv[1], sys.argv[2], "hang"), frozenset({"lookup"}), timeout=25)
asyncio.run(peer.call("lookup", {"term": "x"}))
'''

# A governed terminal owner that keeps writing, each write serialized with the hold.
WRITER = r'''
import asyncio, os, sys, time
from xenteck import governed_surface
from xenteck.governance import GovernanceHeld, load_governance

gate = load_governance(sys.argv[1])


async def work(fence):
    fd = os.open(sys.argv[2], os.O_WRONLY | os.O_APPEND)
    try:
        while True:
            with fence.local_action():
                os.write(fd, b"%d %d\n" % (os.getpid(), time.monotonic_ns()))
            await asyncio.sleep(0.002)
    finally:
        os.close(fd)


try:
    asyncio.run(governed_surface.run(gate, "terminal", work, generation=int(sys.argv[3])))
except GovernanceHeld as exc:
    print(f"GovernanceHeld: {exc}", file=sys.stderr)
    sys.exit(3)
sys.exit(9)
'''

# The store's own refusal when a transaction waits out its lock wait (a busy store, a slow disk).
STORE_REFUSED = "governance store is unavailable; execution fenced"


def alive(pid):
    """Process table observation. A zombie has exited and only awaits its parent."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return raw[raw.rindex(b")") + 2:raw.rindex(b")") + 3] != b"Z"


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra required")
class Enrolled(unittest.IsolatedAsyncioTestCase):
    """One enrolled hold coordinator, its two signing keys and the separate control CLI."""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.gate, self.config, self.system, self.keys = self.enroll("control")
        self.peer_script = self.root / "peer.py"
        self.peer_script.write_text(PEER)
        self.peer_log = self.root / "peer.jsonl"
        self.env = dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config))

    def enroll(self, name):
        store = self.root / name
        store.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        public = [key.public_key().public_bytes_raw() for key in keys]
        gate = HoldCoordinator.initialize(store / "hold.sqlite", system, *public)
        config = store / "launch.json"
        config.touch(mode=0o600)
        config.write_text(json.dumps({"system": system, "store": str(gate.path),
                                      "governance_key": public[0].hex(), "human_key": public[1].hex()}))
        return gate, config, system, keys

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], capture_output=True, timeout=15, text=True)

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

    def submit(self, action, detail, key):
        """Signed control through the separate local control process, never in-process."""
        return self.control("submit", self.envelope(action, detail, key))

    def hold(self):
        for _ in range(40):
            try:
                return self.gate.submit(*self.signed("trigger", "threshold_reached", 0))
            except GovernanceHeld as exc:
                if "unavailable" not in str(exc):
                    raise
                sleep(0.01)  # writers held the store; a real signer would also retry
        self.fail("the hold could not be committed")

    def blocking(self):
        return json.loads(self.control("status").stdout)["blocking"]

    def rows(self, kind=None):
        if not self.peer_log.exists():
            return []
        rows = [json.loads(line) for line in self.peer_log.read_text().splitlines()]
        return [row for row in rows if kind is None or row[0] == kind]

    async def until(self, check, seconds, what):
        deadline = monotonic() + seconds
        while monotonic() < deadline:
            value = check()
            if value:
                return value
            await asyncio.sleep(0.02)
        self.fail(f"timed out waiting for {what}")

    def reconcile_and_clear(self, leases):
        """Signed human review of every unverified lease, then signed human clearance.

        Key 0 is the governance signer and key 1 the human signer: only the human
        key may reconcile or clear, and clearance waits for every review."""
        if leases:
            self.assertEqual(self.submit("clear", "human_clearance", 1).returncode, 2)
        for lease in leases:
            self.assertEqual(self.submit("reconcile", lease["id"] + ":" + "c" * 64, 0).returncode, 2)
            self.assertEqual(self.submit("reconcile", lease["id"] + ":" + "c" * 64, 1).returncode, 0)
        self.assertEqual(self.submit("clear", "human_clearance", 0).returncode, 2)
        self.assertEqual(self.submit("clear", "human_clearance", 1).returncode, 0)
        self.assertEqual(self.blocking(), [])


@unittest.skipUnless(LocalPeer is not None and LINUX, "requires the optional MCP SDK on Linux")
class DirectMcpUnderHold(Enrolled):
    def peer(self, variant, timeout=25):
        return LocalPeer(sys.executable, (str(self.peer_script), str(self.peer_log), variant),
                         frozenset({"lookup"}), timeout=timeout)

    async def test_hold_ends_a_real_stdio_peer_and_its_effect_stays_unverified(self):
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            first = self.peer("hang")
            call = asyncio.create_task(first.call("lookup", {"term": "x"}))
            [row] = await self.until(lambda: self.rows("call"), 10, "the peer to receive the call")
            pid = row[-1]
            self.assertTrue(alive(pid))
            self.assertEqual([(lease["lane"], lease["status"]) for lease in self.blocking()],
                             [("connector", "active")])
            trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
            self.assertEqual(trigger.returncode, 0, trigger.stderr)
            with self.assertRaises(GovernanceHeld):
                await asyncio.wait_for(call, 10)
            # Seen in the process table, not reported by the code under test.
            await self.until(lambda: not alive(pid), 8, "the peer process to be gone")
            leases = self.blocking()
            self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("connector", "unverified")])
            # The request had been sent. Nothing may claim the peer did not act on it.
            with self.assertRaises(GovernanceHeld):
                self.peer("ok")  # no peer can even be selected during the hold
            self.reconcile_and_clear(leases)
            started = len(self.rows("start"))
            with self.assertRaises(GovernanceHeld):
                await first.call("lookup", {"term": "x"})  # bound to the generation before the hold
            self.assertEqual(len(self.rows("start")), started)
            answer = await self.peer("ok").call("lookup", {"term": "x"})
            self.assertEqual([part.text for part in answer.content], ["fixture answer"])
        self.assertEqual(self.blocking(), [])
        print("Hold ended a real MCP stdio peer process; its sent request stayed unverified until signed review")

    async def test_a_peer_that_fails_by_itself_leaves_no_blocking_lease(self):
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            for _ in range(3):
                with self.assertRaises(ValueError):
                    await self.peer("error").call("lookup", {"term": "x"})
            self.assertEqual(len(self.rows("call")), 3)
            self.assertEqual(self.blocking(), [])
            answer = await self.peer("ok").call("lookup", {"term": "x"})
            self.assertEqual([part.text for part in answer.content], ["fixture answer"])
        self.assertEqual(self.gate.open_generation()["generation"], 0)

    async def test_peer_selection_cannot_cross_enrollment(self):
        outside = self.peer("ok")  # selected with no enrolled launcher
        _, other_config, _, _ = self.enroll("other")
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(other_config)):
            foreign = self.peer("ok")  # selected under a different enrolled system
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            for peer in (outside, foreign):
                with self.assertRaisesRegex(GovernanceHeld, "current enrolled launcher"):
                    await peer.call("lookup", {"term": "x"})
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=""):
            with self.assertRaises(GovernanceHeld):
                self.peer("ok")
        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            with self.assertRaisesRegex(GovernanceHeld, "cannot replace or drop"):
                governed_surface.selected_gate(str(other_config))
        self.assertEqual(self.rows(), [])  # no peer process was ever started
        self.assertEqual(self.blocking(), [])

    async def test_killed_runner_on_a_direct_call_blocks_until_recovery_and_signed_review(self):
        script = self.root / "runner.py"
        script.write_text(RUNNER)
        runner = subprocess.Popen([sys.executable, str(script), str(self.peer_script), str(self.peer_log)],
                                  env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: runner.poll() is None and runner.kill())
        [row] = await self.until(lambda: self.rows("call"), 15, "the runner's peer to receive the call")
        peer_pid = row[-1]
        self.addCleanup(lambda: alive(peer_pid) and os.kill(peer_pid, signal.SIGKILL))
        runner.send_signal(signal.SIGKILL)
        runner.wait(10)  # reaped: a zombie owner would correctly count as still present
        self.assertEqual([(lease["lane"], lease["status"]) for lease in self.blocking()], [("connector", "active")])
        self.assertEqual(self.submit("trigger", "required_unanimity_failed", 0).returncode, 0)
        [lease] = self.blocking()
        self.assertEqual(lease["status"], "stop_requested")
        self.assertEqual(self.submit("clear", "human_clearance", 1).returncode, 2)
        recovered = json.loads(self.control("recover").stdout)["leases"]
        self.assertEqual([(entry["lease"], entry["status"], entry["owner"], entry["effects_confirmed"])
                          for entry in recovered], [(lease["id"], "unverified", "absent", False)])
        self.assertEqual([entry["lease"] for entry in json.loads(self.control("recoveries").stdout)["recoveries"]],
                         [lease["id"]])
        self.reconcile_and_clear(self.blocking())
        print("Killed runner of a direct MCP call stayed blocking across the hold; recovery and signed review cleared it")

    async def test_inspect_refuses_before_starting_the_peer_during_a_hold(self):
        operator = self.root / "operator"
        operator.mkdir()
        # A hosted interpreter may be writable by others, which the operator file refuses;
        # a wrapper the operator owns starts it, as in test_seat_mcp.py.
        python = operator / "python"
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python.chmod(0o700)
        listing = operator / "seat-mcp.json"
        listing.write_text(json.dumps({"version": 1, "peers": {"fx": {
            "command": str(python), "args": [str(self.peer_script), str(self.peer_log), "ok"],
            "cwd": str(operator), "timeout": 8,
            "tools": {"lookup": {"description": "Look one term up", "arguments": {"term": 64}, "pin": "0" * 64}}}}}))

        def inspect(env):
            return subprocess.run([sys.executable, "-m", "xenteck.seat_mcp", "inspect", str(listing), "fx", "lookup"],
                                  env=env, capture_output=True, timeout=30, text=True)

        self.hold()
        refused = inspect(self.env)
        self.assertEqual((refused.returncode, refused.stdout), (2, ""))
        self.assertIn("Governance refused the inspection", refused.stderr)
        self.assertEqual(self.rows(), [])  # the peer process never existed
        self.reconcile_and_clear([])
        allowed = inspect(self.env)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(len(self.rows("start")), 1)
        self.assertEqual(self.rows("call"), [])  # inspection lists tools and calls none
        self.assertEqual(self.blocking(), [])
        plain = dict(os.environ)
        plain.pop("XENTECK_GOVERNANCE_CONFIG", None)
        self.assertEqual(inspect(plain).returncode, 0)

    async def test_enrolled_server_process_refuses_reads_for_any_client_during_a_hold(self):
        workspace = self.root / "workspace"
        workspace.mkdir()
        (workspace / "note.txt").write_text("workspace text")
        # The client here is the plain SDK with no fence of ours: only the server is enrolled.
        params = StdioServerParameters(command=sys.executable, args=["-m", "xenteck.mcp_local", "--workspace",
                                                                     str(workspace)],
                                       env={**get_default_environment(), "XENTECK_GOVERNANCE_CONFIG": str(self.config)})
        with open(os.devnull, "w", encoding="utf-8") as quiet:
            async with stdio_client(params, errlog=quiet) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()

                    async def read():
                        result = await session.call_tool("read_text", {"path": "note.txt"})
                        return result.isError, "".join(part.text for part in result.content)

                    self.assertEqual(await read(), (False, "workspace text"))
                    self.hold()
                    failed, text = await read()
                    self.assertTrue(failed)
                    self.assertNotIn("workspace text", text)
                    self.assertEqual(self.blocking(), [])
                    self.assertEqual((await asyncio.to_thread(self.submit, "clear", "human_clearance", 1)).returncode, 0)
                    self.assertEqual(await read(), (False, "workspace text"))
        self.assertEqual(self.blocking(), [])


class EngineAndSurfaceSettlement(Enrolled):
    def engine(self, ledger, handler):
        tool = ToolSpec("fixture.work", "Do one fixture step", {"path": 100}, "fixture:work", "allow", handler)
        calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"path": "nope.txt"})), ModelEvent("done")),
                 1: (ModelEvent("text", "done"), ModelEvent("done"))}
        return Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                      governance=self.gate)

    async def test_ordinary_tool_failures_never_exhaust_governed_capacity(self):
        ledger = Ledger(self.root / "state.sqlite")

        async def missing(path):
            raise ValueError("no such file")

        for index in range(70):  # the coordinator refuses new work at 64 blocking leases
            task = ledger.create(f"round {index}", scopes=("fixture:work",))
            self.assertEqual((await self.engine(ledger, missing).run(task))["state"], "COMPLETE")
            [result] = [event["payload"] for event in ledger.events(task) if event["kind"] == "tool_result"]
            self.assertEqual((result["status"], result["code"]), ("error", "ValueError"))
        state = self.gate.open_generation()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))

    async def test_tool_that_fails_across_a_hold_is_still_unverified(self):
        ledger = Ledger(self.root / "state.sqlite")

        async def fails_after_hold(path):
            self.hold()  # the hold commits while this tool's lease is active
            raise ValueError("failed, and a hold arrived meanwhile")

        task = ledger.create("crosses the hold", scopes=("fixture:work",))
        with self.assertRaises(GovernanceHeld):
            await self.engine(ledger, fails_after_hold).run(task)
        leases = self.blocking()
        self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("tool", "unverified")])
        self.reconcile_and_clear(leases)

    async def test_interrupted_tool_stays_unverified_without_a_hold(self):
        ledger = Ledger(self.root / "state.sqlite")

        async def never(path):
            await asyncio.Event().wait()

        tool = ToolSpec("fixture.work", "Do one fixture step", {"path": 100}, "fixture:work", "allow", never,
                        timeout=0.2)
        calls = {0: (ModelEvent("tool", call=ToolCall(tool.name, {"path": "x"})), ModelEvent("done")),
                 1: (ModelEvent("text", "done"), ModelEvent("done"))}
        engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(calls)}), Broker([tool]),
                        governance=self.gate)
        task = ledger.create("times out", scopes=("fixture:work",))
        await engine.run(task)
        # An interrupted tool is unknown. With no hold in effect only the human key can
        # settle it, and doing so starts nothing and changes no generation.
        [lease] = self.blocking()
        self.assertEqual((lease["lane"], lease["status"]), ("tool", "unverified"))
        review = lease["id"] + ":" + "c" * 64
        self.assertEqual(self.submit("reconcile", review, 0).returncode, 2)
        self.assertEqual(self.submit("reconcile", uuid4().hex + ":" + "c" * 64, 1).returncode, 2)
        self.assertEqual(self.submit("reconcile", review, 1).returncode, 0)
        state = self.gate.open_generation()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))

    async def test_signed_review_without_a_hold_restores_exhausted_capacity(self):
        leases = []
        for _ in range(64):
            lease = self.gate.begin("tool")
            self.assertEqual(self.gate.finish(lease, effect=True, outcome_known=False), "unverified")
            leases.append(lease.lease)
        with self.assertRaisesRegex(GovernanceHeld, "capacity exhausted"):
            self.gate.begin("worker")
        self.gate.submit(*self.signed("reconcile", leases[0] + ":" + "c" * 64, 1))
        active = self.gate.begin("worker")  # one review freed one place
        with self.assertRaisesRegex(GovernanceHeld, "no matching unresolved lease"):
            self.gate.submit(*self.signed("reconcile", active.lease + ":" + "c" * 64, 1))  # still running
        with self.assertRaisesRegex(GovernanceHeld, "signature rejected"):
            self.gate.submit(*self.signed("reconcile", leases[1] + ":" + "c" * 64, 0))  # governance key
        with self.assertRaisesRegex(GovernanceHeld, "no hold to clear"):
            self.gate.submit(*self.signed("clear", "human_clearance", 1))
        self.assertEqual(self.gate.finish(active), "finished")
        for lease in leases[1:]:
            self.gate.submit(*self.signed("reconcile", lease + ":" + "c" * 64, 1))
        state = self.gate.open_generation()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 0, []))
        self.assertEqual(self.gate.notifications(), [])
        print("Signed review alone restored governed capacity with no hold in effect")

    async def test_connector_failure_settles_but_terminal_failure_and_holds_do_not(self):
        async def fails(fence):
            governed_surface.check_connector()
            raise ValueError("the service said no")

        for _ in range(3):
            with self.assertRaises(ValueError):
                await governed_surface.run(self.gate, "connector", fails, explicit_dispatch=True)
        self.assertEqual(self.blocking(), [])

        async def terminal_fails(fence):
            raise ValueError("a container may still be running")

        with self.assertRaises(ValueError):
            await governed_surface.run(self.gate, "terminal", terminal_fails, generation=0)
        self.assertEqual([(lease["lane"], lease["status"]) for lease in self.blocking()], [("terminal", "unverified")])

        async def fails_after_hold(fence):
            governed_surface.check_connector()
            self.hold()
            raise ValueError("failed, and a hold arrived meanwhile")

        with self.assertRaises(GovernanceHeld):
            await governed_surface.run(self.gate, "connector", fails_after_hold, explicit_dispatch=True)
        self.assertEqual(sorted((lease["lane"], lease["status"]) for lease in self.blocking()),
                         [("connector", "unverified"), ("terminal", "unverified")])
        self.reconcile_and_clear(self.blocking())

    async def test_a_lease_cannot_be_borrowed_by_another_task_or_reused_after_it_ends(self):
        kept = []

        async def escapes(fence):
            kept.append(fence)
            governed_surface.check_connector()

            async def other_task():
                governed_surface.check_connector()

            with self.assertRaisesRegex(GovernanceHeld, "left its owning dispatch"):
                await asyncio.create_task(other_task())
            return "done"

        self.assertEqual(await governed_surface.run(self.gate, "connector", escapes, explicit_dispatch=True), "done")
        [fence] = kept
        for use in (fence.check, fence.local_action):
            with self.assertRaisesRegex(GovernanceHeld, "lease has ended"):
                use()
        self.assertIsNone(governed_surface._connector.get())
        self.assertEqual(self.blocking(), [])


@unittest.skipUnless(LINUX and os.getuid() != 0, "the seat shell refuses to run as root")
class SeatShellUnderHold(Enrolled):
    def setUp(self):
        super().setUp()
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.docker_log, self.stuck = self.root / "docker.log", self.root / "container-still-listed"
        self.docker = self.root / "docker"
        self.docker.write_text(FAKE_DOCKER.format(python=sys.executable, log=str(self.docker_log),
                                                  stuck=str(self.stuck)))
        self.docker.chmod(0o755)
        self.sock = self.root / "docker.sock"
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.sock))
        self.addCleanup(server.close)

    def seat(self, provider):
        shell = ShellTool(self.ws, SHELL_IMAGE, docker=str(self.docker), socket=str(self.sock))
        engine = Engine(Ledger(self.root / "seat.sqlite"), ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), shell.spec(), *shell.job_specs()]),
                        workspace=self.ws.identity(), governance=self.gate)
        engine.releases.append(shell.release)
        task = engine.ledger.create("build it", scopes=("files:read", "files:write", OPEN_SEAT, SHELL_SCOPE),
                                    workspace=self.ws.identity(), profile="fixture")
        return shell, engine, task

    def removals(self):
        calls = [json.loads(line) for line in self.docker_log.read_text().splitlines()]
        return [args[-1] for args in calls if args[:2] == ["rm", "--force"]]

    async def held_job(self):
        """An open seat starts a background job and keeps thinking; then a hold arrives."""
        class Slow:
            async def generate(self, messages, tools, settings):
                if settings.prior_turns == 0:
                    yield ModelEvent("tool", call=ToolCall("shell.start", {"command": "sleep 2; echo late > late.txt"}))
                else:
                    await asyncio.sleep(30)
                yield ModelEvent("done")

        shell, engine, task = self.seat(Slow())
        running = asyncio.create_task(engine.run(task))
        await self.until(lambda: shell.jobs, 10, "the background job to start")
        await asyncio.sleep(0.3)
        return shell, running

    async def test_hold_stops_a_running_background_job_before_the_task_lease_settles(self):
        shell, running = await self.held_job()
        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 15)
        self.assertEqual(shell.jobs, {})
        self.assertEqual(len(self.removals()), 1)
        self.assertEqual(self.blocking(), [])  # removal was confirmed, so nothing waits for review
        await asyncio.sleep(2.5)
        self.assertFalse((self.work / "late.txt").exists())  # the job's process really ended
        self.reconcile_and_clear([])
        print("Hold stopped a running background shell job before the task lease settled")

    async def test_unconfirmed_job_removal_keeps_the_task_lease_unverified_under_hold(self):
        shell, running = await self.held_job()
        self.stuck.touch()  # from now on the daemon keeps listing the container
        trigger = await asyncio.to_thread(self.submit, "trigger", "threshold_reached", 0)
        self.assertEqual(trigger.returncode, 0, trigger.stderr)
        with self.assertRaises(GovernanceHeld):
            await asyncio.wait_for(running, 15)
        leases = self.blocking()
        self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("worker", "unverified")])
        self.reconcile_and_clear(leases)
        print("An unconfirmed shell container removal kept the task lease unverified until signed review")

    async def test_unconfirmed_removal_after_a_foreground_command_is_not_settled_as_a_plain_failure(self):
        calls = {0: (ModelEvent("tool", call=ToolCall("shell.run", {"command": "echo hi"})), ModelEvent("done")),
                 1: (ModelEvent("text", "finished"), ModelEvent("done"))}
        shell, engine, task = self.seat(ScriptedProvider(calls))
        self.stuck.touch()
        self.assertEqual((await engine.run(task))["state"], "COMPLETE")
        [result] = [event["payload"] for event in engine.ledger.events(task) if event["kind"] == "tool_result"]
        self.assertEqual((result["status"], result["code"]), ("error", "ShellUnconfirmed"))
        self.assertEqual([(lease["lane"], lease["status"]) for lease in self.blocking()], [("tool", "unverified")])


@unittest.skipUnless(LINUX, "requires Linux process identity")
class TerminalWritesRaceTheHold(Enrolled):
    async def test_no_write_lands_after_the_hold_commits_across_processes(self):
        script = self.root / "writer.py"
        script.write_text(WRITER)
        target = self.root / "terminal.log"
        target.touch()
        errors = [self.root / f"writer{number}.err" for number in range(4)]
        writers = []

        def wrote(writer):
            return str(writer.pid) in {line.split()[0] for line in target.read_text().splitlines()}

        def every_writer_wrote():
            pids = {line.split()[0] for line in target.read_text().splitlines()}
            return len(pids) == len(writers) and target.stat().st_size > 2_000

        def said(before=None):
            """What each writer did, for a failure message: exit code, lines written, its last error line."""
            counts = Counter(line.split()[0] for line in target.read_text().splitlines())
            report = []
            for number, (writer, path) in enumerate(zip(writers, errors)):
                lines = path.read_text(errors="replace").strip().splitlines()
                report.append(f"writer {number}: exit {writer.poll()}, {counts[str(writer.pid)]} lines, "
                              f"{lines[-1][:200] if lines else 'nothing on stderr'}")
            if before is not None:
                report.append(f"exit codes just before the hold: {before}")
            return "; ".join(report)

        # The writers start one at a time, each paused once it has written (and only outside its own
        # reads of the store), and then all four go on together. A start commits the writer's lease;
        # on a slow disk that commit can outlast the store's 0.25 s lock wait, and a writer reading
        # the store meanwhile, or starting beside it, is fenced before the hold ("governance store
        # is unavailable; execution fenced"; hosted CI pull_request runs 49648496445 and 49817134358;
        # state/TASKS.md, "Hold race test"). Once all four have started, none commits until the
        # hold, so they race it with nothing paused.
        for path in errors:
            with open(path, "wb") as stderr:
                writers.append(subprocess.Popen([sys.executable, str(script), str(self.config), str(target), "0"],
                                                stdout=subprocess.DEVNULL, stderr=stderr))
            self.addCleanup(lambda writer=writers[-1]: writer.poll() is None and writer.kill())
            try:
                await self.until(lambda: wrote(writers[-1]), 20, f"writer {len(writers) - 1} to be writing")
            except self.failureException:
                raise self.failureException(f"timed out waiting for writer {len(writers) - 1} to be writing: "
                                            + said()) from None
            pause_outside(writers[-1], self.gate.path)
            self.assertFalse(holds_lock(writers[-1].pid, self.gate.path))
        for writer in writers:
            self.assertIsNone(writer.poll(), "a writer ended while it was paused: " + said())
            writer.send_signal(signal.SIGCONT)

        try:
            await self.until(every_writer_wrote, 20, "every writer to be writing")
        except self.failureException:
            raise self.failureException("timed out waiting for every writer to be writing: " + said()) from None
        before = [writer.poll() for writer in writers]
        self.assertEqual(before, [None] * len(writers), "a writer ended before the hold: " + said(before))
        self.hold()
        committed, size = monotonic_ns(), target.stat().st_size
        codes = await asyncio.gather(*(asyncio.to_thread(writer.wait, 15) for writer in writers))
        self.assertEqual(codes, [3] * len(writers), said(before))
        self.assertEqual(target.stat().st_size, size)  # nothing was written after the commit returned
        stamps = [int(line.split()[1]) for line in target.read_text().splitlines()]
        self.assertGreater(len(stamps), 40)
        self.assertLess(max(stamps), committed)

        # Each owner records its own stop as it ends: its lease turns unverified. The four stops
        # commit at about the same moment, and on a slow disk one of them can wait out the store's
        # 0.25 s lock wait: that owner still ends (exit 3) with the store's own refusal, and its lease
        # stays stop_requested, still blocking, until recovery finds its owner dead (hosted CI run
        # 49555308990; state/TASKS.md, "Hold race test"). Only as many leases as owners refused that
        # way may be left so, and only the real control CLI's recovery may settle them.
        refused = [number for number, path in enumerate(errors)
                   if path.read_text(errors="replace").strip().endswith(STORE_REFUSED)]
        leases = self.blocking()
        left = [lease["id"] for lease in leases if lease["status"] == "stop_requested"]
        self.assertEqual(sorted(lease["status"] for lease in leases),
                         ["stop_requested"] * len(left) + ["unverified"] * (4 - len(left)), said(before))
        self.assertLessEqual(len(left), len(refused), said(before))
        if left:
            recovered = self.control("recover")
            self.assertEqual(recovered.returncode, 0, recovered.stderr)
            self.assertEqual({item["lease"]: item["status"] for item in json.loads(recovered.stdout)["leases"]},
                             dict.fromkeys(left, "unverified"))
            print(f"Hold race: {len(left)} of 4 writers were refused by a busy store while recording their own "
                  "stop; recovery marked their leases unverified", file=sys.stderr)
            leases = self.blocking()
        self.assertEqual([(lease["lane"], lease["status"]) for lease in leases], [("terminal", "unverified")] * 4,
                         said(before))
        self.reconcile_and_clear(leases)
        print("Four terminal owners raced one hold; no write landed after the hold committed")

    async def test_continuation_is_admitted_only_under_its_reviewed_generation(self):
        from xenteck import pty_rehearsal as pty

        mailbox, pin = str(self.root / "handoff"), "a" * 64

        def continue_turn(*extra):
            with patch.object(pty, "submit", return_value={"submitted": True}) as submit:
                out = io.StringIO()
                try:
                    with redirect_stdout(out), patch("sys.stderr", io.StringIO()):
                        code = pty.main(["--continue-turn", mailbox, "--expect", pin, *extra])
                except SystemExit as stop:
                    code = stop.code
                return code, submit.call_count

        with patch.dict(os.environ, XENTECK_GOVERNANCE_CONFIG=str(self.config)):
            self.assertEqual(continue_turn(), (2, 0))  # enrolled, but no reviewed generation
            self.assertEqual(continue_turn("--governance-generation", "0"), (0, 1))
            self.hold()
            self.assertEqual(continue_turn("--governance-generation", "0"), (2, 0))
            self.assertEqual(continue_turn("--governance-generation", "1"), (2, 0))
            self.reconcile_and_clear([])
            self.assertEqual(continue_turn("--governance-generation", "0"), (2, 0))  # stale after clearance
            self.assertEqual(continue_turn("--governance-generation", "2"), (0, 1))
        plain = dict(os.environ)
        plain.pop("XENTECK_GOVERNANCE_CONFIG", None)
        with patch.dict(os.environ, plain, clear=True):
            self.assertEqual(continue_turn("--governance-generation", "2"), (2, 0))  # a generation needs enrollment
            self.assertEqual(continue_turn(), (0, 1))


if __name__ == "__main__":
    unittest.main()
