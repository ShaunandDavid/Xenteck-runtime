"""Seat web search: the operator's own loopback search service, approved per query."""
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
import unittest
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

try:
    import httpx
except ImportError:
    httpx = None

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_agents import CALLER, SeatAgents
from xenteck.seat_search import SCOPE, SeatSearch
from xenteck.workspace import Workspace

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
except ImportError:
    Ed25519PrivateKey = None

RESULTS = {"results": [
    {"url": "https://docs.example.org/seat", "title": "Seat <b>notes</b>", "content": "How the seat reads pages."},
    {"url": "http://10.0.0.7/admin", "title": "Private", "content": "never shown"},
    {"url": "https://docs.example.org/seat", "title": "Duplicate", "content": "dropped"},
    {"url": "https://other.example.com/b", "title": "Second", "content": "Another page."},
]}


def call(name, **arguments):
    return (ModelEvent("tool", call=ToolCall(name, arguments)), ModelEvent("done"))


def say(text):
    return (ModelEvent("text", text=text), ModelEvent("done"))


class Seat:
    def __init__(self, script):
        self.script = script

    async def generate(self, messages, tools, settings):
        item = say("child done") if messages[1]["content"] == "CHILD" else self.script.get(settings.prior_turns, say("done"))
        for event in item:
            yield event


class StandIn:
    """A stand-in SearXNG on a real loopback socket; records each request line."""

    def __init__(self, body=RESULTS):
        self.requests, self.body = [], body

    async def serve(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        self.requests.append(head.split(b"\r\n")[0].decode())
        body = json.dumps(self.body).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                     b"Connection: close\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.serve, "127.0.0.1", 0)
        self.origin = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


@unittest.skipIf(httpx is None, "requires httpx (the search extra)")
class SeatSearchTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def engine(self, script, finder, governance=None):
        engine = Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": Seat(script)}),
                        Broker([*self.ws.specs(), finder.spec()]), workspace=self.ws.identity(), governance=governance)
        finder.engine = engine
        return engine

    def test_open_seat_waits_for_approval_then_searches_once(self):
        async def scenario():
            async with StandIn() as service:
                engine = self.engine({0: call("web.search", query="seat browser notes", limit=5), 1: say("found")},
                                     SeatSearch(service.origin))
                task = engine.ledger.create("research", scopes=("files:read", "files:write", OPEN_SEAT, SCOPE),
                                            workspace=self.ws.identity(), profile="fixture", max_turns=5)
                waiting = (await engine.run(task))["state"]
                before = list(service.requests)
                pending = next(e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_pending")
                engine.ledger.approve(task, pending["operation"], "allow", "operator")
                done = (await engine.run(task))["state"]
                result = json.loads([e["payload"] for e in engine.ledger.events(task)
                                     if e["kind"] == "tool_result"][0]["content"])
                return waiting, before, done, list(service.requests), result

        waiting, before, done, requests, result = asyncio.run(scenario())
        self.assertEqual((waiting, before, done), ("WAITING_APPROVAL", [], "COMPLETE"))
        [line] = requests
        query = parse_qs(urlsplit(line.split(" ")[1]).query)
        self.assertEqual(query, {"q": ["seat browser notes"], "format": ["json"]})
        self.assertTrue(result["untrusted"])
        self.assertEqual(result["provider"], "searxng")
        self.assertEqual([(r["source"], r["url"], r["title"]) for r in result["results"]],
                         [("S1", "https://docs.example.org/seat", "Seat notes"),
                          ("S2", "https://other.example.com/b", "Second")])
        print("An open seat waited for the operator before a web search, then sent the approved query once")

    def test_runtime_flag_scopes_and_children(self):
        _, engine = build_runtime(self.root / "rt.sqlite", self.ws, seat_search="http://127.0.0.1:8888")
        spec = engine.broker.specs["web.search"]
        self.assertEqual((spec.scope, spec.risk), (SCOPE, "ask"))
        self.assertIn(SCOPE, open_seat_scopes(engine))
        _, plain = build_runtime(self.root / "rt2.sqlite", self.ws)
        self.assertNotIn(SCOPE, open_seat_scopes(plain))
        for origin in ("http://example.com:8888", "http://localhost:8888", "https://127.0.0.1:8888",
                       "http://10.0.0.1:8888", "http://127.0.0.1"):
            with self.subTest(origin), self.assertRaises(ValueError):
                build_runtime(self.root / "rt3.sqlite", self.ws, seat_search=origin)
        finder = SeatSearch("http://127.0.0.1:9")
        engine = self.engine({0: call("agent.run", prompt="CHILD", turns=2), 1: say("done")}, finder)
        engine.broker.specs["agent.run"] = SeatAgents(engine).spec()
        task = engine.ledger.create("parent", scopes=(OPEN_SEAT, "seat:agents", SCOPE), workspace=self.ws.identity(),
                                    profile="fixture", max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        child = json.loads([e["payload"] for e in engine.ledger.events(task)
                            if e["kind"] == "tool_result"][0]["content"])["task"]
        self.assertNotIn(SCOPE, json.loads(engine.ledger.get(child)["scopes"]))

    def test_bad_queries_are_refused_before_any_request(self):
        async def scenario():
            async with StandIn() as service:
                finder = SeatSearch(service.origin)
                for query, limit in (("", 5), ("   ", 5), ("a\x00b", 5), ("x" * 300, 5), ("ok", 0), ("ok", 9)):
                    with self.subTest(query=query[:10], limit=limit), self.assertRaises(ValueError):
                        await finder.search(query, limit)
                return list(service.requests)

        self.assertEqual(asyncio.run(scenario()), [])

    @unittest.skipIf(Ed25519PrivateKey is None or not hasattr(os, "geteuid"), "requires the approval extra and POSIX")
    def test_hold_committed_before_the_query_stops_it(self):
        control = self.root / "control"
        control.mkdir(mode=0o700)
        system = uuid4().hex
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *[key.public_key().public_bytes_raw() for key in keys])
        generation = gate.open_generation()["generation"]
        command = ControlCommand(system, generation, "trigger", "threshold_reached", uuid4().hex, int(time()) + 45)
        gate.submit(command, keys[0].sign(command.signable()))

        async def scenario():
            async with StandIn() as service:
                finder = SeatSearch(service.origin, type("E", (), {"governance": gate})())
                token = CALLER.set(("task", generation))
                try:
                    with self.assertRaises(GovernanceHeld):
                        await finder.search("seat notes")
                finally:
                    CALLER.reset(token)
                return list(service.requests)

        self.assertEqual(asyncio.run(scenario()), [])
        print("A hold committed before a web search was sent stopped it")


if __name__ == "__main__":
    unittest.main()
