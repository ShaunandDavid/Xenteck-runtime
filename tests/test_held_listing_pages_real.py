"""A hold that lands between two listing pages refuses the next request, shown with a real peer process.

`tests/test_governed_surfaces.py` proves the same refusal with a mock session. Here the peer is a
real stdio MCP server process. Its tool listing and its resource listing each come in two pages, the
item the caller needs is only on the second, and it writes every request it receives to a log the
moment it arrives. The hold store and the separate control CLI are real too.

Two cases:
- Nothing patched. While the peer serves the first page of a listing it commits the hold itself,
  through the control CLI, and answers only after the commit. Either the caller's check before its
  next request or the background hold watcher may stop it first; this case shows the end result.
- The same turn. The test's own hook lets the real first page through and commits the hold, with a
  blocking call, before the caller's next line runs. Only the caller's own check before its next
  request can stop it, as in the mock-session fixture.

Pass line: a hold committed while a real peer served the first page of a tool listing, and again of
a resource listing, refused the next request. The peer never received a second page request, a tool
call or a read; its process is gone; each interrupted call left one connector lease that clearance
refused until a signed human review of that lease. After signed clearance the same peer served both
pages of each listing and the call.
"""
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
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator

# Written into the test's private directory and run as the peer. Arguments: request log, armed
# trigger envelope, hold configuration, workspace. If the envelope exists when the first page of a
# listing is asked for, the peer submits it through the control CLI, logs the exit code, removes
# the envelope and only then answers that page.
PEER = """\
import json, subprocess, sys
from pathlib import Path
import anyio
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

log, armed, config, workspace = (Path(arg) for arg in sys.argv[1:5])
SCHEMA = {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}


def observe(*row):
    with log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row) + "\\n")
        stream.flush()


def first_page():
    if armed.exists():
        done = subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(config), "submit", str(armed)], capture_output=True, timeout=30)
        armed.unlink()
        observe("trigger", done.returncode)


server = Server("two-page-listing-peer")


@server.list_tools()
async def tools(request: types.ListToolsRequest) -> types.ListToolsResult:
    cursor = request.params.cursor if request.params else None
    observe("tools/list", cursor)
    if cursor is None:
        first_page()
        return types.ListToolsResult(tools=[types.Tool(name="other", inputSchema=SCHEMA)],
                                     nextCursor="tools-page-two")
    return types.ListToolsResult(tools=[types.Tool(name="read_text", inputSchema=SCHEMA)])


@server.call_tool()
async def call(name, arguments):
    observe("tools/call", name)
    return [types.TextContent(type="text", text=(workspace / arguments["path"]).read_text())]


@server.list_resources()
async def resources(request: types.ListResourcesRequest) -> types.ListResourcesResult:
    cursor = request.params.cursor if request.params else None
    observe("resources/list", cursor)
    uri = "xenteck-reference://workspace/"
    if cursor is None:
        first_page()
        return types.ListResourcesResult(resources=[types.Resource(name="other", uri=uri + "other")],
                                         nextCursor="resources-page-two")
    return types.ListResourcesResult(resources=[types.Resource(name="manual", uri=uri + "manual")])


@server.read_resource()
async def read(uri):
    observe("resources/read", str(uri))
    raise ValueError("no reads in this fixture")


async def main():
    async with stdio_server() as (incoming, outgoing):
        await server.run(incoming, outgoing, server.create_initialization_options())


anyio.run(main)
"""


def processes_running(path):
    """Process ids whose command line names this exact file, read from the Linux process table."""
    needle = os.fsencode(path)
    found = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                argv = (entry / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if needle in argv:
                found.append(int(entry.name))
    return found


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra required")
@unittest.skipUnless(sys.platform.startswith("linux"), "reads the Linux process table")
class HeldListingPagesReal(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from xenteck import mcp_local, mcp_reference  # noqa: F401
        except ImportError:
            self.skipTest("optional MCP SDK required")
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "note.txt").write_text("synthetic second page read")
        self.peer = self.root / "two_page_peer.py"
        self.peer.write_text(PEER)
        self.log = self.root / "requests.jsonl"
        self.armed = self.root / "armed-trigger.json"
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
        # The trusted launcher's enrollment, as a seat host would pass it to its peers.
        previous = os.environ.get("XENTECK_GOVERNANCE_CONFIG")
        os.environ["XENTECK_GOVERNANCE_CONFIG"] = str(self.config)
        self.addCleanup(lambda: os.environ.pop("XENTECK_GOVERNANCE_CONFIG") if previous is None
                        else os.environ.__setitem__("XENTECK_GOVERNANCE_CONFIG", previous))

    def control(self, *args):
        """The separate hold control CLI, run as its own process with no inherited enrollment."""
        env = {key: value for key, value in os.environ.items() if key != "XENTECK_GOVERNANCE_CONFIG"}
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], env=env, capture_output=True, timeout=20, text=True)

    def status(self):
        return json.loads(self.control("status").stdout)

    def envelope(self, path, action, detail, key):
        command = ControlCommand(self.system, self.status()["generation"], action, detail, uuid4().hex,
                                 int(time()) + 45)
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return path

    def submit(self, action, detail, key):
        path = self.envelope(self.config.parent / (uuid4().hex + ".json"), action, detail, key)
        return self.control("submit", str(path)).returncode

    def requests(self):
        if not self.log.exists():
            return []
        return [tuple(json.loads(line)) for line in self.log.read_text().splitlines()]

    def peers(self):
        from xenteck.mcp_local import LocalPeer
        from xenteck.mcp_reference import LocalReferences, ReferencePolicy
        argv = (str(self.peer), str(self.log), str(self.armed), str(self.config), str(self.workspace))
        local = LocalPeer(sys.executable, argv, frozenset({"read_text"}), cwd=str(self.root))
        references = LocalReferences(sys.executable, argv, ReferencePolicy(resources=frozenset({"manual"})))
        return local, references

    async def settled_nothing_running(self):
        for _ in range(50):
            if not processes_running(str(self.peer)):
                return []
            await asyncio.sleep(0.1)
        return processes_running(str(self.peer))

    async def held_between_pages(self, attempt, listing, generation, *, by_peer=True):
        """Make the call with the hold placed between its pages; check what the peer and the store saw."""
        self.log.unlink(missing_ok=True)
        if by_peer:
            self.envelope(self.armed, "trigger", "required_unanimity_failed", 0)
        with self.assertRaises(GovernanceHeld):
            await attempt()
        self.assertEqual(await self.settled_nothing_running(), [])
        await asyncio.sleep(0.5)  # time enough for a late request to reach the log
        self.assertFalse(self.armed.exists())
        self.assertEqual(self.requests(), [(listing, None)] + ([("trigger", 0)] if by_peer else []))
        state = self.status()
        self.assertEqual((state["cause"], state["generation"]), ("required_unanimity_failed", generation + 1))
        [lease] = state["blocking"]
        self.assertEqual((lease["lane"], lease["status"]), ("connector", "unverified"))
        self.assertEqual(self.submit("clear", "human_clearance", 1), 2)
        self.assertEqual(self.submit("reconcile", lease["id"] + ":" + "a" * 64, 0), 2)
        self.assertEqual(self.submit("reconcile", lease["id"] + ":" + "a" * 64, 1), 0)
        self.assertEqual(self.submit("clear", "human_clearance", 1), 0)
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, generation + 2, []))

    async def test_hold_between_listing_pages_refuses_the_next_request(self):
        """A hold committed while a real peer served the first page of a tool listing and of a resource listing refused the next request; after signed review and clearance the same peer served both pages"""
        local, _ = self.peers()
        await self.held_between_pages(lambda: local.call("read_text", {"path": "note.txt"}), "tools/list", 0)
        _, references = self.peers()
        await self.held_between_pages(lambda: references.request("discover"), "resources/list", 2)

        # Control: with nothing armed, fresh peers fetch both pages and finish.
        local, references = self.peers()
        self.log.unlink()
        result = await local.call("read_text", {"path": "note.txt"})
        self.assertEqual([part.text for part in result.content], ["synthetic second page read"])
        found = await references.request("discover")
        self.assertEqual(found, {"resources": ["manual"], "prompts": []})
        self.assertEqual(self.requests(), [("tools/list", None), ("tools/list", "tools-page-two"),
                                           ("tools/call", "read_text"),
                                           ("resources/list", None), ("resources/list", "resources-page-two")])
        self.assertEqual(await self.settled_nothing_running(), [])
        state = self.status()
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 4, []))
        print("A hold committed while a real peer served the first page of a tool listing and of a "
              "resource listing refused the next request; after signed review and clearance the same "
              "peer served both pages")

    async def test_hold_in_the_same_turn_as_the_first_page_refuses_the_next_request(self):
        """A hold committed the instant a real peer's first listing page reached the caller, before its next line ran, refused the next page request in the same turn"""
        from mcp import ClientSession
        from unittest.mock import patch

        # The test's own hook: it lets the real first page through, then commits the hold through the
        # control CLI with a blocking call before returning. The event loop gets no turn between that
        # commit and the caller's next line, so the background hold watcher cannot act first: only the
        # check the caller makes before its next request can stop it.
        hooked = []

        def hold_after_first_page(method):
            async def hook(session, cursor=None, *, params=None):
                page = await method(session, cursor, params=params)
                if cursor is None and params is None and method.__name__ not in hooked:
                    hooked.append(method.__name__)
                    self.assertEqual(self.submit("trigger", "required_unanimity_failed", 0), 0)
                return page
            return hook

        with patch.object(ClientSession, "list_tools", hold_after_first_page(ClientSession.list_tools)), \
                patch.object(ClientSession, "list_resources", hold_after_first_page(ClientSession.list_resources)):
            local, _ = self.peers()
            await self.held_between_pages(lambda: local.call("read_text", {"path": "note.txt"}), "tools/list", 0,
                                          by_peer=False)
            _, references = self.peers()
            await self.held_between_pages(lambda: references.request("discover"), "resources/list", 2,
                                          by_peer=False)
        self.assertEqual(hooked, ["list_tools", "list_resources"])
        print("A hold committed the instant a real peer's first listing page reached the caller refused "
              "the next page request in the same turn")


if __name__ == "__main__":
    unittest.main()
