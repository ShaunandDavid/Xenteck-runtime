"""Seat checkpoints: save the visible workspace and rewind it, without following links."""
import asyncio
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import main as cli_main, open_seat_scopes, build_runtime
from xenteck.engine import Engine, exclusively
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.seat_agents import SeatAgents
from xenteck.seat_checkpoints import CheckpointError, Checkpoints, SCOPE
from xenteck.workspace import Workspace

OPEN = ("files:read", "files:write", OPEN_SEAT, SCOPE)


def call(name, **arguments):
    return (ModelEvent("tool", call=ToolCall(name, arguments)), ModelEvent("done"))


def say(text):
    return (ModelEvent("text", text=text), ModelEvent("done"))


class Seat:
    def __init__(self, script):
        self.script = script

    async def generate(self, messages, tools, settings):
        for event in self.script.get(settings.prior_turns, say("done")):
            yield event


def tree(root):
    out = {}
    for path in sorted(Path(root).rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            out[rel] = ("link", os.readlink(path))
        elif path.is_dir():
            out[rel] = ("dir",)
        elif path.is_file():
            out[rel] = ("file", path.read_bytes(), path.stat().st_mode & 0o777)
        else:
            out[rel] = ("special",)
    return out


@unittest.skipUnless(hasattr(os, "mkfifo"), "requires POSIX")
class SeatCheckpoints(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.store_dir = self.root / "checkpoints"

    def store(self):
        return Checkpoints(self.store_dir, self.ws)

    def fill(self):
        (self.work / "src").mkdir()
        (self.work / "src" / "app.py").write_text("print('v1')\n")
        (self.work / "run.sh").write_text("#!/bin/sh\n")
        (self.work / "run.sh").chmod(0o755)
        (self.work / "empty").mkdir()
        os.symlink("src/app.py", self.work / "app-link")
        (self.work / ".git").mkdir()
        (self.work / ".git" / "HEAD").write_text("ref: main\n")
        (self.work / ".env").write_text("SECRET=1\n")

    def test_restore_puts_the_visible_workspace_back_exactly(self):
        self.fill()
        store = self.store()
        before = tree(self.work)
        self.assertEqual(store.save("t1", "start")["id"], 0)
        (self.work / "src" / "app.py").write_text("print('v2')\n")
        (self.work / "run.sh").chmod(0o644)
        (self.work / "src" / "new.py").write_text("x = 1\n")
        (self.work / "added" / "deep").mkdir(parents=True)
        (self.work / "added" / "deep" / "f.txt").write_text("f")
        (self.work / "empty").rmdir()
        (self.work / "app-link").unlink()
        os.symlink("/etc/passwd", self.work / "app-link")
        (self.work / ".git" / "HEAD").write_text("ref: other\n")  # hidden: never rewound
        (self.work / ".env").write_text("SECRET=2\n")
        os.mkfifo(self.work / "pipe")  # special: left alone
        result = asyncio.run(store.restore("t1", 0))
        after = tree(self.work)
        self.assertEqual(after.pop("pipe"), ("special",))
        self.assertEqual(after.pop(".git/HEAD")[1], b"ref: other\n")
        self.assertEqual(after.pop(".env")[1], b"SECRET=2\n")
        before.pop(".git/HEAD"), before.pop(".env")
        self.assertEqual(after, before)
        self.assertGreater(result["removed"], 0)
        print("A checkpoint rewound the visible workspace exactly and left hidden and special files alone")

    def test_restore_never_writes_through_a_planted_link(self):
        (self.work / "a").mkdir()
        (self.work / "a" / "b.txt").write_text("inside")
        outside = self.root / "outside"
        outside.mkdir()
        store = self.store()
        store.save("t1", "start")
        (self.work / "a" / "b.txt").unlink()
        (self.work / "a").rmdir()
        os.symlink(outside, self.work / "a")
        asyncio.run(store.restore("t1", 0))
        self.assertFalse((self.work / "a").is_symlink())
        self.assertEqual((self.work / "a" / "b.txt").read_text(), "inside")
        self.assertEqual(list(outside.iterdir()), [])

    def test_a_damaged_save_restores_nothing(self):
        (self.work / "f.txt").write_text("one")
        store = self.store()
        store.save("t1", "start")
        (self.work / "f.txt").write_text("two")
        (self.work / "g.txt").write_text("new")
        [blob] = list((self.store_dir / "objects").iterdir())
        blob.write_bytes(b"tampered")
        with self.assertRaises(CheckpointError):
            asyncio.run(store.restore("t1", 0))
        self.assertEqual((self.work / "f.txt").read_text(), "two")
        self.assertTrue((self.work / "g.txt").exists())

    def test_store_refuses_the_workspace_and_other_workspaces(self):
        with self.assertRaises(ValueError):
            Checkpoints(self.work / "cp", self.ws)
        store = self.store()
        store.save("t1", "start")
        other = self.root / "other"
        other.mkdir()
        with self.assertRaises(CheckpointError):
            Checkpoints(self.store_dir, Workspace(other)).entries("t1")
        with self.assertRaises(ValueError):
            store.entries("../t1")

    def engine(self, script, store):
        engine = Engine(Ledger(self.root / "ledger.sqlite"), ProviderRegistry({"fixture": Seat(script)}),
                        Broker([*self.ws.specs(), *store.specs()]), workspace=self.ws.identity())
        store.ledger = engine.ledger
        engine.starts.append(store.start)
        return engine

    def test_seat_saves_and_restores_its_own_checkpoint(self):
        (self.work / "keep.txt").write_text("original")
        store = self.store()
        engine = self.engine({
            0: call("file.write", path="good.txt", text="good"),
            1: call("checkpoint.save", label="good state"),
            2: call("file.write", path="keep.txt", text="broken"),
            3: call("file.write", path="bad.txt", text="bad"),
            4: call("checkpoint.restore", id=1),
            5: say("rewound"),
        }, store)
        task = engine.ledger.create("try it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=10)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual((self.work / "keep.txt").read_text(), "original")
        self.assertEqual((self.work / "good.txt").read_text(), "good")
        self.assertFalse((self.work / "bad.txt").exists())
        self.assertEqual([row["label"] for row in store.listing(task)], ["start", "good state"])
        results = [e["payload"] for e in engine.ledger.events(task) if e["kind"] == "tool_result"]
        self.assertTrue(all(r["status"] == "ok" for r in results))
        print("The seat saved a checkpoint, broke the workspace, and restored its checkpoint")
        return engine, task

    def test_operator_rewinds_a_finished_task_to_its_start(self):
        umask = os.umask(0o022)  # the CLI sets a private umask for its process; restore ours after
        os.umask(umask)
        self.addCleanup(os.umask, umask)
        engine, task = self.test_seat_saves_and_restores_its_own_checkpoint()
        args = ["--db", str(self.root / "ledger.sqlite"), "--workspace", str(self.work),
                "--checkpoint-dir", str(self.store_dir)]
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli_main([*args, "checkpoints", task]), 0)
        self.assertEqual(len(json.loads(out.getvalue())["checkpoints"]), 2)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli_main([*args, "rewind", task]), 0)
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["keep.txt"])
        with exclusively(self.root / "ledger.sqlite", task):  # a running worker blocks a rewind
            with self.assertRaises(SystemExit):
                with redirect_stdout(io.StringIO()):
                    cli_main([*args, "rewind", task])
        print("The operator rewound a finished task's workspace to its start")

    def test_a_workspace_too_large_to_checkpoint_fails_before_the_first_turn(self):
        for n in range(5):
            (self.work / f"f{n}.txt").write_text("x")
        store = self.store()
        engine = self.engine({0: call("file.write", path="new.txt", text="x")}, store)
        task = engine.ledger.create("try it", scopes=OPEN, workspace=self.ws.identity(), profile="fixture")
        with patch("xenteck.seat_checkpoints.MAX_FILES", 2):
            row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertFalse((self.work / "new.txt").exists())

    def test_runtime_flag_offers_tools_and_children_do_not_get_them(self):
        _, engine = build_runtime(self.root / "rt.sqlite", self.ws, checkpoint_dir=self.store_dir)
        self.assertIn(SCOPE, open_seat_scopes(engine))
        self.assertIn("checkpoint.restore", engine.broker.specs)
        _, plain = build_runtime(self.root / "rt2.sqlite", self.ws)
        self.assertNotIn(SCOPE, open_seat_scopes(plain))
        store = self.store()
        engine = self.engine({0: call("agent.run", prompt="CHILD", turns=2), 1: say("done")}, store)
        engine.broker.specs["agent.run"] = SeatAgents(engine).spec()
        task = engine.ledger.create("parent", scopes=(*OPEN, "seat:agents"), workspace=self.ws.identity(),
                                    profile="fixture", max_turns=5)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        child = json.loads([e["payload"] for e in engine.ledger.events(task)
                            if e["kind"] == "tool_result"][0]["content"])["task"]
        self.assertNotIn(SCOPE, json.loads(engine.ledger.get(child)["scopes"]))
        self.assertEqual(store.listing(child), [])  # the child saved no start of its own
