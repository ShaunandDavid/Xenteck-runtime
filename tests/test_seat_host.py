"""Seat host flip: the same flags on every surface, and a model reached through a loopback tunnel."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

from xenteck.cli import build_runtime
from xenteck.ledger import Ledger
from xenteck.ollama import _wire_name
from xenteck.policy import OPEN_SEAT
from xenteck.workspace import Workspace

try:
    from fastapi.testclient import TestClient
    from xenteck.api import create_app
except ImportError:
    TestClient = None


class SeatHostOptions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def test_model_port_points_the_local_model_at_a_tunnel(self):
        _, engine = build_runtime(self.root / "a.sqlite", self.ws, "fixture-model", model_port=11500,
                                  seat_budget="open")
        provider = engine.providers.resolve("local")
        self.assertEqual((provider.port, provider.timeout), (11500, 300))
        _, default = build_runtime(self.root / "b.sqlite", self.ws, "fixture-model")
        self.assertEqual(default.providers.resolve("local").port, 11434)
        with self.assertRaises(ValueError):
            build_runtime(self.root / "c.sqlite", self.ws, None, model_port=11500)
        for bad in (0, 65_536, True):
            with self.assertRaises(ValueError):
                build_runtime(self.root / "d.sqlite", self.ws, "fixture-model", model_port=bad)

    def test_every_surface_accepts_the_same_seat_flags(self):
        flags = ["--seat-budget", "open", "--wall-seconds", "120", "--model-port", "11500"]
        for module in ("xenteck.cli", "xenteck.tui", "xenteck.api"):
            shown = subprocess.run([sys.executable, "-m", module, "--help"], capture_output=True, text=True,
                                   timeout=30)
            for flag in flags[::2]:
                self.assertIn(flag, shown.stdout, module)

    @unittest.skipIf(TestClient is None, "optional API dependencies not installed")
    def test_web_api_starts_an_open_seat_on_the_chosen_budget(self):
        token = "fixture-token-" * 4
        app = create_app(self.root / "api.sqlite", self.work, token, model="fixture-model",
                         allowed_hosts=("testserver",),
                         seat={"seat_budget": "open", "wall_seconds": 120, "model_port": 11500})
        client = TestClient(app)
        headers = {"Authorization": f"Bearer {token}"}
        opened = client.post("/tasks", headers=headers, json={"prompt": "build it", "open_seat": True})
        self.assertEqual(opened.status_code, 201, opened.text)
        plain = client.post("/tasks", headers=headers, json={"prompt": "build it"})
        ledger = Ledger(self.root / "api.sqlite")
        self.assertEqual(json.loads(ledger.get(opened.json()["id"])["scopes"]),
                         sorted(["files:read", "files:write", OPEN_SEAT, "seat:plan", "seat:agents", "seat:messages", "seat:summary", "seat:memory", "seat:skills"]))
        self.assertEqual(json.loads(ledger.get(plain.json()["id"])["scopes"]), ["files:read"])
        self.assertEqual(ledger.get(opened.json()["id"])["profile"], "local")


class _FakeOllama(BaseHTTPRequestHandler):
    """Stands in for Ollama on the far side of an SSH tunnel: one write, then a reply."""
    requests = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(body)
        if len(type(self).requests) == 1:
            message = {"content": "", "tool_calls": [{"function": {
                "name": _wire_name("file.write"), "arguments": {"path": "made.txt", "text": "from the tunnel"}}}]}
        else:
            message = {"content": "wrote it"}
        payload = (json.dumps({"done": True, "message": message}) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("XENTECK_OLLAMA_SOCKET_TEST") == "1", "requires synthetic loopback sockets")
class TunnelledModel(unittest.TestCase):
    def test_cli_runs_an_open_seat_against_a_model_on_another_port(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        work = root / "work"
        work.mkdir()
        _FakeOllama.requests = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeOllama)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "--db", str(root / "ledger.sqlite"),
                                 "--workspace", str(work), "--local-model", "fixture-model", "--model-port", str(port),
                                 "--seat-budget", "open", "start", "--open-seat", "Write the file"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["state"], "COMPLETE")
        self.assertEqual((work / "made.txt").read_text(), "from the tunnel")
        self.assertEqual(len(_FakeOllama.requests), 2)
        self.assertFalse(_FakeOllama.requests[0]["stream"])
        self.assertGreater(_FakeOllama.requests[0]["options"]["num_ctx"], 8000)
        print("CLI ran an open seat on the open budget against a model reached on another loopback port")


if __name__ == "__main__":
    unittest.main()
