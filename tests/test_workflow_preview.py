"""Offline planning evidence in fresh operator CLI processes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class WorkflowPreview(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plan = self.root / "plan.json"
        self.profiles = self.root / "profiles.json"
        self.definition = {"fixture": {"type": "fixture", "turns": [[
            {"kind": "text", "text": "PRIVATE_MODEL_EVENT"}, {"kind": "done"},
        ]]}}
        self.nodes = [{"label": "finish", "depends_on": ["right", "left"]},
                      {"label": "right", "depends_on": ["base"], "scopes": ["files:read", "files:write"],
                       "turns": 5, "output": "right.txt"},
                      {"label": "base", "scopes": []},
                      {"label": "left", "depends_on": ["base"], "output": "left.txt"}]
        for node in self.nodes:
            node["prompt"] = "PRIVATE_WORKFLOW_PROMPT " + node["label"]
        self.write()

    def write(self):
        self.plan.write_text(json.dumps(self.nodes))
        self.profiles.write_text(json.dumps(self.definition))

    def cli(self, *args, prefix=None):
        return subprocess.run([
            *(prefix or [sys.executable, "-m", "xenteck.cli"]), "workflow-preview",
            str(self.plan), "--profiles", str(self.profiles), *args,
        ], capture_output=True, text=True, timeout=10, cwd=self.root, env=os.environ | {
            "PYTHONDONTWRITEBYTECODE": "1",
            "XENTECK_POSTGRES_DSN": "postgresql://PRIVATE_NOT_USED@127.0.0.1:9/unused",
        })

    def result(self, *args, prefix=None):
        run = self.cli(*args, prefix=prefix)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(run.stderr)
        return json.loads(run.stdout)

    def test_fresh_cli_previews_stable_layers_without_database_network_or_writes(self):
        guard = """
import os, sys
def observe(event, args):
    if event == "sqlite3.connect" or event.startswith("socket.") or event == "subprocess.Popen":
        raise AssertionError("workflow preview attempted runtime activity")
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise AssertionError("workflow preview attempted a file write")
sys.addaudithook(observe)
from xenteck.cli import main
from xenteck import profiles
def forbidden(*args, **kwargs):
    raise AssertionError("workflow preview constructed a provider")
profiles.ScriptedProvider = profiles.OllamaProvider = forbidden
raise SystemExit(main())
"""
        run = self.cli("--parallel", "1", "--due", "42", prefix=[sys.executable, "-c", guard])
        self.assertEqual(run.returncode, 0, run.stderr)
        first = json.loads(run.stdout)
        self.assertEqual(first["dependency_layers"], [["base"], ["left", "right"], ["finish"]])
        self.assertEqual(first["max_parallel"], 1)
        self.assertEqual(first["due"], 42)
        self.assertIs(first["authorizes_execution"], False)
        self.assertEqual(first["mode"], "plan_preview")
        self.assertEqual(first["nodes"][-1], {
            "label": "right", "profile": "fixture", "depends_on": ["base"],
            "declared_scopes": ["files:read", "files:write"], "output": "right.txt", "max_turns": 5,
        })
        for marker in ("PRIVATE", str(self.root), "task_id", "workspace"):
            self.assertNotIn(marker, run.stdout + run.stderr)
        self.nodes.reverse()
        next(node for node in self.nodes if node["label"] == "finish")["depends_on"].reverse()
        self.write()
        self.assertEqual(first, self.result("--parallel", "1", "--due", "42"))
        self.assertEqual(set(self.root.iterdir()), {self.plan, self.profiles})

    def test_bad_parent_cycle_scope_profile_and_limits_fail_without_side_effects(self):
        original = json.loads(self.plan.read_text())
        for field, value, failure in (
            ("depends_on", ["absent"], "invalid node prerequisites"),
            ("depends_on", ["finish"], "dependency cycle"),
            ("scopes", ["net:write"], "invalid label, profile, scope or output path"),
            ("profile", "unlisted", "declared fixture profile"),
            ("prompt", "", "fields or prompt are invalid"),
            ("turns", 17, "invalid label, profile, scope or output path"),
            ("output", "../sensitive.txt", "invalid label, profile, scope or output path"),
            ("PRIVATE_UNKNOWN_ARGUMENT", 42, "node fields or skill selection are invalid"),
        ):
            with self.subTest(field=field, value=value):
                payload = json.loads(json.dumps(original))
                payload[0][field] = value
                self.plan.write_text(json.dumps(payload))
                reply = self.cli()
                self.assertEqual(reply.returncode, 2, reply.stderr)
                self.assertIn(failure, reply.stderr)
                self.assertEqual(reply.stdout, "")
                self.assertNotIn("PRIVATE", reply.stderr)
        self.write()
        for args in (("--parallel", "5"), ("--due", "nan"), ("--due", "-1")):
            reply = self.cli(*args)
            self.assertEqual(reply.returncode, 2, reply.stderr)
            self.assertIn("workflow exceeds its bounds", reply.stderr)
        self.assertEqual(set(self.root.iterdir()), {self.plan, self.profiles})

    def test_fixture_profile_events_and_unsafe_plan_paths_are_not_rendered(self):
        self.definition["fixture"] = {"type": "ollama", "model": "PRIVATE_MODEL_ID"}
        self.write()
        reply = self.cli()
        self.assertEqual(reply.returncode, 2)
        self.assertIn("live inference was not enabled", reply.stderr)
        self.assertNotIn("PRIVATE", reply.stderr + reply.stdout)
        self.definition["fixture"] = {"type": "fixture", "turns": [[{"kind": "text", "text": "PRIVATE"}]]}
        self.write()
        reply = self.cli()
        self.assertEqual(reply.returncode, 2)
        self.assertIn("final done event", reply.stderr)
        self.assertNotIn("PRIVATE", reply.stderr + reply.stdout)
        target = self.root / "original.json"
        self.plan.rename(target)
        self.plan.symlink_to(target)
        reply = self.cli()
        self.assertEqual(reply.returncode, 2)
        self.assertIn("regular workflow plan", reply.stderr)
        self.assertNotIn(str(self.root), reply.stderr)
        self.plan.unlink()
        os.mkfifo(self.plan, 0o600)
        reply = self.cli()
        self.assertEqual(reply.returncode, 2)
        self.assertIn("regular workflow plan", reply.stderr)

    def test_preview_and_existing_create_agree_without_queueing_until_explicit_create(self):
        graph = self.result()
        self.assertEqual(set(self.root.iterdir()), {self.plan, self.profiles})
        nodes = self.root / "workspaces"
        nodes.mkdir(mode=0o700)
        db = self.root / "state.sqlite"
        create = subprocess.run([
            sys.executable, "-m", "xenteck.workflow_cli", "--db", str(db), "--workspaces", str(nodes),
            "--profiles", str(self.profiles), "create", str(self.plan),
        ], capture_output=True, text=True, timeout=10)
        self.assertEqual(create.returncode, 0, create.stderr)
        saved = json.loads(create.stdout)
        self.assertEqual(sorted(item["label"] for item in graph["nodes"]),
                         sorted(item["label"] for item in saved["nodes"]))
        self.assertEqual([p.name for p in nodes.iterdir()], [saved["id"]])
        self.assertTrue(db.is_file())
        self.assertEqual(self.result(), graph)

    def test_direct_declarative_skills_use_existing_scope_checks_and_hide_hints(self):
        catalog = self.root / "extensions.toml"
        catalog.write_text('[skills.read_review]\nhint = "PRIVATE_CATALOG_HINT"\nrequires = ["files:read"]\n')
        self.nodes[0]["skills"] = ["read_review"]
        self.write()
        accepted = self.cli("--extensions", str(catalog))
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertNotIn("PRIVATE", accepted.stdout + accepted.stderr)
        self.assertNotIn(str(catalog), accepted.stdout + accepted.stderr)
        self.nodes[0]["scopes"] = []
        self.write()
        denied = self.cli("--extensions", str(catalog))
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertIn("existing permissions", denied.stderr)
        self.assertNotIn("PRIVATE", denied.stdout + denied.stderr)
