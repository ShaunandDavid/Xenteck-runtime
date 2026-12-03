import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xenteck.cli import build_runtime
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace

GIT = shutil.which("git")


def git(root, *args):
    return subprocess.check_output([GIT, "-C", str(root), *args], stderr=subprocess.DEVNULL,
                                   env={"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
                                        "GIT_AUTHOR_NAME": "Fixture", "GIT_COMMITTER_NAME": "Fixture",
                                        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                                        "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}, timeout=5)


def initialize(root):
    git(root, "init", "--quiet", "--initial-branch=fixture")
    git(root, "add", "--", ".")
    git(root, "commit", "--quiet", "-m", "fixture base")


@unittest.skipUnless(GIT, "requires trusted local Git")
class GitViews(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "repo"
        self.root.mkdir()
        (self.root / "src").mkdir()
        self.path = self.root / "src/work.py"
        self.path.write_text("value = 1\n")
        (self.root / ".env").write_text("synthetic fixture")
        initialize(self.root)
        self.gitdir = self.root / ".git"
        self.repo = Repository(Workspace(self.root), GIT)

    async def test_cli_reads_history_and_filters_private_tracked_paths(self):
        stdout = subprocess.check_output([
            sys.executable, "-m", "xenteck.repository", "--workspace", str(self.root), "tracked"
        ], timeout=10, env=os.environ | {"GIT_DIR": "/not-the-selected-repo"})
        self.assertEqual(json.loads(stdout), {"paths": ["src/work.py"], "truncated": False})
        history = await self.repo.history()
        self.assertEqual(history["commits"][0]["commit"], git(self.root, "rev-parse", "HEAD").strip().decode())

    async def test_index_worktree_and_undo_with_unchanged_git_metadata(self):
        index = self.gitdir / "index"
        initial = index.read_bytes()
        clean = await self.repo.inspect("src/work.py")
        self.assertFalse(clean["staged"])
        self.assertFalse(clean["working_content_changed"])
        self.path.write_text("value = 2\n")
        git(self.root, "add", "--", "src/work.py")
        staged = index.read_bytes()
        self.path.write_text("value = 3\n")
        view = await self.repo.inspect("src/work.py")
        self.assertTrue(view["staged"])
        self.assertTrue(view["working_content_changed"])
        self.assertIn("+value = 2", view["staged_diff"]["text"])
        self.assertIn("+value = 3", view["working_diff"]["text"])
        self.assertEqual(index.read_bytes(), staged)
        git(self.root, "restore", "--staged", "--", "src/work.py")
        self.path.write_text("value = 1\n")
        self.assertEqual(await self.repo.inspect("src/work.py"), clean)
        self.assertTrue(initial)

    async def test_checks_only_tracked_paths_and_does_not_follow_symlinks(self):
        for path in ("../work.py", ".env", "/etc/hosts", "src/../.git/config", "src/work.py\n"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                await self.repo.inspect(path)
        with self.assertRaises(RepositoryError):
            await self.repo.inspect("other.py")
        self.path.unlink()
        deleted = await self.repo.inspect("src/work.py")
        self.assertTrue(deleted["working_content_changed"])
        self.assertIsNone(deleted["working_sha256"])
        self.path.symlink_to(self.root / ".env")
        with self.assertRaises(OSError):
            await self.repo.inspect("src/work.py")

    async def test_rejects_git_includes_filters_and_unsafe_metadata(self):
        config = self.gitdir / "config"
        safe = config.read_text()
        for extra in ("[include]\n path = /no/such/file\n",
                      '[filter "fixture"]\n clean = false\n',
                      "[core]\n fsmonitor = /no/such/file\n"):
            config.write_text(safe + extra)
            with self.assertRaisesRegex(RepositoryError, "allowlist"):
                await self.repo.tracked()
        config.write_text(safe)
        alternate = self.gitdir / "objects/info/alternates"
        alternate.write_text("/no/such/objects\n")
        with self.assertRaisesRegex(RepositoryError, "external objects"):
            await self.repo.tracked()
        alternate.unlink()
        (self.gitdir / "refs/stub").symlink_to(self.root / ".env")
        with self.assertRaisesRegex(RepositoryError, "ordinary local"):
            await self.repo.tracked()

    async def test_denies_gitfile_and_output_overload(self):
        other = self.root.parent / "other"
        other.mkdir()
        gitfile = other / ".git"
        gitfile.write_text(f"gitdir: {self.gitdir}\n")
        repo = Repository(Workspace(other), GIT)
        with self.assertRaisesRegex(RepositoryError, "local .git directory"):
            await repo.history()
        with self.assertRaisesRegex(RepositoryError, "byte limit"):
            await self.repo._git("ls-files", "-z", limit=4)

    async def test_absent_worktree_cannot_return_stored_secret(self):
        (self.root / ".env").unlink()
        with self.assertRaises(ValueError):
            await self.repo.inspect(".env")

    async def test_fixture_agent_has_no_git_authority_without_explicit_scope(self):
        workspace = Workspace(self.root)
        bound = workspace.identity()
        ledger = Ledger(self.root.parent / "tasks.sqlite")
        provider = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("git.inspect", {"path": "src/work.py"})), ModelEvent("done")),
            1: (ModelEvent("text", "Inspected the file."), ModelEvent("done")),
        })
        engine = Engine(ledger, ProviderRegistry({"fixture": provider}), Broker(self.repo.specs()), workspace=bound)
        denied = ledger.create("read", scopes=("files:read",), workspace=bound)
        await engine.run(denied)
        self.assertTrue(any(event["kind"] == "tool_denied" for event in ledger.events(denied)))
        allowed = ledger.create("read", scopes=("git:read",), workspace=bound)
        self.assertEqual((await engine.run(allowed))["state"], "COMPLETE")
        result = next(event["payload"] for event in ledger.events(allowed) if event["kind"] == "tool_result")
        self.assertEqual(result["status"], "ok")
        self.assertIn("src/work.py", result["content"])
        self.assertNotIn("git.write", engine.broker.specs)
        self.assertEqual(set(self.repo.specs()[i].name for i in range(3)),
                         {"git.tracked", "git.history", "git.inspect"})

    def test_cli_opt_in_persists_scope_and_no_flag_does_not_load_git_tools(self):
        db = self.root.parent / "cli.sqlite"
        base = [sys.executable, "-m", "xenteck.cli", "--db", str(db), "--workspace", str(self.root)]
        denied = json.loads(subprocess.check_output(base + ["start", "--queue-only", "fixture"], timeout=10))
        enabled = json.loads(subprocess.check_output(
            base + ["--git-read", "start", "--queue-only", "fixture"], timeout=10))
        ledger, off = build_runtime(db, Workspace(self.root))
        _, on = build_runtime(db, Workspace(self.root), git_executable=GIT)
        self.assertNotIn("git:read", json.loads(ledger.get(denied["id"])["scopes"]))
        self.assertIn("git:read", json.loads(ledger.get(enabled["id"])["scopes"]))
        self.assertNotIn("git.inspect", off.broker.specs)
        self.assertIn("git.inspect", on.broker.specs)
