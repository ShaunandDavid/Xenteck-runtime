"""Real SQLite graph, synthetic predecessor and independent read-only handoff CLI."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck.cli import status
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.workflow import Node, Workflow
from xenteck import workflow_handoff as handoff


class WorkflowHandoff(unittest.TestCase):
    def setUp(self, *, ledger=None):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.graphs = self.root / "graphs"
        self.graphs.mkdir(mode=0o700)
        private = self.root / "private"
        private.mkdir(mode=0o700)
        self.db = private / "graph.sqlite"
        self.ledger = Ledger(self.db) if ledger is None else ledger
        if ledger is None:
            self.db.chmod(0o600)
        self.data = "Private synthetic predecessor evidence — exact."
        profiles = {
            "writer": ScriptedProvider({
                0: (ModelEvent("tool", call=ToolCall("file.write", {"path": "result.txt", "text": self.data})),
                    ModelEvent("done")),
                1: (ModelEvent("text", "Generated predecessor finished"), ModelEvent("done")),
            }),
            "reader": ScriptedProvider({0: (ModelEvent("text", "Generated consumer finished"), ModelEvent("done"))}),
        }
        self.graph = Workflow(self.ledger, self.graphs, ProviderRegistry(profiles))
        self.key = self.graph.create((
            Node("upstream", "Private source prompt", profile="writer",
                 scopes=("files:write",), output="result.txt"),
            Node("downstream", "Private destination prompt", profile="reader",
                 depends_on=("upstream",), scopes=()),
        ), parallel=1)
        self.consumer = self.graphs / self.key / "downstream"
        self.input_dir = self.consumer / "inputs"
        self.snapshot = self.input_dir / "upstream.txt"

    def cli(self, *, workspaces=None, db=None, label="downstream", success=True):
        run = subprocess.run(
            [sys.executable, "-B", "-m", "xenteck.cli", "workflow-handoff", self.key, label,
             "--workspaces", str(workspaces or self.graphs), "--db", str(db or self.db)],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(run.returncode, 0 if success else 2, run.stderr)
        if not success:
            self.assertEqual(run.stdout, "")
            self.assertIn("Handoff unavailable", run.stderr)
            return None
        self.assertEqual(run.stderr, "")
        for private in ("Private", str(self.root), "result.txt", '"task_id"', '"artifact"', '"operation"'):
            self.assertNotIn(private, run.stdout)
        return json.loads(run.stdout)

    def finish_upstream(self):
        self.assertEqual(asyncio.run(self.graph.run_once(self.key)),
                         {"label": "upstream", "status": "WAITING"})
        task = next(n["task_id"] for n in self.graph.inspect(self.key)["nodes"] if n["label"] == "upstream")
        proposal = status(self.ledger, task)["approval"]
        self.ledger.approve(task, proposal["operation"], "allow", "synthetic reviewer")
        self.graph.resume(self.key, "upstream")
        self.assertEqual(asyncio.run(self.graph.run_once(self.key)),
                         {"label": "upstream", "status": "COMPLETE"})

    def finish_consumer(self):
        self.assertEqual(asyncio.run(self.graph.run_once(self.key)),
                         {"label": "downstream", "status": "COMPLETE"})

    def test_real_cli_observes_absent_then_exact_staged_bytes_without_writing(self):
        empty = self.cli()
        self.assertEqual(empty["prerequisites"], [{"label": "upstream", "status": "PENDING"}])
        self.assertEqual(empty["inputs"], [])
        self.finish_upstream()
        before = self.graph.inspect(self.key)
        pending = self.cli()
        data = self.data.encode()
        item = {"name": "upstream.txt", "bytes": len(data), "sha256": sha256(data).hexdigest()}
        self.assertEqual(pending["inputs"], [item | {"observation": "absent"}])
        self.assertFalse(pending["seed_recorded"])
        self.assertEqual(self.graph.inspect(self.key), before)
        self.assertFalse(self.snapshot.exists())
        self.finish_consumer()
        before = self.graph.inspect(self.key)
        observed = self.cli()
        self.assertEqual(observed["mode"], "workflow_handoff")
        self.assertTrue(observed["seed_recorded"])
        self.assertFalse(observed["authorizes_execution"])
        self.assertFalse(observed["workspace_modified"])
        self.assertEqual(observed["inputs"], [item | {"observation": "matched"}])
        self.assertEqual(self.snapshot.read_bytes(), data)
        self.assertEqual(self.graph.inspect(self.key), before)
        print("Real SQLite handoff CLI verified exact predecessor bytes without seeding or running a node")

    def test_changed_missing_linked_and_unknown_input_are_refused_without_repair(self):
        self.finish_upstream()
        self.finish_consumer()
        before = self.graph.inspect(self.key)
        self.snapshot.write_text("edited bytes must remain")
        self.cli(success=False)
        self.assertEqual(self.snapshot.read_text(), "edited bytes must remain")
        self.snapshot.unlink()
        self.cli(success=False)
        self.assertFalse(self.snapshot.exists())
        outside = self.root / "outside.txt"
        outside.write_text(self.data)
        self.snapshot.symlink_to(outside)
        self.cli(success=False)
        self.assertTrue(self.snapshot.is_symlink())
        self.snapshot.unlink()
        os.link(outside, self.snapshot)
        self.cli(success=False)
        self.assertEqual(outside.stat().st_nlink, 2)
        self.snapshot.unlink()
        self.snapshot.write_text(self.data)
        extra = self.input_dir / "unknown.txt"
        extra.write_text("not a selected input")
        self.cli(success=False)
        self.assertTrue(extra.exists())
        self.assertEqual(self.graph.inspect(self.key), before)

    def test_refuses_copied_graph_replaced_node_unknown_label_and_unprivate_store(self):
        other = self.root / "other"
        shutil.copytree(self.graphs, other)
        self.cli(workspaces=other, success=False)
        self.cli(label="missing", success=False)
        self.db.chmod(0o644)
        self.cli(success=False)
        self.db.chmod(0o600)
        self.consumer.rename(self.consumer.with_name("previous"))
        self.input_dir.mkdir(parents=True)
        self.cli(success=False)

    def test_refuses_replaced_inputs_between_observations(self):
        original = handoff._observe

        def replace(directory, expected, *, require_complete):
            result = original(directory, expected, require_complete=require_complete)
            if self.input_dir.exists() and not self.consumer.joinpath("earlier").exists():
                self.input_dir.rename(self.consumer / "earlier")
                self.input_dir.mkdir(mode=0o700)
            return result

        with patch.object(handoff, "_observe", side_effect=replace):
            with self.assertRaisesRegex(ValueError, "directory changed during inspection"):
                handoff.inspect(self.key, "downstream", self.graphs, self.db)
        self.assertEqual(list(self.input_dir.iterdir()), [])

    def test_late_persisted_change_discards_the_report(self):
        self.finish_upstream()
        reader = handoff._reader
        hits = []

        def interrupted(path, root):
            original = reader(path, root)

            def read(*args):
                rows = original(*args)
                hits.append(True)
                if len(hits) == 1:
                    with self.ledger.transaction() as db:
                        db.execute("UPDATE workflow_node SET artifact_digest=? WHERE workflow_id=? AND label=?",
                                   ("0" * 64, self.key, "upstream"))
                return rows
            return read

        with patch.object(handoff, "_reader", side_effect=interrupted):
            with self.assertRaisesRegex(ValueError, "changed during inspection"):
                handoff.inspect(self.key, "downstream", self.graphs, self.db)
        self.assertEqual(len(hits), 2)
        self.assertFalse(self.snapshot.exists())
        with patch.object(handoff, "_observe", side_effect=AssertionError("invalid artifact touched disk")):
            with self.assertRaisesRegex(ValueError, "invalid stored workflow artifact"):
                handoff.inspect(self.key, "downstream", self.graphs, self.db)
