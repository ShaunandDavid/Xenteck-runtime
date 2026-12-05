import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_repository import GIT, git, initialize
from xenteck.checkout import apply, prepare, propose
from xenteck.engine import Engine
from xenteck.ledger import Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace


@unittest.skipUnless(GIT, "requires trusted local Git")
class CheckoutFixtures(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "src").mkdir()
        self.original = self.source / "src/calc.py"
        self.original.write_text("value = 3\n")
        (self.source / ".env").write_text("dummy fixture")
        initialize(self.source)
        self.repo = Repository(Workspace(self.source), GIT)
        self.commit = git(self.source, "rev-parse", "HEAD").strip().decode()
        self.target = self.root / "candidate"

    def cli(self, *args):
        result = subprocess.check_output(
            [sys.executable, "-m", "xenteck.checkout", "--source", str(self.source),
             "--destination", str(self.target), *args], timeout=15, env=os.environ)
        return json.loads(result)

    async def test_runtime_task_writes_only_its_snapshot_and_proposes_after_reopen(self):
        created = self.cli("prepare", "--commit", self.commit, "src/calc.py")
        workspace = Workspace(created["workspace"])
        self.assertFalse((workspace.root / ".git").exists())
        self.assertFalse((workspace.root / ".env").exists())
        self.assertEqual(self.cli("propose")["changes"], [])
        database = self.root / "state.sqlite"
        ledger = Ledger(database)
        task = ledger.create("Update the isolated fixture", scopes=("files:write",),
                             workspace=workspace.identity())
        call = ToolCall("file.write", {"path": "src/calc.py", "text": "value = 4\n"})
        fixture = ScriptedProvider({0: (ModelEvent("tool", call=call), ModelEvent("done")),
                                    1: (ModelEvent("text", "Updated the approved fixture."), ModelEvent("done"))})
        providers = ProviderRegistry({"fixture": fixture})
        engine = Engine(ledger, providers, Broker(workspace.specs()), workspace=workspace.identity())
        self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
        operation = next(e["payload"]["operation"] for e in ledger.events(task) if e["kind"] == "tool_pending")
        reopened = Ledger(database)
        reopened.approve(task, operation, "allow", "operator")
        other = Engine(reopened, providers, Broker(self.repo.workspace.specs()), workspace=self.repo.workspace.identity())
        with self.assertRaisesRegex(Conflict, "different workspace"):
            await other.run(task)
        resumed = Engine(reopened, providers, Broker(workspace.specs()), workspace=workspace.identity())
        self.assertEqual((await resumed.run(task))["state"], "COMPLETE")
        review = self.cli("propose")
        self.assertIn("+value = 4", review["changes"][0]["diff"])
        self.assertEqual(review, self.cli("propose"))
        self.assertEqual(self.original.read_text(), "value = 3\n")
        self.assertFalse((await self.repo.inspect("src/calc.py"))["working_content_changed"])

    async def test_original_dirty_contents_do_not_enter_snapshot_or_pass_reconciliation(self):
        self.original.write_text("local uncommitted work\n")
        bundle = await prepare(self.repo, self.target, self.commit, ["src/calc.py"])
        self.assertEqual((Path(bundle["workspace"]) / "src/calc.py").read_text(), "value = 3\n")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await propose(self.repo, self.target)
        self.original.write_text("value = 3\n")
        self.assertEqual((await propose(self.repo, self.target))["changes"], [])
        self.original.write_text("value = 4\n")
        git(self.source, "add", "--", "src/calc.py")
        self.original.write_text("value = 3\n")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await propose(self.repo, self.target)

    async def test_blocks_destination_aliases_protected_paths_and_wrong_commit(self):
        for dest in (self.source / "nested", self.root):
            with self.assertRaises(ValueError):
                await prepare(self.repo, dest, self.commit, ["src/calc.py"])
        for paths in ([".env"], ["../source/src/calc.py"], ["src/calc.py", "src/calc.py"]):
            with self.assertRaises(ValueError):
                await prepare(self.repo, self.target, self.commit, paths)
        with self.assertRaises(RepositoryError):
            await prepare(self.repo, self.target, "0" * len(self.commit), ["src/calc.py"])
        await prepare(self.repo, self.target, self.commit, ["src/calc.py"])
        with self.assertRaises(FileExistsError):
            await prepare(self.repo, self.target, self.commit, ["src/calc.py"])

    async def test_detects_tampering_additions_links_and_advanced_head(self):
        created = await prepare(self.repo, self.target, self.commit, ["src/calc.py"])
        root = Path(created["workspace"])
        manifest = self.target / "manifest.json"
        original = manifest.read_text()
        data = json.loads(original)
        data["source"] = "not the original repository"
        manifest.write_text(json.dumps(data))
        with self.assertRaisesRegex(RepositoryError, "manifest"):
            await propose(self.repo, self.target)
        manifest.write_text(original)
        extra = root / "new.py"
        extra.touch()
        with self.assertRaisesRegex(RepositoryError, "unapproved file"):
            await propose(self.repo, self.target)
        extra.unlink()
        path = root / "src/calc.py"
        path.unlink()
        with self.assertRaisesRegex(RepositoryError, "missing"):
            await propose(self.repo, self.target)
        path.symlink_to(self.original)
        with self.assertRaises(OSError):
            await propose(self.repo, self.target)
        path.unlink()
        path.write_text("value = 3\n")
        git(self.source, "commit", "--quiet", "--allow-empty", "-m", "advance source")
        with self.assertRaisesRegex(RepositoryError, "HEAD changed"):
            await propose(self.repo, self.target)

    async def test_operator_applies_only_exact_preview_once_and_leaves_head_and_index(self):
        self.cli("prepare", "--commit", self.commit, "src/calc.py")
        candidate = self.target / "workspace/src/calc.py"
        candidate.write_text("value = 4\n")
        preview = self.cli("propose")
        candidate.write_text("value = 5\n")
        with self.assertRaisesRegex(RepositoryError, "approval does not match"):
            await apply(self.repo, self.target, "src/calc.py", preview["proposal_sha256"])
        self.assertEqual(self.original.read_text(), "value = 3\n")
        candidate.write_text("value = 4\n")
        with self.assertRaisesRegex(RepositoryError, "explicitly selected"):
            await apply(self.repo, self.target, "src/other.py", preview["proposal_sha256"])
        index = self.source / ".git/index"
        prior_index = index.read_bytes()
        result = self.cli("apply", "--approve", preview["proposal_sha256"], "src/calc.py")
        self.assertEqual(result["after"], preview["changes"][0]["after"])
        self.assertEqual(self.original.read_text(), "value = 4\n")
        self.assertEqual(index.read_bytes(), prior_index)
        self.assertEqual(git(self.source, "rev-parse", "HEAD").strip().decode(), self.commit)
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await apply(self.repo, self.target, "src/calc.py", preview["proposal_sha256"])

    async def test_late_source_change_compare_and_swap_rejects_without_overwriting(self):
        await prepare(self.repo, self.target, self.commit, ["src/calc.py"])
        (self.target / "workspace/src/calc.py").write_text("value = 4\n")
        review = await propose(self.repo, self.target)
        self.original.write_text("local change\n")
        with self.assertRaisesRegex(ValueError, "changed since"):
            await self.repo.workspace.replace_if_digest(
                "src/calc.py", review["changes"][0]["before"], "value = 4\n")
        self.assertEqual(self.original.read_text(), "local change\n")
