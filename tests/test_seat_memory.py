"""Seat memory: a note one task saves is found by a later task in the same workspace only."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck import seat_memory
from xenteck.seat_memory import FORGET, MAX_NOTE, SAVE, SCOPE, SEARCH, SeatMemory
from xenteck.state import State
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT, SCOPE)
DONE = (ModelEvent("text", text="finished"), ModelEvent("done"))


def call(name, **arguments):
    return ModelEvent("tool", call=ToolCall(name, arguments))


class SeatMemoryTools(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.ledger = Ledger(self.root / "ledger.sqlite")
        self.spaces = {}

    def workspace(self, name):
        if name not in self.spaces:
            (self.root / name).mkdir()
            self.spaces[name] = Workspace(self.root / name)
        return self.spaces[name]

    def run_task(self, script, *, space="work", scopes=OPEN, prompt="do the work"):
        ws = self.workspace(space)
        provider = ScriptedProvider(script)
        engine = Engine(self.ledger, ProviderRegistry({"fixture": provider}),
                        Broker([*ws.specs(), *SeatMemory(self.ledger, ws.identity()).specs()]),
                        workspace=ws.identity())
        task = self.ledger.create(prompt, scopes=scopes, workspace=ws.identity(), profile="fixture", max_turns=20)
        row = asyncio.run(engine.run(task))
        results = [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_result"]
        denied = [e["payload"] for e in self.ledger.events(task) if e["kind"] == "tool_denied"]
        return row, results, denied, provider

    @staticmethod
    def content(result):
        return json.loads(result["content"])

    def test_a_note_saved_by_one_task_is_found_by_a_later_task(self):
        row, saved, _, _ = self.run_task({0: (call(SAVE, text="The billing service listens on port 8123."),
                                              ModelEvent("done")), 1: DONE})
        self.assertEqual((row["state"], saved[0]["status"]), ("COMPLETE", "ok"))
        note = self.content(saved[0])["note"]
        row, found, _, provider = self.run_task({0: (call(SEARCH, query="billing port"), ModelEvent("done")), 1: DONE},
                                                prompt="which port does billing use?")
        self.assertEqual(row["state"], "COMPLETE")
        [hit] = self.content(found[0])["notes"]
        self.assertEqual((hit["note"], hit["text"]), (note, "The billing service listens on port 8123."))
        self.assertTrue(hit["from"].startswith("seat task "))
        # Nobody carried it over: the later task's first view holds no trace of the note.
        self.assertNotIn("8123", json.dumps(provider.observations[0]))
        print("A note one seat task saved was found by a later task in the same workspace")

    def test_another_workspace_and_operator_notes_stay_out_of_view(self):
        self.run_task({0: (call(SAVE, text="alpha secret plan"), ModelEvent("done")), 1: DONE})
        State(self.ledger).remember("ops", "operator", "alpha operator note", workspace=self.workspace("work").identity())
        _, found, _, _ = self.run_task({0: (call(SEARCH, query="alpha"), ModelEvent("done")), 1: DONE}, space="other")
        self.assertEqual(self.content(found[0]), {"notes": [], "more": False})
        _, found, _, _ = self.run_task({0: (call(SEARCH, query="alpha"), ModelEvent("done")), 1: DONE})
        self.assertEqual([hit["text"] for hit in self.content(found[0])["notes"]], ["alpha secret plan"])
        print("Seat notes stayed in their own workspace and operator notes were never shown to the seat")

    def test_more_matching_words_come_first_then_newer_and_empty_lists_newest(self):
        memory = SeatMemory(self.ledger, self.workspace("work").identity())
        ticks = iter(range(100, 200))
        memory.state.clock = lambda: next(ticks)
        for text in ("deploy uses port 9000", "deploy notes", "port only", "unrelated"):
            asyncio.run(memory.save(text))
        found = asyncio.run(memory.search("Deploy PORT"))
        self.assertEqual([hit["text"] for hit in found["notes"]], ["deploy uses port 9000", "port only", "deploy notes"])
        newest = asyncio.run(memory.search())
        self.assertEqual(newest["notes"][0]["text"], "unrelated")
        self.assertEqual(len(newest["notes"]), 4)

    def test_bounds_forget_and_the_workspace_limit(self):
        memory = SeatMemory(self.ledger, self.workspace("work").identity())
        for bad in ("", "   ", "x" * (MAX_NOTE + 1), "nul\0byte", 7):
            with self.assertRaises(ValueError):
                asyncio.run(memory.save(bad))
        for bad in ("a" * 201, "nul\0"):
            with self.assertRaises(ValueError):
                asyncio.run(memory.search(bad))
        for bad in ("", "../x", "A" * 32, "0" * 31):
            with self.assertRaises(ValueError):
                asyncio.run(memory.forget(bad))
        note = asyncio.run(memory.save("keep this"))["note"]
        self.assertEqual(asyncio.run(memory.forget(note)), {"note": note, "forgotten": True})
        self.assertEqual(asyncio.run(memory.forget(note)), {"note": note, "forgotten": False})
        original = seat_memory.MAX_NOTES
        seat_memory.MAX_NOTES = 2
        self.addCleanup(setattr, seat_memory, "MAX_NOTES", original)
        asyncio.run(memory.save("one"))
        asyncio.run(memory.save("two"))
        with self.assertRaisesRegex(ValueError, "forget some first"):
            asyncio.run(memory.save("three"))
        with self.assertRaises(ValueError):
            SeatMemory(self.ledger, "")

    def test_without_the_seat_memory_scope_the_tools_are_refused(self):
        row, results, denied, _ = self.run_task({0: (call(SAVE, text="should not save"), ModelEvent("done")), 1: DONE},
                                                scopes=("files:read",))
        self.assertEqual(results, [])
        self.assertEqual(denied[0]["reason"], "not granted by policy")
        self.assertEqual(State(self.ledger).count("seat", workspace=self.workspace("work").identity()), 0)

    def test_the_command_line_seat_offers_the_tools_and_the_open_seat_scope(self):
        ws = self.workspace("work")
        _, engine = build_runtime(self.root / "cli.sqlite", ws, None, seat_budget="open")
        self.assertTrue({SAVE, SEARCH, FORGET} <= set(engine.broker.specs))
        self.assertIn(SCOPE, open_seat_scopes(engine))
        _, bare = build_runtime(self.root / "bare.sqlite", None, None)
        self.assertFalse({SAVE, SEARCH, FORGET} & set(bare.broker.specs))


if __name__ == "__main__":
    unittest.main()
