"""The seat's working brief and its one nudge (run plan v7, item 6, B1).

Pass line: "Working brief: an open-seat task started with the seat's brief (its room, its tool
families, how to work, when to stop and the untrusted-output sentence) inside the small-context
budget; every other task kept the one sentence; a text-only first answer was asked once to use the
tools, the seat then did the work, and a second text-only answer was taken as final."

The seat is built as the command line builds it (the seat acceptance rig: open budget, light-room
shell, every seat option on) and a scripted model works through the real engine; the model records
the messages it was sent, so the tests read exactly what a model would read.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import seat_acceptance  # noqa: E402
from seat_acceptance import call, say  # noqa: E402

from xenteck import seat_brief  # noqa: E402
from xenteck.models import OPEN_SEAT_LIMITS, fitted_limits  # noqa: E402

WINDOW = 16_384  # the small-context profile the runtime is tested with (test_model_window.py)


class Recording(seat_acceptance.Seat):
    """The rig's scripted model, keeping every request's messages."""

    def __init__(self, scripts):
        super().__init__(scripts)
        self.seen = []

    async def generate(self, messages, tools, settings):
        self.seen.append(json.loads(json.dumps(messages)))
        async for event in super().generate(messages, tools, settings):
            yield event


class Units(unittest.TestCase):
    def test_the_brief_names_each_family_once_in_the_order_offered(self):
        text = seat_brief.brief(["file.read", "shell.run", "file.write", "mcp.peer.tool", "newthing.go"],
                                seat_brief.LIGHT_ROOM)
        self.assertIn("file (read, search, list and change workspace files); shell (run commands and long jobs); "
                      "mcp (the operator's MCP peers); newthing.", text)
        self.assertTrue(text.startswith(seat_brief.SEAT + " " + seat_brief.LIGHT_ROOM))
        self.assertTrue(text.endswith(seat_brief.UNTRUSTED))

    def test_the_room_line_never_names_a_room_it_was_not_told(self):
        self.assertEqual(seat_brief.room_line(None), seat_brief.NO_SHELL)

        class OtherShell:
            pass

        self.assertIsNone(seat_brief.room_line(OtherShell()))
        other = OtherShell()
        other.brief_room = "Room: solid."
        self.assertEqual(seat_brief.room_line(other), "Room: solid.")
        self.assertNotIn("Room:", seat_brief.brief(["file.read"], None))


class SolidRoomLine(unittest.TestCase):
    """The solid room (--seat-room) states its own room line; building the runtime contacts no room."""

    def test_the_solid_room_names_itself_and_its_network_never_the_light_room(self):
        from xenteck.cli import build_runtime
        from xenteck.workspace import Workspace
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys = root / "keys"
            keys.mkdir(mode=0o700)
            (keys / "known-host").write_text("[127.0.0.1]:2222 ssh-ed25519 AAAA\n")
            (keys / "client").write_text("not a key\n")
            (keys / "client").chmod(0o600)
            (root / "work").mkdir()
            lines = {}
            for network in ("open", "closed"):
                settings = keys / f"room-{network}.json"
                settings.write_text(json.dumps({"host": "127.0.0.1", "port": 2222, "user": "room",
                                                "known_hosts": str(keys / "known-host"),
                                                "identity": str(keys / "client"), "test_room": True,
                                                "network": network}))
                settings.chmod(0o600)
                _, engine = build_runtime(root / f"{network}.sqlite", Workspace(root / "work"), seat_budget="open",
                                          seat_room=str(settings))
                lines[network] = engine.room
        self.assertTrue(lines["open"].startswith("Room: solid. Your shell runs Bash on a separate Linux machine"))
        self.assertIn("each command waits for the operator's approval", lines["open"])
        self.assertIn("its network is closed", lines["closed"])
        for line in lines.values():
            self.assertNotIn("container", line)
            self.assertNotEqual(line, seat_brief.LIGHT_ROOM)


@unittest.skipUnless(sys.platform == "linux" and os.getuid() != 0,
                     "the seat runs only on Linux and its shell refuses to run as root")
class SeatBrief(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.rig = seat_acceptance.Rig(Path(self.tmp.name), git=False)

    def tearDown(self):
        self.rig.close()
        self.tmp.cleanup()

    def run_task(self, prompt, script, *, open_seat=True):
        rig = self.rig
        model = Recording({prompt: script})
        rig.engine.providers._providers[seat_acceptance.PROFILE] = model
        if open_seat:
            task = rig.task(prompt)
        else:
            task = rig.ledger.create(prompt, profile=seat_acceptance.PROFILE, max_turns=8, scopes=["files:read"],
                                     workspace=rig.engine.workspace)
        row = asyncio.run(rig.engine.run(task))
        return task, row, model

    def nudges(self, task):
        return [e for e in self.rig.ledger.events(task) if e["kind"] == seat_brief.NUDGE_EVENT]

    def test_an_open_seat_task_starts_with_the_brief_inside_the_small_context_budget(self):
        task, row, model = self.run_task("brief", {0: [call("file.list", directory=".")], 1: [say("done")]})
        self.assertEqual(row["state"], "COMPLETE", row)
        system = model.seen[0][0]
        self.assertEqual(system["role"], "system")
        text = system["content"]
        self.assertTrue(text.startswith(seat_brief.SEAT + " " + seat_brief.LIGHT_ROOM), text)
        for family in ("file (", "shell (", "plan (", "memory (", "skill (", "checkpoint (", "agent (", "deps ("):
            self.assertIn(family, text)
        self.assertIn(seat_brief.WORK, text)
        self.assertTrue(text.endswith(seat_brief.UNTRUSTED))
        self.assertEqual([m["role"] for m in model.seen[1][:1]], ["system"], "every turn starts with the brief")
        self.assertTrue(model.seen[1][0]["content"].startswith(seat_brief.SEAT))
        # The small-context profile: the brief leaves the history most of the fitted budget.
        catalog = self.rig.engine.broker.catalog(json.loads(self.rig.ledger.get(task)["scopes"]))
        fitted = fitted_limits(OPEN_SEAT_LIMITS, WINDOW, len(json.dumps(catalog).encode()) + 4_096)
        size = len(text.encode())
        self.assertLessEqual(size, 1_536, text)
        self.assertLessEqual(size * 6, fitted.context_bytes, (size, fitted.context_bytes))
        self.brief_bytes = size

    def test_every_other_task_keeps_the_one_sentence(self):
        task, row, model = self.run_task("plain", {0: [say("an answer")]}, open_seat=False)
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual(model.seen[0][0], {"role": "system", "content": seat_brief.UNTRUSTED})
        self.assertEqual(len(model.seen), 1, "a text-only answer outside the open seat is taken at once")
        self.assertEqual(self.nudges(task), [])

    def test_a_reviewer_like_open_seat_without_writes_gets_neither(self):
        rig = self.rig
        model = Recording({"verdict": {0: [say("VERDICT: PASS")]}})
        rig.engine.providers._providers[seat_acceptance.PROFILE] = model
        from xenteck.policy import OPEN_SEAT
        task = rig.ledger.create("verdict", profile=seat_acceptance.PROFILE, max_turns=8,
                                 scopes=["files:read", OPEN_SEAT], workspace=rig.engine.workspace)
        row = asyncio.run(rig.engine.run(task))
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual(model.seen[0][0], {"role": "system", "content": seat_brief.UNTRUSTED})
        self.assertEqual((len(model.seen), self.nudges(task)), (1, []))

    def test_a_text_only_first_answer_is_asked_once_and_the_seat_then_does_the_work(self):
        task, row, model = self.run_task("make notes", {
            0: [say("I would create notes.txt with the word ready.")],
            1: [call("file.write", path="notes.txt", text="ready\n")],
            2: [call("file.read", path="notes.txt")],
            3: [say("Created notes.txt and read it back: it says ready.")]})
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual((self.rig.work / "notes.txt").read_text(), "ready\n")
        self.assertEqual(len(self.nudges(task)), 1)
        second = model.seen[1]
        self.assertEqual(second[-2:], [
            {"role": "assistant", "content": "I would create notes.txt with the word ready."},
            {"role": "user", "content": seat_brief.NUDGE}])
        # The nudge stays where it was asked, after the answer it followed, on every later turn.
        last = model.seen[-1]
        self.assertEqual([m["role"] for m in last[2:4]], ["assistant", "user"])
        self.assertEqual(last[3]["content"], seat_brief.NUDGE)
        self.assertEqual(sum(m["content"] == seat_brief.NUDGE for m in last if m["role"] == "user"), 1)

    def test_a_second_text_only_answer_is_final(self):
        task, row, model = self.run_task("say hello", {0: [say("hello")], 1: [say("hello again")]})
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual(len(model.seen), 2)
        self.assertEqual(len(self.nudges(task)), 1)
        answers = [e["payload"]["content"] for e in self.rig.ledger.events(task) if e["kind"] == "assistant"]
        self.assertEqual(answers, ["hello", "hello again"])

    def test_no_nudge_after_the_seat_has_used_its_tools(self):
        task, row, model = self.run_task("look", {0: [call("file.list", directory=".")], 1: [say("listed")]})
        self.assertEqual(row["state"], "COMPLETE", row)
        self.assertEqual((len(model.seen), self.nudges(task)), (2, []))

    def test_pass_line(self):
        self.test_an_open_seat_task_starts_with_the_brief_inside_the_small_context_budget()
        self.tearDown()
        for name in ("test_every_other_task_keeps_the_one_sentence",
                     "test_a_text_only_first_answer_is_asked_once_and_the_seat_then_does_the_work",
                     "test_a_second_text_only_answer_is_final",
                     "test_a_reviewer_like_open_seat_without_writes_gets_neither"):
            self.setUp()
            getattr(self, name)()
            self.tearDown()
        self.setUp()
        print("Working brief: an open-seat task started with the seat's brief (its room, its tool families, how "
              "to work, when to stop and the untrusted-output sentence) inside the small-context budget; every "
              "other task kept the one sentence; a text-only first answer was asked once to use the tools, the "
              "seat then did the work, and a second text-only answer was taken as final.")


if __name__ == "__main__":
    unittest.main()
