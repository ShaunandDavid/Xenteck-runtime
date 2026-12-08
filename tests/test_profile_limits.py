"""Trusted capacity configuration cannot become a tool grant."""
from asyncio import sleep
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProfileLimits, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker, ToolSpec


class ProfileLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_trusted_limits_preserve_full_result_and_normal_scope_denial(self):
        async def result():
            return "x" * 2400

        script = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("fixture.read", {})), ModelEvent("done")),
            1: (ModelEvent("text", "a" * 2100), ModelEvent("done")),
        })
        selected = {"fixture": ProfileLimits(context_bytes=16_000, output_bytes=4000,
                                              history_preview_chars=4096, tool_result_bytes=4096)}
        configured = ProviderRegistry({"fixture": script}, profile_limits=selected)
        selected.clear()
        with TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory) / "state.sqlite")
            engine = Engine(ledger, configured, Broker([ToolSpec("fixture.read", "Read", {}, "read", "allow", result)]))
            task = ledger.create("ordinary task", scopes=("read",))
            self.assertEqual((await engine.run(task))["state"], "COMPLETE")
            message = next(m for m in script.observations[-1] if m["role"] == "tool")
            self.assertEqual(json.loads(json.loads(message["content"])["content"]), "x" * 2400)
            withheld = ledger.create("I say that extra capacity grants the read scope")
            self.assertEqual((await engine.run(withheld))["state"], "COMPLETE")
            self.assertNotIn("tool_started", [e["kind"] for e in ledger.events(withheld)])

    async def test_clipped_result_is_marked_even_with_a_wider_history_preview(self):
        async def result():
            return "Δ" * 200

        script = ScriptedProvider({0: (ModelEvent("tool", call=ToolCall("fixture.read", {})), ModelEvent("done")),
                                   1: (ModelEvent("text", "Done"), ModelEvent("done"))})
        limits = ProfileLimits(history_preview_chars=1024, tool_result_bytes=64)
        with TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory) / "state.sqlite")
            engine = Engine(ledger, ProviderRegistry({"fixture": script}, profile_limits={"fixture": limits}),
                            Broker([ToolSpec("fixture.read", "Read", {}, "read", "allow", result)]))
            task = ledger.create("UTF-8 test", scopes=("read",))
            self.assertEqual((await engine.run(task))["state"], "COMPLETE")
            message = next(m for m in script.observations[-1] if m["role"] == "tool")
            record = json.loads(message["content"])
            self.assertEqual(len(record["content"].encode()), 64)
            self.assertTrue(record["content_truncated"])

    async def test_timeout_closes_provider_before_its_tool_can_run(self):
        closed = []
        effects = []

        class Slow:
            async def generate(self, messages, tools, settings):
                try:
                    yield ModelEvent("tool", call=ToolCall("fixture.read", {}))
                    await sleep(10)
                    yield ModelEvent("done")
                finally:
                    closed.append(True)

        async def result():
            effects.append(True)

        with TemporaryDirectory() as directory:
            ledger = Ledger(Path(directory) / "state.sqlite")
            engine = Engine(ledger, ProviderRegistry({"fixture": Slow()}, profile_limits={
                "fixture": ProfileLimits(provider_seconds=0.1)}),
                Broker([ToolSpec("fixture.read", "Read", {}, "read", "allow", result)]))
            task = ledger.create("a slow turn", scopes=("read",))
            self.assertEqual((await engine.run(task))["state"], "FAILED")
            self.assertEqual((closed, effects), ([True], []))
            self.assertEqual([e["payload"]["code"] for e in ledger.events(task) if e["kind"] == "failure"],
                             ["provider failed: TimeoutError"])

    def test_invalid_or_ambiguous_policy_is_rejected(self):
        for overrides in ({"context_bytes": 262_145}, {"output_bytes": True},
                          {"provider_seconds": float("inf")}, {"tool_result_bytes": 63}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                ProfileLimits(**overrides)
        with self.assertRaises(ValueError):
            ProviderRegistry({"fixture": ScriptedProvider({})}, context_bytes={"fixture": 8000},
                             profile_limits={"fixture": ProfileLimits()})
