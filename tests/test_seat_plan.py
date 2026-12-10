"""Seat plan: the occupant's own working plan, pinned into every turn even after old turns drop."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_plan import MARKER, NAME, SCOPE, latest, pinned, spec
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT, SCOPE)
DONE = (ModelEvent("text", text="finished"), ModelEvent("done"))


def call(name, **arguments):
    return ModelEvent("tool", call=ToolCall(name, arguments))


class SeatPlan(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def engine(self, provider, **registry):
        return Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": provider}, **registry),
                      Broker([*self.ws.specs(), spec()]), workspace=self.ws.identity())

    def start(self, engine, scopes=OPEN):
        return engine.ledger.create("build it", scopes=scopes, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=50)

    def test_saved_plan_reaches_the_next_turn_as_data(self):
        provider = ScriptedProvider({0: (call(NAME, text="1. write a.txt\n2. check it"), ModelEvent("done")),
                                     1: DONE})
        engine = self.engine(provider)
        self.assertEqual(asyncio.run(engine.run(self.start(engine)))["state"], "COMPLETE")
        system, user = provider.observations[1][:2]
        self.assertEqual(user["role"], "user")
        self.assertIn(MARKER + '"1. write a.txt\\n2. check it"', user["content"])
        self.assertNotIn("write a.txt", system["content"])
        self.assertNotIn(MARKER, provider.observations[0][1]["content"])

    def test_plan_survives_when_older_turns_are_dropped(self):
        writes = {turn: (call("file.write", path=f"f{turn}.txt", text=str(turn) * 600), ModelEvent("done"))
                  for turn in range(1, 9)}
        provider = ScriptedProvider({0: (call(NAME, text="remember: the answer is 42"), ModelEvent("done")),
                                     **writes, 9: DONE})
        engine = self.engine(provider, context_bytes={"fixture": 6_000})
        self.assertEqual(asyncio.run(engine.run(self.start(engine)))["state"], "COMPLETE")
        last = provider.observations[9]
        self.assertIn("Older saved turns omitted", last[0]["content"])
        self.assertFalse(any(m.get("tool_call", {}).get("name") == NAME for m in last if m["role"] == "assistant"))
        self.assertIn("remember: the answer is 42", last[1]["content"])
        print("The seat's saved plan stayed in view after its older turns were dropped")

    def test_latest_ok_update_wins_and_failed_or_unmatched_ones_do_not(self):
        def pending(op, text):
            return {"kind": "tool_pending", "payload": {"name": NAME, "arguments": {"text": text}, "operation": op}}

        def result(op, status="ok"):
            return {"kind": "tool_result", "payload": {"name": NAME, "status": status, "operation": op}}

        self.assertIsNone(latest([]))
        self.assertIsNone(latest([pending("a", "never finished")]))
        events = [pending("a", "first"), result("a"), pending("b", "second"), result("b", "error"),
                  pending("c", "third"), {"kind": "tool_denied", "payload": {"name": NAME}}, result("z")]
        self.assertEqual(latest(events), "first")
        self.assertEqual(latest(events + [pending("d", "fourth"), result("d")]), "fourth")
        clipped = pinned([pending("a", "x" * 8_000), result("a")], 2_000)
        self.assertTrue(clipped.startswith(MARKER))
        self.assertLess(len(clipped), 600)
        self.assertIn("[plan clipped to fit this budget]", clipped)

    def test_a_big_plan_never_pushes_a_long_prompt_past_the_budget(self):
        provider = ScriptedProvider({0: (call(NAME, text="p" * 8_000), ModelEvent("done")), 1: DONE})
        engine = self.engine(provider)
        task = engine.ledger.create("q" * 6_500, scopes=OPEN, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertIn("[plan clipped to fit this budget]", provider.observations[1][1]["content"])
        roomy = pinned([{"kind": "tool_pending", "payload": {"name": NAME, "arguments": {"text": "p" * 8_000},
                                                            "operation": "a"}},
                        {"kind": "tool_result", "payload": {"name": NAME, "status": "ok", "operation": "a"}}],
                       8_000, 1_000)
        self.assertIn("[plan clipped to fit this budget]", roomy)

    def test_only_open_seats_get_the_plan(self):
        provider = ScriptedProvider({0: (call(NAME, text="sneak"), ModelEvent("done")), 1: DONE})
        engine = self.engine(provider)
        task = self.start(engine, scopes=("files:read",))
        asyncio.run(engine.run(task))
        kinds = [e["kind"] for e in engine.ledger.events(task)]
        self.assertNotIn("tool_result", kinds)
        _, runtime = build_runtime(self.root / "b.sqlite", self.ws, None)
        self.assertIn(NAME, runtime.broker.specs)
        self.assertIn(SCOPE, open_seat_scopes(runtime))
        _, bare = build_runtime(self.root / "c.sqlite", None, None)
        self.assertNotIn(NAME, bare.broker.specs)


if __name__ == "__main__":
    unittest.main()
