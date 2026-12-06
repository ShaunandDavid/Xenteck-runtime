"""Real CLI workflow stages and restart-time verification of predecessor bytes."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from xenteck.ledger import Ledger
from xenteck.workflow_inputs import expected_inputs


class WorkflowInputHandoff(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.workspaces = self.root / "graphs"
        self.workspaces.mkdir()
        self.db = self.root / "graph.sqlite"
        self.profiles = self.root / "profiles.json"
        self.plan = self.root / "plan.json"

        def turns(*rows):
            return {"type": "fixture", "turns": [[row, {"kind": "done"}] for row in rows]}

        def tool(name, **arguments):
            return {"kind": "tool", "name": name, "arguments": arguments}

        def text(value):
            return {"kind": "text", "text": value}

        self.profiles.write_text(json.dumps({
            "first": turns(tool("file.write", path="output.txt", text="Part A exact\n"), text("finished A")),
            "second": turns(tool("file.write", path="output.txt", text="Part B exact\n"), text("finished B")),
            "consumer": turns(tool("file.read", path="inputs/a.txt"),
                              tool("file.write", path="consumer.txt", text="reviewed output\n"),
                              tool("file.read", path="inputs/b.txt"), text("read both")),
        }))
        self.plan.write_text(json.dumps([
            {"label": "a", "prompt": "Write fixture A.", "profile": "first", "output": "output.txt",
             "scopes": ["files:read", "files:write"]},
            {"label": "b", "prompt": "Write fixture B.", "profile": "second", "output": "output.txt",
             "scopes": ["files:read", "files:write"]},
            {"label": "consumer", "prompt": "Read both independently.", "profile": "consumer",
             "scopes": ["files:read", "files:write"], "depends_on": ["a", "b"]},
            {"label": "downstream", "prompt": "Only after consumer.", "profile": "consumer",
             "depends_on": ["consumer"]},
        ]))

    def invoke(self, *args, workspaces=None, code=0):
        run = subprocess.run([sys.executable, "-m", "xenteck.workflow_cli", "--db", str(self.db),
                              "--workspaces", str(workspaces or self.workspaces), "--profiles",
                              str(self.profiles), *map(str, args)], capture_output=True, text=True, timeout=12)
        self.assertEqual(run.returncode, code, run.stderr)
        if code:
            self.assertEqual(run.stdout, "")
        else:
            return json.loads(run.stdout)

    def graph(self):
        return self.invoke("create", self.plan)["id"]

    def step(self, key, label, status):
        self.assertEqual(self.invoke("run-once", key)["executed"], {"label": label, "status": status})

    def node(self, key, label):
        return next(n for n in self.invoke("inspect", key)["nodes"] if n["label"] == label)

    def allow(self, key, label):
        operation = self.node(key, label)["task"]["approval"]["operation"]
        self.invoke("approve", key, label, operation, "allow")

    def advance_sources(self, key):
        for label in ("a", "b"):
            self.step(key, label, "WAITING")
            self.allow(key, label)
            self.step(key, label, "COMPLETE")

    def test_exact_partial_stage_can_resume_without_overwrite_through_review_and_restart(self):
        key = self.graph()
        self.advance_sources(key)
        consumer = self.workspaces / key / "consumer"
        first = consumer / "inputs" / "a.txt"
        first.write_text("Part A exact\n")  # Represents a previously committed member during interrupted staging.
        inode = first.stat().st_ino
        self.step(key, "consumer", "WAITING")
        self.assertEqual(first.stat().st_ino, inode)
        self.assertEqual((consumer / "inputs" / "b.txt").read_text(), "Part B exact\n")
        self.assertFalse((consumer / "consumer.txt").exists())
        self.allow(key, "consumer")
        self.step(key, "consumer", "COMPLETE")
        self.assertEqual((consumer / "consumer.txt").read_text(), "reviewed output\n")
        task = self.node(key, "consumer")["task_id"]
        events = Ledger(self.db).events(task)
        results = [e["payload"]["content"] for e in events if e["kind"] == "tool_result"
                   and e["payload"]["name"] == "file.read"]
        self.assertEqual(list(map(json.loads, results)), ["Part A exact\n", "Part B exact\n"])
        print("Independent workflow CLI workers resumed exact predecessor inputs without overwriting a staged member")

    def test_changed_prior_input_blocks_approved_write_before_task_resumes(self):
        key = self.graph()
        self.advance_sources(key)
        self.step(key, "consumer", "WAITING")
        task = self.node(key, "consumer")["task_id"]
        self.allow(key, "consumer")
        ledger = Ledger(self.db)
        before = ledger.events(task)
        consumer = self.workspaces / key / "consumer"
        target = consumer / "inputs" / "b.txt"
        target.write_text("Part X exact\n")
        self.step(key, "consumer", "FAILED")
        self.assertEqual(ledger.events(task), before)
        self.assertFalse((consumer / "consumer.txt").exists())
        self.assertEqual(target.read_text(), "Part X exact\n")
        self.assertEqual(self.node(key, "downstream")["status"], "BLOCKED")

    def test_wrong_graph_or_linked_input_is_refused_without_touching_source(self):
        key, other = self.graph(), self.graph()
        self.advance_sources(key)
        original = self.workspaces / other / "consumer" / "decoy.txt"
        original.write_text("Part A exact\n")
        incoming = self.workspaces / key / "consumer" / "inputs"
        (incoming / "a.txt").symlink_to(original)
        wrong_root = self.root / "different"
        wrong_root.mkdir()
        self.invoke("run-once", key, workspaces=wrong_root, code=2)
        self.step(key, "consumer", "FAILED")
        self.assertTrue((incoming / "a.txt").is_symlink())
        self.assertFalse((incoming / "b.txt").exists())
        self.assertEqual(original.read_text(), "Part A exact\n")
        self.assertEqual(self.node(other, "consumer")["status"], "PENDING")

    def test_unexpected_input_is_not_deleted_or_imported(self):
        key = self.graph()
        self.advance_sources(key)
        incoming = self.workspaces / key / "consumer" / "inputs"
        stray = incoming / "extra.txt"
        stray.write_text("unplanned text")
        self.step(key, "consumer", "FAILED")
        self.assertEqual(list(incoming.iterdir()), [stray])
        self.assertEqual(stray.read_text(), "unplanned text")


    def test_absent_previously_seeded_member_stays_absent_on_resume(self):
        key = self.graph()
        self.advance_sources(key)
        self.step(key, "consumer", "WAITING")
        self.allow(key, "consumer")
        consumer = self.workspaces / key / "consumer"
        target = consumer / "inputs" / "a.txt"
        target.unlink()
        self.step(key, "consumer", "FAILED")
        self.assertFalse(target.exists())
        self.assertFalse((consumer / "consumer.txt").exists())
        self.assertEqual((consumer / "inputs" / "b.txt").read_text(), "Part B exact\n")

    def test_saved_source_contract_rejects_invalid_labels_duplicates_and_digest_drift(self):
        data = "exact artifact"
        row = {"label": "source", "artifact": data, "artifact_digest": sha256(data.encode()).hexdigest()}
        self.assertEqual(expected_inputs([row]), {"source.txt": data.encode()})
        for wrong in ([row, row], [row | {"label": "../foreign"}],
                      [row | {"artifact": "different"}], [row | {"artifact": None}],
                      [row | {"artifact": "é" * 9000}]):
            with self.assertRaises(ValueError):
                expected_inputs(wrong)
