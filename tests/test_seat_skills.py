"""Seat skills: the seat lists and reads project and operator-installed skills as reference text."""
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_skills import LIST, LOAD, SCOPE, SeatSkills
from xenteck.workspace import Workspace

DONE = (ModelEvent("text", text="finished"), ModelEvent("done"))


def call(tool, /, **arguments):
    return ModelEvent("tool", call=ToolCall(tool, arguments))


def skill(folder, name, description, body):
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n{body}\n")


@unittest.skipUnless(hasattr(os, "geteuid"), "needs POSIX")
class SeatSkillTools(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.installed = self.root / "installed"
        self.installed.mkdir(mode=0o700)
        skill(self.installed, "release-notes", "Write release notes the house way", "1. Lead with the change.")
        skill(self.work / "skills", "test-first", "How this project writes tests", "Write the failing test first.")

    def test_the_seat_lists_and_reads_an_installed_skill(self):
        provider = ScriptedProvider({0: (call(LIST), ModelEvent("done")),
                                     1: (call(LOAD, skill="global:release-notes"), ModelEvent("done")), 2: DONE})
        ledger = Ledger(self.root / "ledger.sqlite")
        engine = Engine(ledger, ProviderRegistry({"fixture": provider}),
                        Broker(SeatSkills(self.ws, str(self.installed)).specs()), workspace=self.ws.identity())
        task = ledger.create("write notes", scopes=("files:read", OPEN_SEAT, SCOPE), workspace=self.ws.identity(),
                             profile="fixture", max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        listed, loaded = [json.loads(e["payload"]["content"]) for e in ledger.events(task) if e["kind"] == "tool_result"]
        self.assertEqual(sorted(item["id"] for item in listed["skills"]), ["global:release-notes", "project:test-first"])
        self.assertEqual((loaded["id"], loaded["markdown"].strip(), loaded["untrusted"]),
                         ("global:release-notes", "1. Lead with the change.", True))
        print("The seat listed the operator's installed skills and read one as reference text")

    def test_bad_ids_links_and_open_folders_are_refused(self):
        tools = SeatSkills(self.ws, str(self.installed))
        for bad in ("release-notes", "global:", "other:x", "global:../x", "global:Release", 3):
            with self.assertRaises(ValueError):
                asyncio.run(tools.load(bad))
        with self.assertRaises((OSError, ValueError)):
            asyncio.run(tools.load("global:missing"))
        (self.installed / "linked").symlink_to(self.installed / "release-notes")
        with self.assertRaises((OSError, ValueError)):
            asyncio.run(tools.load("global:linked"))
        shared = self.root / "shared"
        shared.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            SeatSkills(self.ws, str(shared))
        with self.assertRaises(ValueError):
            SeatSkills(self.ws, str(self.work / "skills"))

    def test_the_command_line_seat_offers_skills_and_their_scope(self):
        _, engine = build_runtime(self.root / "a.sqlite", self.ws, None, seat_budget="open",
                                  seat_skills=str(self.installed))
        self.assertTrue({LIST, LOAD} <= set(engine.broker.specs))
        self.assertIn(SCOPE, open_seat_scopes(engine))
        found = asyncio.run(engine.broker.specs[LIST].handler())
        self.assertIn("global:release-notes", [item["id"] for item in found["skills"]])
        with self.assertRaises(ValueError):
            build_runtime(self.root / "b.sqlite", None, None, seat_skills=str(self.installed))


if __name__ == "__main__":
    unittest.main()
