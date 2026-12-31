"""Seat summary: before older turns leave view, the occupant summarizes them for itself."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProfileLimits, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_summary import (
    FAILED, KIND, MARKER, MAX_FAILURES, REQUEST, SCOPE, attempted_this_turn, latest, pinned, turn_start,
)
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT, SCOPE)
WRITES = 8


def write(turn):
    return (ModelEvent("tool", call=ToolCall("file.write", {"path": f"f{turn}.txt", "text": str(turn) * 600})),
            ModelEvent("done"))


class Seat:
    """A fixture occupant: scripted real turns, and its own answer when asked for a summary."""

    def __init__(self, summary=(ModelEvent("text", text="SUMMARY: wrote the early files; next, finish"),
                                ModelEvent("done")), writes=WRITES):
        self.summary, self.writes, self.calls, self.real = summary, writes, [], 0

    async def generate(self, messages, tools, settings):
        asked = messages[-1] == {"role": "user", "content": REQUEST}
        self.calls.append((asked, list(messages), list(tools)))
        if asked:
            for item in self.summary:
                if isinstance(item, float):
                    await asyncio.sleep(item)
                    continue
                yield item
            return
        turn, self.real = self.real, self.real + 1
        script = write(turn) if turn < self.writes else (ModelEvent("text", text="finished"), ModelEvent("done"))
        for item in script:
            yield item

    def turns(self, asked):
        return [messages for flag, messages, _ in self.calls if flag is asked]


class SeatSummary(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def engine(self, provider, verifier=None, **limits):
        limits = ProfileLimits(**({"context_bytes": 6_000} | limits))
        return Engine(Ledger(self.root / "ledger.sqlite"),
                      ProviderRegistry({"fixture": provider}, profile_limits={"fixture": limits}),
                      Broker(self.ws.specs()), workspace=self.ws.identity(), verifier=verifier)

    def start(self, engine, scopes=OPEN):
        return engine.ledger.create("build it", scopes=scopes, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=50)

    def kinds(self, engine, task, kind):
        return [e["payload"] for e in engine.ledger.events(task) if e["kind"] == kind]

    def test_summary_is_written_before_turns_drop_and_shown_as_data(self):
        seat = Seat()
        engine = self.engine(seat)
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        self.assertEqual(row["turns"], WRITES + 1)  # summary requests are not model turns
        summaries = self.kinds(engine, task, KIND)
        self.assertTrue(summaries)
        self.assertGreater(summaries[0]["through"], 0)
        first = seat.turns(True)[0]
        self.assertIn('"f0.txt"', json.dumps(first))  # the oldest uncovered turn was in view when summarized
        self.assertEqual([tools for asked, _, tools in seat.calls if asked], [[]] * len(summaries))
        last = seat.turns(False)[-1]
        through = latest(engine.ledger.events(task))[0]
        self.assertIn(MARKER.format(through=through) + json.dumps(summaries[-1]["text"]), last[1]["content"])
        self.assertNotIn("SUMMARY:", last[0]["content"])
        self.assertNotIn('"f0.txt"', json.dumps(last[2:]))
        print("The seat summarized its older turns before they left view and kept working from its summary")

    def test_a_failed_summary_falls_back_to_dropping_and_is_tried_once_per_turn(self):
        tool = ModelEvent("tool", call=ToolCall("file.write", {"path": "x.txt", "text": "no"}))
        seat = Seat(summary=(tool, ModelEvent("done")), writes=16)
        engine = self.engine(seat)
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        failed = self.kinds(engine, task, FAILED)
        self.assertEqual([f["code"] for f in failed], ["ValueError"] * MAX_FAILURES)
        self.assertEqual(self.kinds(engine, task, KIND), [])
        self.assertFalse((self.work / "x.txt").exists())
        events = engine.ledger.events(task)
        between = [e["kind"] for e in events if e["kind"] in {"assistant", FAILED}]
        self.assertNotIn([FAILED, FAILED], [between[i:i + 2] for i in range(len(between) - 1)])
        self.assertIn("Older saved turns omitted", seat.turns(False)[-1][0]["content"])

    def test_a_conversation_with_a_picture_in_it_is_summarized_in_words(self):
        """Grandpa's run of 2026-12-31: three summaries in a row broke with KeyError before any request was
        made, because a picture in the history went to the summary request as its name and mark, without its
        bytes. Nine turns then left the model's view with no summary at all."""
        class Shown:
            def record(self, name, payload):
                done = payload.get("status") == "ok" and '"f0.txt"' in payload.get("content", "")
                return [("picture", {"path": "f0.txt", "by": "model", "sha256": "0" * 64, "kind": "image/png"})] if done else []

            async def seen_by(self, profile):
                return True

            def held(self, profile):
                return False

            def hold(self, profile, exc):
                return False

            def shown(self, messages, sees, held=False):
                return [message | {"images": [{"kind": image["kind"], "data": "QUJD"} for image in message["images"]]}
                        if message.get("images") else message for message in messages]
        seat = Seat()
        engine = self.engine(seat)
        engine.pictures = Shown()
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual(self.kinds(engine, task, FAILED), [])
        self.assertTrue(self.kinds(engine, task, KIND))
        first = seat.turns(True)[0]
        self.assertIn("[Picture that you asked to look at: f0.txt]", json.dumps(first))  # named in words
        self.assertFalse([message for asked in seat.turns(True) for message in asked if "images" in message])
        # A real turn is still sent the picture itself, bytes in place.
        with_pictures = [message for asked in seat.turns(False) for message in asked if "images" in message]
        self.assertTrue(with_pictures)
        self.assertEqual({image["data"] for message in with_pictures for image in message["images"]}, {"QUJD"})
        print("A conversation with a picture in it was summarized in words, and a real turn was still sent the picture")

    def test_a_long_summary_is_clipped_and_never_overflows_the_prompt(self):
        seat = Seat(summary=(ModelEvent("text", text="s" * 9_000), ModelEvent("done")))
        engine = self.engine(seat, output_bytes=16_000)
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        stored = self.kinds(engine, task, KIND)[0]
        self.assertEqual((len(stored["text"]), stored.get("clipped")), (8_192, True))
        self.assertIn("[summary clipped to fit this budget]", seat.turns(False)[-1][1]["content"])

    def test_cancelling_during_a_summary_stops_the_task(self):
        seat = Seat(summary=(30.0, ModelEvent("done")))
        engine = self.engine(seat)
        task = self.start(engine)

        async def scenario():
            running = asyncio.create_task(engine.run(task))
            for _ in range(200):
                await asyncio.sleep(0.05)
                if seat.turns(True):
                    break
            engine.ledger.cancel(task)
            return await asyncio.wait_for(running, 10)

        self.assertEqual(asyncio.run(scenario())["state"], "CANCELLED")
        self.assertEqual(self.kinds(engine, task, FAILED), [])
        self.assertEqual(self.kinds(engine, task, KIND), [])

    def test_without_the_scope_nothing_changes(self):
        seat = Seat()
        engine = self.engine(seat)
        task = self.start(engine, scopes=("files:read", "files:write", OPEN_SEAT))
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual(seat.turns(True), [])
        self.assertEqual(len(seat.calls), WRITES + 1)
        for workspace in (self.ws, None):
            _, runtime = build_runtime(self.root / f"r{workspace is None}.sqlite", workspace, None)
            self.assertIn(SCOPE, open_seat_scopes(runtime))

    def test_context_is_rebuilt_identically_and_the_verifier_never_sees_the_summary(self):
        answers = []

        async def verifier(row, events):
            answers.append(next(e["payload"]["content"] for e in reversed(events) if e["kind"] == "assistant"))
            return True

        engine = self.engine(Seat(), verifier=verifier)
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual(answers, ["finished"])
        row, events = engine.ledger.get(task), engine.ledger.events(task)
        self.assertEqual(engine.context(row, events, 6_000), engine.context(row, events, 6_000))

    def test_helpers(self):
        turn = [{"kind": "assistant", "payload": {}}, {"kind": "tool_pending", "payload": {}}]
        events = turn + [{"kind": KIND, "payload": {"through": 1, "text": "t"}}] + turn
        self.assertEqual((turn_start(events, 0), turn_start(events, 1), turn_start(events, 2)), (0, 3, 5))
        self.assertEqual(latest(events), (1, "t"))
        self.assertEqual(latest([]), (0, None))
        self.assertFalse(attempted_this_turn(events))
        self.assertTrue(attempted_this_turn(events + [{"kind": FAILED, "payload": {}}]))
        self.assertEqual(pinned(events, 600), "")  # no room: left out rather than overflow


if __name__ == "__main__":
    unittest.main()
