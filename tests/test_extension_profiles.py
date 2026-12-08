"""Digest-pinned extension profiles through the actual operator workflow CLI."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.extension_profiles import select
from xenteck.ledger import Ledger

CATALOG = b"""
[skills.review]
hint = "Inspect ordinary source changes."
requires = ["files:read"]

[notices.done]
state = "COMPLETE"
message = "Review the output."

[tool_notices.write_dispatch]
phase = "before_tool"
tool = "file.write"

[tool_notices.write_commit]
phase = "after_tool"
tool = "file.write"
"""


class ProfileCases:
    def prepare(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.workspaces = self.root / "graphs"
        self.workspaces.mkdir()
        self.catalog = self.root / "release.toml"
        self.catalog.write_bytes(CATALOG)
        self.registry = self.root / "registry.toml"
        self.digest = sha256(CATALOG).hexdigest()
        self.enroll()
        self.providers = self.root / "providers.json"
        self.providers.write_text(json.dumps({"fixture": {"type": "fixture", "turns": [
            [{"kind": "tool", "name": "file.write",
              "arguments": {"path": "output.txt", "text": "fixture result"}}, {"kind": "done"}],
            [{"kind": "text", "text": "reviewed"}, {"kind": "done"}],
        ]}}))
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps([{"label": "one", "prompt": "Produce result.",
                                         "scopes": ["files:read", "files:write"], "skills": ["review"],
                                         "output": "output.txt"}]))

    def enroll(self, *, profile="review", revision=2, filename="release.toml", digest=None):
        self.registry.write_text(f'version=1\n[profiles.{profile}]\nrevision={revision}\n'
                                 f'catalog="{filename}"\nsha256="{digest or self.digest}"\n')

    @property
    def flags(self):
        return ["--extension-registry", str(self.registry), "--extension-profile", "review"]

    def cli(self, *args, ok=True):
        base = [sys.executable, "-m", "xenteck.workflow_cli", *self.backend,
                "--workspaces", str(self.workspaces), "--profiles", str(self.providers)]
        result = subprocess.run(base + list(args), env=self.env, capture_output=True, timeout=12)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr.decode())
        return json.loads(result.stdout) if ok else result.stderr.decode()

    def test_exact_catalog_survives_process_restart_and_approval(self):
        created = self.cli(*self.flags, "create", str(self.plan))
        key = created["id"]
        meta = {"profile": "review", "revision": 2, "sha256": self.digest}
        self.assertEqual(created["extension"], meta)
        task = created["nodes"][0]["task_id"]
        self.assertIn("Inspect ordinary source changes.", self.ledger.get(task)["prompt"])
        self.assertEqual(json.loads(self.ledger.get(task)["scopes"]), ["files:read", "files:write"])
        self.assertNotIn(str(self.catalog), json.dumps(created))
        self.assertIn("original extension profile", self.cli("run-once", key, ok=False))
        self.assertEqual(self.cli(*self.flags, "run-once", key)["executed"]["status"], "WAITING")
        paused = self.cli("inspect", key)
        self.assertEqual(paused["extension"], meta)
        operation = paused["nodes"][0]["task"]["approval"]["operation"]
        output = self.workspaces / key / "one/output.txt"
        self.assertFalse(output.exists())
        self.assertFalse(any(e["kind"] == "tool_hook_notice" for e in self.ledger.events(task)))
        self.cli("approve", key, "one", operation, "allow")
        self.catalog.unlink()
        self.assertIn("No such file", self.cli(*self.flags, "run-once", key, ok=False))
        self.catalog.write_bytes(CATALOG + b"\n# modification\n")
        self.assertIn("fingerprint changed", self.cli(*self.flags, "run-once", key, ok=False))
        self.enroll(digest=sha256(self.catalog.read_bytes()).hexdigest(), revision=3)
        self.assertIn("original extension profile", self.cli(*self.flags, "run-once", key, ok=False))
        self.assertFalse(output.exists())
        self.assertFalse(any(e["kind"] == "tool_hook_notice" for e in self.ledger.events(task)))
        self.assertEqual(self.cli("inspect", key)["nodes"][0]["status"], "PENDING")
        self.catalog.write_bytes(CATALOG)
        self.enroll()
        self.assertEqual(self.cli(*self.flags, "run-once", key)["executed"]["status"], "COMPLETE")
        self.assertEqual(output.read_text(), "fixture result")
        self.assertEqual(self.cli(*self.flags, "run-once", key), {"executed": None})
        events = self.ledger.events(task)
        self.assertEqual([e["payload"] for e in events if e["kind"] == "hook_notice"],
                         [{"name": "done", "state": "COMPLETE", "message": "Review the output."}])
        self.assertEqual([e["payload"]["to"] for e in events if e["kind"] == "state"].count("COMPLETE"), 1)

        self.assertEqual([e["payload"] for e in events if e["kind"] == "tool_hook_notice"], [
            {"name": "write_dispatch", "phase": "before_tool", "tool": "file.write"},
            {"name": "write_commit", "phase": "after_tool", "tool": "file.write", "status": "ok"},
        ])
        self.assertTrue(all(e["kind"] != "tool_hook_notice" or events[n - 1]["kind"] in
                            {"tool_started", "tool_result"} for n, e in enumerate(events)))
        backend = "PostgreSQL" if self.__class__.__name__.startswith("Postgres") else "SQLite"
        print(f"{backend} pinned workflow recorded one tool dispatch and result only after approval")


class SQLiteProfiles(ProfileCases, unittest.TestCase):
    def setUp(self):
        self.prepare()
        self.backend = ["--db", str(self.root / "state.sqlite")]
        self.env = os.environ.copy()
        self.ledger = Ledger(self.backend[1])

    def test_manifest_validates_paths_aliases_limits_versions_and_duplicate_keys(self):
        self.assertEqual(select(self.registry, "review").pin.sha256, self.digest)
        for config in (
            'version=true\n[profiles.review]\nrevision=2\n',
            self.registry.read_text() + '[profiles.review]\nrevision=9\n',
            self.registry.read_text().replace('release.toml', '../release.toml'),
            self.registry.read_text().replace('revision=2', 'revision=true'),
            self.registry.read_text() + 'command="echo nope"\n',
        ):
            self.registry.write_text(config)
            with self.assertRaises(ValueError):
                select(self.registry, "review")
        for mode in ("symlink", "hardlink", "shared-write", "missing", "too-large"):
            with self.subTest(mode=mode):
                path = self.root / "other.toml"
                if mode == "symlink":
                    path.symlink_to(self.catalog)
                elif mode == "hardlink":
                    path.hardlink_to(self.catalog)
                elif mode == "shared-write":
                    path.write_bytes(CATALOG)
                    path.chmod(0o666)
                elif mode == "too-large":
                    path.write_bytes(CATALOG * 700)
                self.enroll(filename=path.name)
                with self.assertRaises((OSError, ValueError)):
                    select(self.registry, "review")
                path.unlink(missing_ok=True)
        self.enroll()
        with self.assertRaisesRegex(ValueError, "not enrolled"):
            select(self.registry, "unregistered")
        with self.assertRaisesRegex(ValueError, "outside graph"):
            select(self.registry, "review", workspace_root=self.root)
        output = subprocess.check_output([sys.executable, "-m", "xenteck.extension_profiles",
                                          "check", str(self.registry), "review"], timeout=10)
        self.assertEqual(json.loads(output), {"profile": "review", "revision": 2, "sha256": self.digest,
                                              "skills": ["review"], "notices": ["done"]})

    def test_scope_and_no_retroactive_extension_injection(self):
        nodes = json.loads(self.plan.read_text())
        nodes[0]["scopes"] = []
        self.plan.write_text(json.dumps(nodes))
        self.assertIn("existing permissions", self.cli(*self.flags, "create", str(self.plan), ok=False))
        self.assertEqual(list(self.workspaces.iterdir()), [])
        nodes[0].pop("skills")
        self.plan.write_text(json.dumps(nodes))
        plain = self.cli("create", str(self.plan))
        self.assertNotIn("extension", plain)
        self.assertIn("original extension profile", self.cli(*self.flags, "run-once", plain["id"], ok=False))


@unittest.skipUnless(os.environ.get("XENTECK_RUN_POSTGRES_TESTS") == "1", "requires the PostgreSQL fixture")
class PostgresProfiles(ProfileCases, unittest.TestCase):
    def setUp(self):
        import pgserver
        from xenteck.postgres import PostgresLedger
        self.prepare()
        server = pgserver.get_server(self.root / "pg", cleanup_mode="stop")
        self.addCleanup(server.cleanup)
        dsn = server.get_uri(database="postgres")
        self.ledger = PostgresLedger(dsn, migrate=True)
        self.env = os.environ | {"XENTECK_POSTGRES_DSN": dsn}
        self.backend = ["--postgres"]
