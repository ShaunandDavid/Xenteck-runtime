"""Observe the real local HTTP adapter against anonymous synthetic peers."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ProviderRegistry
from xenteck.ollama import OllamaProvider
from xenteck.policy import Broker
from xenteck.workspace import Workspace


def proposed():
    return json.dumps({"done": True, "message": {"tool_calls": [{"function": {
        "name": "xt_" + b"file.write".hex(),
        "arguments": {"path": "result.txt", "text": "fixture exact bytes"},
    }}]}}).encode() + b"\n"


def final():
    return b'{"done":true,"message":{"content":"fixture complete"}}\n'


def fixed(data, declared=None):
    size = len(data) if declared is None else declared
    return f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\nConnection: close\r\n\r\n".encode() + data


def chunked(data, finish=True):
    return (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            + f"{len(data):x}\r\n".encode() + data + b"\r\n" + (b"0\r\n\r\n" if finish else b""))


@unittest.skipUnless(os.getenv("XENTECK_OLLAMA_SOCKET_TEST") == "1", "requires synthetic loopback sockets")
class OllamaTransport(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.workspace = Workspace(root)
        self.identity = self.workspace.identity()
        self.result = root / "result.txt"
        self.ledger = Ledger(root / "state.sqlite")

    @asynccontextmanager
    async def fixture(self, responses, *, hang=False, pulse=False):
        requests, errors, handlers = [], [], set()
        sent, disconnected = asyncio.Event(), asyncio.Event()
        pulses = []

        async def handle(reader, writer):
            handlers.add(asyncio.current_task())
            try:
                inbound = await reader.readuntil(b"\r\n\r\n")
                route, *headers = inbound.decode("ascii").split("\r\n")
                fields = dict(line.lower().split(": ", 1) for line in headers if line)
                size = int(fields["content-length"])
                self.assertLess(size, 32768)
                body = json.loads(await reader.readexactly(size))
                index = len(requests)
                requests.append((route, fields, body))
                writer.write(responses[index])
                await writer.drain()
                sent.set()
                if hang:
                    # Observe peer shutdown independently of the engine. This
                    # response advertised more bytes and would otherwise wait.
                    watching = asyncio.create_task(reader.read())
                    try:
                        while pulse and not watching.done():
                            complete, _ = await asyncio.wait({watching}, timeout=0.08)
                            if not complete:
                                writer.write(b" ")
                                await writer.drain()
                                pulses.append(1)
                        self.assertEqual(await watching, b"")
                    finally:
                        watching.cancel()
                        await asyncio.gather(watching, return_exceptions=True)
                    disconnected.set()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                errors.append(exc)
                sent.set()
            finally:
                writer.close()
                await writer.wait_closed()
                handlers.discard(asyncio.current_task())

        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            yield port, requests, sent, disconnected, pulses
        finally:
            server.close()
            await server.wait_closed()
            for handler in tuple(handlers):
                handler.cancel()
            await asyncio.gather(*tuple(handlers), return_exceptions=True)
        self.assertFalse(errors, errors)
        for route, fields, body in requests:
            self.assertEqual(route, "POST /api/chat HTTP/1.1")
            self.assertEqual(fields["host"], f"127.0.0.1:{port}")
            for field in ("authorization", "cookie", "proxy-authorization"):
                self.assertNotIn(field, fields)
            self.assertEqual(body["model"], "synthetic-fixture")
            self.assertTrue(body["stream"])
            self.assertFalse(body["think"])

    def engine(self, port, *, timeout=2, wall=5):
        return Engine(self.ledger, ProviderRegistry({
            "fixture": OllamaProvider("synthetic-fixture", port=port, timeout=timeout),
        }), Broker(self.workspace.specs()), workspace=self.identity, wall_seconds=wall)

    def create(self):
        return self.ledger.create("fixed fixture", scopes=("files:write",), workspace=self.identity)

    def unapplied(self, task):
        self.assertFalse(self.result.exists())
        self.assertFalse({e["kind"] for e in self.ledger.events(task)} &
                         {"assistant", "tool_pending", "tool_started", "tool_result", "approval"})

    async def test_cancel_closes_an_incomplete_transport_before_socket_timeout(self):
        async with self.fixture([fixed(proposed(), len(proposed()) + 40)], hang=True) as (
                port, requests, sent, disconnected, _):
            task = self.create()
            running = asyncio.create_task(self.engine(port).run(task))
            try:
                await asyncio.wait_for(sent.wait(), 1)
                self.ledger.cancel(task)
                self.assertEqual((await asyncio.wait_for(running, 1))["state"], "CANCELLED")
                self.unapplied(task)
                await asyncio.wait_for(disconnected.wait(), 0.7)
            finally:
                if not running.done():
                    running.cancel()
                await asyncio.gather(running, return_exceptions=True)
            self.assertEqual(len(requests), 1)

    async def test_provider_and_engine_deadlines_each_close_the_transport(self):
        for mode in ("provider", "engine"):
            with self.subTest(mode=mode):
                async with self.fixture([fixed(proposed(), len(proposed()) + 40)], hang=True) as (
                        port, requests, sent, disconnected, _):
                    task = self.create()
                    timeout, wall = (0.45, 5) if mode == "provider" else (2, 0.45)
                    row = await asyncio.wait_for(self.engine(port, timeout=timeout, wall=wall).run(task), 1.5)
                    self.assertEqual(row["state"], "FAILED")
                    self.assertTrue(sent.is_set())
                    self.unapplied(task)
                    await asyncio.wait_for(disconnected.wait(), 0.7)
                    self.assertEqual(len(requests), 1)

    async def test_continuing_bytes_cannot_extend_the_total_provider_deadline(self):
        async with self.fixture([fixed(proposed(), len(proposed()) + 100)], hang=True, pulse=True) as (
                port, requests, sent, disconnected, pulses):
            task = self.create()
            row = await asyncio.wait_for(self.engine(port, timeout=0.55).run(task), 1.5)
            self.assertTrue(sent.is_set())
            self.assertGreaterEqual(len(pulses), 2)
            self.assertEqual(row["state"], "FAILED")
            self.unapplied(task)
            await asyncio.wait_for(disconnected.wait(), 0.7)
            self.assertEqual(len(requests), 1)
        print("Real local inference deadline closed its socket despite continuing response bytes")

    async def test_valid_fixed_and_chunked_bodies_preserve_approval_and_resume(self):
        for frame in (fixed, chunked):
            with self.subTest(frame=frame.__name__):
                async with self.fixture([frame(proposed()), frame(final())]) as (port, requests, _, _, _):
                    task = self.create()
                    row = await self.engine(port).run(task)
                    self.assertEqual(row["state"], "WAITING_APPROVAL")
                    self.assertFalse(self.result.exists())
                    (operation,) = [e["payload"]["operation"] for e in self.ledger.events(task)
                                    if e["kind"] == "tool_pending"]
                    self.ledger.approve(task, operation, "allow", "fixture operator")
                    self.assertFalse(self.result.exists())
                    self.assertEqual((await self.engine(port).run(task))["state"], "COMPLETE")
                    self.assertEqual(self.result.read_bytes(), b"fixture exact bytes")
                    self.assertEqual(len(requests), 2)
                    self.result.unlink()
        print("Real loopback inference preserved exact approvals over fixed and chunked HTTP")

    async def test_truncated_or_redirected_http_never_commits_a_complete_looking_frame(self):
        data = proposed()
        for response in (
                fixed(data, len(data) + 50), chunked(data, finish=False),
                chunked(data)[:-2], chunked(data, finish=False)[:-2] + b"XX0\r\n\r\n",
                chunked(data, finish=False) + b"-1\r\n",
                b"HTTP/1.1 307 Redirect\r\nLocation: /never\r\nContent-Length: 0\r\n\r\n",
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 4\r\n\r\n0\r\n\r\n"):
            with self.subTest(prefix=response[:26]):
                async with self.fixture([response]) as (port, requests, _, _, _):
                    task = self.create()
                    self.assertEqual((await self.engine(port).run(task))["state"], "FAILED")
                    self.unapplied(task)
                    self.assertEqual(len(requests), 1)
