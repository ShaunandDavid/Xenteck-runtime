"""A hold refuses direct MCP peers before any transport starts, shown with real processes and a real socket.

`tests/test_governed_surfaces.py` proves the same refusal with the transports patched out. Nothing is
patched here. Each stdio peer runs a launcher that writes a marker file the moment its process starts,
and the HTTP peer points at a real loopback listener that records the first line of every request it
receives. The hold is triggered and cleared through the separate control CLI.

Pass line: with a hold in effect, `LocalPeer`, `LocalReferences` and `HttpReadPeer` refuse every call,
and no new peer can be selected; no stdio peer process starts, no connection reaches the listener,
and no lease is left for review. After signed clearance a peer selected before the hold is still
refused, while fresh peers do start (both markers appear, real reads return the file) and do connect
(the listener records one MCP POST), so the same probes would have seen a start.
"""
import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
from time import time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator

TOKEN = "fixed-synthetic-token-for-loopback-only"

# Written into the test's private directory and run by the stdio peers in place of
# `python -m xenteck.mcp_local`: it marks its own start, then serves exactly as that module does.
LAUNCHER = """\
import os, runpy, sys
from pathlib import Path
marks, tag = Path(sys.argv[1]), sys.argv[2]
(marks / f"{tag}.{os.getpid()}").write_text("started\\n")
sys.argv = ["xenteck.mcp_local", *sys.argv[3:]]
runpy.run_module("xenteck.mcp_local", run_name="__main__", alter_sys=True)
"""


class Listener:
    """A real loopback socket: records the first line of each request it accepts and answers 401."""

    def __init__(self):
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.lines = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(2)
                data = b""
                try:
                    while b"\r\n" not in data and len(data) < 4096:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                except OSError:
                    pass
                self.lines.append(data.split(b"\r\n", 1)[0].decode("latin-1"))
                try:
                    conn.sendall(b"HTTP/1.1 401 Unauthorized\r\ncontent-length: 0\r\nconnection: close\r\n\r\n")
                except OSError:
                    pass

    def close(self):
        self._stop.set()
        self._thread.join(5)
        self.sock.close()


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
class HeldTransportsReal(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from xenteck import mcp_http, mcp_local, mcp_reference  # noqa: F401
        except ImportError:
            self.skipTest("optional MCP SDK required")
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "note.txt").write_text("synthetic read")
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text(json.dumps({"resources": {"manual": "note.txt"}}))
        self.marks = self.root / "marks"
        self.marks.mkdir()
        self.launcher = self.root / "peer_launcher.py"
        self.launcher.write_text(LAUNCHER)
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
        self.listener = Listener()
        self.addCleanup(self.listener.close)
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

    def submit(self, action, detail, key):
        generation = json.loads(self.control("status").stdout)["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path)).returncode

    def started(self):
        return sorted(path.name.rsplit(".", 1)[0] for path in self.marks.iterdir())

    def stdio_args(self, tag):
        return (str(self.launcher), str(self.marks), tag, "--workspace", str(self.workspace),
                "--catalog", str(self.catalog))

    def select_peers(self, tag):
        from xenteck.mcp_http import HttpReadPeer
        from xenteck.mcp_local import LocalPeer
        from xenteck.mcp_reference import LocalReferences, ReferencePolicy
        policy = ReferencePolicy(resources=frozenset({"manual"}))
        local = LocalPeer(sys.executable, self.stdio_args("local-" + tag), frozenset({"read_text"}),
                          cwd=str(self.root))
        references = LocalReferences(sys.executable, self.stdio_args("references-" + tag), policy,
                                     (("read_text", None),))
        http = HttpReadPeer(f"http://127.0.0.1:{self.listener.port}/mcp", TOKEN)
        return policy, local, references, http

    async def settled_nothing_running(self):
        for _ in range(50):
            if not processes_running(str(self.launcher)):
                return []
            await asyncio.sleep(0.1)
        return processes_running(str(self.launcher))

    async def test_held_direct_peers_start_no_process_and_open_no_connection(self):
        """A hold refused direct MCP peers before any transport: no peer process started and no connection reached a real listener; after signed clearance fresh peers did both"""
        policy, local, references, http = self.select_peers("before")
        self.assertEqual(self.started(), [])
        self.assertEqual(self.submit("trigger", "required_unanimity_failed", 0), 0)
        held = json.loads(self.control("status").stdout)
        self.assertEqual((held["cause"], held["generation"]), ("required_unanimity_failed", 1))

        attempts = (("LocalPeer.call", lambda: local.call("read_text", {"path": "note.txt"})),
                    ("LocalReferences.request", lambda: references.request("read", "manual")),
                    ("LocalReferences.tool_contract", lambda: references.tool_contract("read_text", verify=False)),
                    ("HttpReadPeer.call", lambda: http.call("read_text", {"path": "note.txt"})),
                    ("HttpReadPeer.reference", lambda: http.reference(policy, "discover")))
        for name, attempt in attempts:
            with self.subTest(name), self.assertRaises(GovernanceHeld):
                await attempt()
        with self.assertRaises(GovernanceHeld):
            self.select_peers("during")

        await asyncio.sleep(1)  # time enough for any stray peer process to mark its start
        self.assertEqual(self.started(), [])
        self.assertEqual(self.listener.lines, [])
        self.assertEqual(processes_running(str(self.launcher)), [])
        self.assertEqual(json.loads(self.control("status").stdout)["blocking"], [])

        self.assertEqual(self.submit("clear", "human_clearance", 1), 0)
        with self.assertRaises(GovernanceHeld):
            await local.call("read_text", {"path": "note.txt"})
        with self.assertRaises(GovernanceHeld):
            await http.call("read_text", {"path": "note.txt"})
        self.assertEqual((self.started(), self.listener.lines), ([], []))

        # Control: the same probes see a start and a connection once peers are selected after clearance.
        policy, local, references, http = self.select_peers("after")
        result = await local.call("read_text", {"path": "note.txt"})
        self.assertEqual([part.text for part in result.content], ["synthetic read"])
        read = await references.request("read", "manual")
        self.assertEqual(read["text"], "synthetic read")
        with self.assertRaises(Exception) as refused:
            await http.call("read_text", {"path": "note.txt"})
        self.assertNotIsInstance(refused.exception, GovernanceHeld)
        self.assertEqual(self.started(), ["local-after", "references-after"])
        self.assertEqual(self.listener.lines, ["POST /mcp HTTP/1.1"])
        self.assertEqual(await self.settled_nothing_running(), [])
        state = json.loads(self.control("status").stdout)
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 2, []))
        print("A hold refused direct MCP peers before any transport: no peer process started and no "
              "connection reached a real listener; after signed clearance fresh peers did both")


if __name__ == "__main__":
    unittest.main()
