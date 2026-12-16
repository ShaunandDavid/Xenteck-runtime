"""An enrolled HTTP MCP server process refuses tool, resource and prompt requests during a hold.

`tests/test_governed_surfaces.py` proves the refusal with the app called in-process through an ASGI
transport and `Workspace.read` patched. Here the server is the real `python -m xenteck.mcp_http`
process on a loopback port, enrolled only through `XENTECK_GOVERNANCE_CONFIG` in its environment;
the client is an unenrolled `HttpReadPeer` over a real socket, so any refusal is the server's own.
Linux inotify on the workspace shows which files the server process opened.

Pass line: before the hold the server answers a tool read, a resource read and a prompt; with a hold
triggered through the control CLI it refuses all three and opens no workspace file, leaving no lease
for review; after signed clearance the same server process answers all three again.
"""
import asyncio
import ctypes
import ctypes.util
from dataclasses import asdict
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, time
import unittest
from uuid import uuid4

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

from xenteck.governance import ControlCommand, HoldCoordinator

TOKEN = "fixed-synthetic-token-for-loopback-only"
IN_OPEN = 0x20


class Opens:
    """Linux inotify on one directory: the names of files opened in it since the last read."""

    def __init__(self, directory):
        self.libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        self.fd = self.libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if self.fd < 0 or self.libc.inotify_add_watch(self.fd, os.fsencode(directory), IN_OPEN) < 0:
            raise OSError(ctypes.get_errno(), "inotify unavailable")

    def take(self):
        names = []
        while True:
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                return names
            offset = 0
            while offset < len(data):
                _, mask, _, size = struct.unpack_from("iIII", data, offset)
                name = data[offset + 16:offset + 16 + size].rstrip(b"\0").decode()
                if mask & IN_OPEN and name:
                    names.append(name)
                offset += 16 + size

    def close(self):
        os.close(self.fd)


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


@unittest.skipUnless(Ed25519PrivateKey is not None, "optional approval extra required")
@unittest.skipUnless(sys.platform.startswith("linux"), "uses Linux inotify")
class HttpServerHoldProcess(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from xenteck import mcp_http  # noqa: F401
        except ImportError:
            self.skipTest("optional MCP SDK required")
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        (self.workspace / "note.txt").write_text("synthetic page")
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text(json.dumps({"resources": {"manual": "note.txt"},
                                            "prompts": {"help": {"path": "note.txt", "parameters": []}}}))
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
        self.env = {key: value for key, value in os.environ.items() if key != "XENTECK_GOVERNANCE_CONFIG"}

    def control(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "governance-control", "--config",
                               str(self.config), *args], env=self.env, capture_output=True, timeout=20, text=True)

    def submit(self, action, detail, key):
        generation = json.loads(self.control("status").stdout)["generation"]
        command = ControlCommand(self.system, generation, action, detail, uuid4().hex, int(time()) + 45)
        path = self.config.parent / (command.command + ".json")
        path.touch(mode=0o600)
        path.write_text(json.dumps({"command": asdict(command),
                                    "signature": self.keys[key].sign(command.signable()).hex()}))
        return self.control("submit", str(path)).returncode

    def serve(self):
        port = free_port()
        env = {**self.env, "XENTECK_GOVERNANCE_CONFIG": str(self.config), "XENTECK_MCP_TOKEN": TOKEN}
        server = subprocess.Popen([sys.executable, "-m", "xenteck.mcp_http", "--workspace", str(self.workspace),
                                   "--port", str(port), "--catalog", str(self.catalog)],
                                  env=env, cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop():
            server.terminate()
            try:
                server.wait(10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(10)
        self.addCleanup(stop)
        deadline = monotonic() + 20
        while monotonic() < deadline:
            if server.poll() is not None:
                self.fail("the HTTP MCP server exited before it listened")
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                return server, port
            except OSError:
                pass
        self.fail("the HTTP MCP server never listened")

    async def answers(self, peer, policy):
        tool = await peer.call("read_text", {"path": "note.txt"})
        resource = await peer.reference(policy, "read", "manual")
        prompt = await peer.reference(policy, "prompt", "help", {})
        # The prompt arrives behind the server's fixed untrusted-reference banner.
        return ["".join(part.text for part in tool.content), resource["text"],
                prompt["text"].rpartition("\n\n")[2]]

    async def test_enrolled_http_server_process_refuses_every_request_kind_during_a_hold(self):
        """An enrolled HTTP MCP server process refused tool, resource and prompt requests during a hold and served them again after signed clearance"""
        from xenteck.mcp_http import HttpReadPeer
        from xenteck.mcp_reference import ReferencePolicy
        server, port = self.serve()
        opens = Opens(self.workspace)
        self.addCleanup(opens.close)
        # The client is not enrolled (no XENTECK_GOVERNANCE_CONFIG here): any refusal is the server's.
        self.assertNotIn("XENTECK_GOVERNANCE_CONFIG", os.environ)
        peer = HttpReadPeer(f"http://127.0.0.1:{port}/mcp", TOKEN)
        policy = ReferencePolicy(frozenset({"manual"}), frozenset({"help"}))

        self.assertEqual(await self.answers(peer, policy), ["synthetic page"] * 3)
        self.assertIn("note.txt", opens.take())

        self.assertEqual(self.submit("trigger", "required_unanimity_failed", 0), 0)
        outcomes = {}
        for name, request in (("tool", lambda: peer.call("read_text", {"path": "note.txt"})),
                              ("resource", lambda: peer.reference(policy, "read", "manual")),
                              ("prompt", lambda: peer.reference(policy, "prompt", "help", {}))):
            try:
                answer = await request()
            except ValueError as refused:
                outcomes[name] = ("refused", "synthetic page" in str(refused))
            else:
                outcomes[name] = ("served", repr(answer)[:80])
        self.assertEqual(outcomes, dict.fromkeys(("tool", "resource", "prompt"), ("refused", False)))
        self.assertEqual(opens.take(), [])
        self.assertIsNone(server.poll())
        held = json.loads(self.control("status").stdout)
        self.assertEqual((held["cause"], held["blocking"]), ("required_unanimity_failed", []))

        self.assertEqual(self.submit("clear", "human_clearance", 1), 0)
        self.assertEqual(await self.answers(peer, policy), ["synthetic page"] * 3)
        self.assertIn("note.txt", opens.take())
        self.assertIsNone(server.poll())
        state = json.loads(self.control("status").stdout)
        self.assertEqual((state["cause"], state["generation"], state["blocking"]), (None, 2, []))
        print("An enrolled HTTP MCP server process refused tool, resource and prompt requests during "
              "a hold and served them again after signed clearance")


if __name__ == "__main__":
    unittest.main()
