"""Real CLI install, reopening, and reuse of workflow permission/pin checks."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.ledger import Ledger
from xenteck.plugin_store import PluginStore

BUNDLE = b"""# preserve review bytes
[plugin]
schema = 1
catalog_api = 1
name = "patch-review"
revision = 1

[skills.review]
hint = "Inspect the reviewed patch."
requires = ["files:read"]

[notices.done]
state = "COMPLETE"
message = "Review the fixture result separately."
"""


class PluginStoreCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.workspace = self.root / "graphs"
        self.workspace.mkdir()
        self.store = self.root / "plugins"
        self.store.mkdir(mode=0o700)
        self.bundle = self.root / "bundle.toml"
        self.bundle.write_bytes(BUNDLE)
        self.digest = sha256(BUNDLE).hexdigest()
        self.installed = self.store / "patch-review@1.toml"
        self.db = self.root / "state.sqlite"
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps([{"label": "one", "prompt": "Review", "skills": ["review"],
                                         "scopes": ["files:read"]}]))
        self.providers = self.root / "providers.json"
        self.providers.write_text(json.dumps({"fixture": {"type": "fixture", "turns": [
            [{"kind": "text", "text": "Simulated review."}, {"kind": "done"}]
        ]}}))

    def run_cli(self, module, *args):
        return subprocess.run([sys.executable, "-m", "xenteck." + module, *map(str, args)],
                              capture_output=True, text=True, timeout=10)

    def plugins(self, *args, store=None, workspace=None):
        return self.run_cli("cli", "plugins", "--workspaces", workspace or self.workspace,
                            "--store", store or self.store, *args)

    def wf(self, *args, rev=1, pin=None, use=True):
        flags = ["--plugin-store", self.store, "--plugin", f"patch-review@{rev}", "--plugin-sha256",
                 self.digest if pin is None else pin] if use else []
        return self.run_cli("workflow_cli", "--db", self.db, "--workspaces", self.workspace,
                            "--profiles", self.providers, *flags, *args)

    def okay(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def refused(self, result, message=None):
        self.assertEqual(result.returncode, 2, result.stdout)
        if message:
            self.assertIn(message, result.stderr)
        return result.stderr

    def install(self, digest=None):
        return self.plugins("install", self.bundle, "--expect", digest or self.digest)

    def compare(self, candidate_pin, baseline_pin=None):
        return self.plugins("review-upgrade", "patch-review@1", self.bundle,
                            "--baseline-sha256", baseline_pin or self.digest,
                            "--candidate-sha256", candidate_pin)

    def test_real_upgrade_preview_distinguishes_changes_without_installing_or_rebinding(self):
        self.okay(self.install())
        workflow = self.okay(self.wf("create", self.plan))
        revised = (BUNDLE.replace(b"revision = 1", b"revision = 2")
                   .replace(b"Inspect the reviewed patch.", b"Private synthetic hint.")
                   .replace(b'"files:read"', b'"files:write"')
                   .replace(b"[notices.done]", b"[notices.failed]")
                   .replace(b'"COMPLETE"', b'"FAILED"')
                   + b'\n[tool_notices.finish]\nphase="after_tool"\ntool="file.read"\n')
        self.bundle.write_bytes(revised)
        next_pin = sha256(revised).hexdigest()
        before = self.db.read_bytes()
        response = self.compare(next_pin)
        result = self.okay(response)
        self.assertEqual(result["baseline"]["sha256"], self.digest)
        self.assertEqual(result["candidate"]["sha256"], next_pin)
        self.assertEqual(result["changes"], {
            "skills": {"added": [], "removed": [], "changed": [
                {"name": "review", "fields": ["hint", "requires"],
                 "scopes_added": ["files:write"], "scopes_removed": ["files:read"]}]},
            "notices": {"added": ["failed"], "removed": ["done"], "changed": []},
            "tool_notices": {"added": ["finish"], "removed": [], "changed": []},
        })
        self.assertNotIn("Private synthetic hint", response.stdout)
        self.assertNotIn("Review the fixture result", response.stdout)
        self.assertNotIn("file.read", response.stdout)
        self.assertFalse(result["authorizes_install"])
        self.assertFalse(result["authorizes_workflow_rebinding"])
        self.assertEqual(list(self.store.iterdir()), [self.installed])
        self.assertEqual(self.bundle.read_bytes(), revised)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(self.okay(self.wf("run-once", workflow["id"]))["executed"]["status"], "COMPLETE")
        print("Independent plugin CLI reviewed exact upgrade changes without installing or rebinding")

    def test_upgrade_refuses_stale_foreign_same_and_occupied_revisions(self):
        self.okay(self.install())
        self.refused(self.compare(self.digest), "newer revision")
        revised = BUNDLE.replace(b"revision = 1", b"revision = 2")
        foreign = revised.replace(b"patch-review", b"other-review")
        self.bundle.write_bytes(foreign)
        self.refused(self.compare(sha256(foreign).hexdigest()), "same plugin")
        self.bundle.write_bytes(revised)
        next_pin = sha256(revised).hexdigest()
        self.refused(self.compare("!" * 64), "lowercase SHA-256")
        self.refused(self.compare(self.digest), "fingerprint changed")
        self.refused(self.compare(next_pin, baseline_pin=next_pin), "fingerprint changed")
        occupied = self.store / "patch-review@2.toml"
        occupied.symlink_to(self.root / "missing")
        rejected = self.compare(next_pin)
        self.refused(rejected, "already occupied")
        self.assertEqual(rejected.stdout, "")
        self.assertTrue(occupied.is_symlink())
        self.assertEqual(self.installed.read_bytes(), BUNDLE)

    def test_upgrade_does_not_mistake_revision_or_normalized_order_for_semantic_change(self):
        self.okay(self.install())
        revised = (BUNDLE.replace(b"revision = 1", b"revision = 2")
                   .replace(b"requires = ", b"requires=")
                   + b"\n# a formatting-only change\n")
        self.bundle.write_bytes(revised)
        report = self.okay(self.compare(sha256(revised).hexdigest()))
        self.assertEqual(report["changes"], dict.fromkeys(
            ("skills", "notices", "tool_notices"), {"added": [], "removed": [], "changed": []}))

    def test_upgrade_refuses_digest_drift_between_candidate_observations(self):
        self.okay(self.install())
        revised = BUNDLE.replace(b"revision = 1", b"revision = 2")
        self.bundle.write_bytes(revised)
        store = PluginStore(self.store, self.workspace)
        original = store._source

        def drift_after_first_read(source):
            data = original(source)
            if data == revised:
                self.bundle.write_bytes(revised + b"# changed\n")
            return data

        with patch.object(store, "_source", side_effect=drift_after_first_read):
            with self.assertRaisesRegex(ValueError, "fingerprint changed"):
                store.review_upgrade("patch-review@1", self.digest, self.bundle, sha256(revised).hexdigest())
        self.assertEqual(list(self.store.iterdir()), [self.installed])

    def test_versions_reopen_workflow_only_under_exact_pin(self):
        reviewed = self.okay(self.plugins("review", self.bundle))
        self.assertEqual(reviewed["sha256"], self.digest)
        self.assertEqual(reviewed["skills"], ["review"])
        self.assertEqual(list(self.store.iterdir()), [])
        self.assertEqual(self.okay(self.install()), reviewed)
        self.assertEqual(self.installed.read_bytes(), BUNDLE)
        self.assertEqual(self.installed.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.okay(self.plugins("pin", "patch-review@1", "--expect", self.digest)), reviewed)
        workflow = self.okay(self.wf("create", self.plan))
        task = workflow["nodes"][0]["task_id"]
        self.assertEqual(workflow["extension"], {"profile": "plugin:patch-review", "revision": 1,
                                                  "sha256": self.digest})
        ledger = Ledger(self.db)
        self.assertIn("Inspect the reviewed patch", ledger.get(task)["prompt"])
        self.assertEqual(json.loads(ledger.get(task)["scopes"]), ["files:read"])
        revision = BUNDLE.replace(b"revision = 1", b"revision = 2").replace(b"reviewed patch", b"second draft")
        self.bundle.write_bytes(revision)
        next_pin = sha256(revision).hexdigest()
        self.okay(self.install(next_pin))
        self.bundle.unlink()
        inventory = self.okay(self.plugins("list"))["plugins"]
        self.assertEqual([(r["plugin"], r["sha256"]) for r in inventory],
                         [("patch-review@1", self.digest), ("patch-review@2", next_pin)])
        self.refused(self.wf("run-once", workflow["id"], use=False), "original extension profile")
        self.refused(self.wf("run-once", workflow["id"], rev=2, pin=next_pin), "original extension profile")
        self.assertEqual(self.okay(self.wf("run-once", workflow["id"]))["executed"]["status"], "COMPLETE")
        notices = [e["payload"]["message"] for e in ledger.events(task) if e["kind"] == "hook_notice"]
        self.assertEqual(notices, ["Review the fixture result separately."])
        self.assertEqual(self.installed.read_bytes(), BUNDLE)

    def test_tool_notice_only_plugin_can_be_reviewed_and_pinned(self):
        candidate = BUNDLE.split(b"[skills.review]")[0] + (
            b'[tool_notices.read_start]\nphase="before_tool"\ntool="file.read"\n'
        )
        self.bundle.write_bytes(candidate)
        digest = sha256(candidate).hexdigest()
        report = self.okay(self.plugins("review", self.bundle))
        self.assertEqual(report["tool_notices"], ["read_start"])
        self.assertEqual(report["skills"], [])
        self.assertEqual(self.okay(self.install(digest)), report)
        self.assertEqual(self.okay(self.plugins("pin", "patch-review@1", "--expect", digest)), report)
        self.assertEqual(self.installed.read_bytes(), candidate)

    def test_invalid_stale_shared_and_unsupported_declarations_do_not_install(self):
        cases = (
            (BUNDLE + b"# comment drift\n", self.digest, "fingerprint changed"),
            (BUNDLE.replace(b"catalog_api = 1", b"catalog_api = 2"), None, "incompatible"),
            (BUNDLE.replace(b"schema = 1", b"schema = true"), None, "incompatible"),
            (BUNDLE.replace(b"name = ", b"entrypoint = "), None, "accepts only"),
            (BUNDLE.replace(b'requires = ["files:read"]', b'requires = ["shell:exec"]'), None, "authority"),
            (BUNDLE.replace(b'[notices.done]', b'[hooks.done]'), None, "only declarative"),
            (BUNDLE.replace(b'catalog_api = 1', b'catalog_api = 1\ncatalog_api = 1'), None, "duplicate"),
        )
        for data, digest, message in cases:
            with self.subTest(message=message):
                self.bundle.write_bytes(data)
                self.refused(self.install(digest or sha256(data).hexdigest()), message)
                self.assertEqual(list(self.store.iterdir()), [])
        self.bundle.write_bytes(BUNDLE)
        self.bundle.chmod(0o666)
        self.refused(self.install(), "owner-controlled")
        self.bundle.chmod(0o600)
        nested = self.workspace / "store"
        nested.mkdir(mode=0o700)
        self.refused(self.plugins("list", store=nested), "separate")
        self.store.chmod(0o755)
        self.refused(self.plugins("list"), "owner-private")
        self.store.chmod(0o700)
        self.store.rmdir()
        self.store.symlink_to(nested, target_is_directory=True)
        self.refused(self.install(), "unavailable")
        self.assertEqual(list(nested.iterdir()), [])

    def test_link_drift_and_duplicate_preserve_original_bytes(self):
        source_link = self.root / "link.toml"
        source_link.symlink_to(self.bundle)
        self.refused(self.plugins("install", source_link, "--expect", self.digest), "without links")
        source_link.unlink()
        source_link.hardlink_to(self.bundle)
        self.refused(self.install(), "without links")
        source_link.unlink()
        self.okay(self.install())
        changed = BUNDLE + b"# still schema-compatible\n"
        self.bundle.write_bytes(changed)
        self.refused(self.install(sha256(changed).hexdigest()), "overwrite")
        self.assertEqual(self.installed.read_bytes(), BUNDLE)
        self.assertEqual(list(self.store.iterdir()), [self.installed])
        self.installed.write_bytes(changed)
        self.refused(self.plugins("pin", "patch-review@1", "--expect", self.digest), "fingerprint changed")
        self.installed.unlink()
        self.installed.symlink_to(self.bundle)
        self.assertEqual(self.okay(self.plugins("list")), {"plugins": [
            {"plugin": "patch-review@1", "status": "unavailable"}]})
        self.refused(self.install(sha256(changed).hexdigest()), "overwrite")
        self.assertTrue(self.installed.is_symlink())
        self.assertEqual(self.bundle.read_bytes(), changed)

    def test_two_installers_publish_one_complete_version(self):
        command = [sys.executable, "-m", "xenteck.cli", "plugins", "--workspaces", str(self.workspace),
                   "--store", str(self.store), "install", str(self.bundle), "--expect", self.digest]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as first, \
             subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as second:
            receipts = [client.communicate(timeout=10) for client in (first, second)]
        self.assertEqual(sorted([first.returncode, second.returncode]), [0, 2])
        self.assertEqual(json.loads(next(out for out, _ in receipts if out))["sha256"], self.digest)
        self.assertEqual(list(self.store.iterdir()), [self.installed])
        self.assertEqual(self.installed.read_bytes(), BUNDLE)
        self.assertEqual(len(self.okay(self.plugins("list"))["plugins"]), 1)

    def test_catalog_does_not_enroll_permissions_or_affect_plain_workflows(self):
        self.okay(self.install())
        original = self.plan.read_text()
        self.plan.write_text(original.replace('"files:read"', ''))
        self.refused(self.wf("create", self.plan), "existing permissions")
        self.assertEqual(list(self.workspace.iterdir()), [])
        self.refused(self.wf("create", self.plan, use=False), "existing permissions")
        self.plan.write_text(json.dumps([{k: v for k, v in node.items() if k != "skills"}
                                         for node in json.loads(original)]))
        plain = self.okay(self.wf("create", self.plan, use=False))
        self.assertNotIn("extension", plain)
        self.refused(self.wf("run-once", plain["id"]), "original extension profile")
        self.assertEqual(self.okay(self.wf("run-once", plain["id"], use=False))["executed"]["status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
