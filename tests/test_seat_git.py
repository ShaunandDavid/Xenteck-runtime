"""Seat Git: its own branch in an isolated clone, and pull requests to a local stand-in."""
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import OPEN_SEAT, Broker
from xenteck.repository import RepositoryError
from xenteck.seat_git import COMMIT, FORGE_SCOPE, PULL, SCOPE, WORKTREE, SeatGit
from xenteck.workspace import Workspace

GIT = shutil.which("git")
DONE = (ModelEvent("text", text="finished"), ModelEvent("done"))
ENV = {**os.environ, "GIT_AUTHOR_NAME": "operator", "GIT_AUTHOR_EMAIL": "operator@example.invalid",
       "GIT_COMMITTER_NAME": "operator", "GIT_COMMITTER_EMAIL": "operator@example.invalid"}


def call(tool, /, **arguments):
    return ModelEvent("tool", call=ToolCall(tool, arguments))


@unittest.skipUnless(GIT and hasattr(os, "geteuid"), "needs Git and POSIX")
class SeatGitTools(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        (self.work / "app.py").write_text("print('hello')\n")
        for args in (["init", "-q", "-b", "main"], ["add", "app.py"], ["commit", "-q", "-m", "start"]):
            self.git(*args)
        self.forge = self.root / "forge"
        self.forge.mkdir(mode=0o700)
        self.ws = Workspace(self.work)

    def git(self, *args, cwd=None):
        return subprocess.run([GIT, *args], cwd=cwd or self.work, env=ENV, check=True, capture_output=True,
                              text=True).stdout

    def operator_view(self):
        return (self.git("rev-parse", "HEAD"), self.git("for-each-ref", "refs/heads"),
                self.git("status", "--porcelain"), self.git("diff", "--cached"), (self.work / "app.py").read_text())

    def tools(self, forge=True):
        return SeatGit(self.ws, GIT, forge=self.forge if forge else None)

    def test_the_seat_commits_on_its_own_branch_and_the_operator_checkout_is_unchanged(self):
        before = self.operator_view()
        provider = ScriptedProvider({
            0: (call(WORKTREE, name="fix"), ModelEvent("done")),
            1: (call("file.write", path=".worktrees/fix/app.py", text="print('fixed')\n"), ModelEvent("done")),
            2: (call(COMMIT, name="fix", message="Fix the greeting"), ModelEvent("done")), 3: DONE})
        ledger = Ledger(self.root / "ledger.sqlite")
        engine = Engine(ledger, ProviderRegistry({"fixture": provider}),
                        Broker([*self.ws.specs(), *self.tools().specs()]), workspace=self.ws.identity())
        task = ledger.create("fix it", scopes=("files:read", "files:write", OPEN_SEAT, SCOPE),
                             workspace=self.ws.identity(), profile="fixture", max_turns=10)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        results = {e["payload"]["name"]: e["payload"] for e in ledger.events(task) if e["kind"] == "tool_result"}
        self.assertEqual([r["status"] for r in results.values()], ["ok", "ok", "ok"])
        made = json.loads(results[COMMIT]["content"])
        clone = self.work / ".worktrees" / "fix"
        self.assertEqual(self.git("show", "seat/fix:app.py", cwd=clone), "print('fixed')\n")
        self.assertEqual(self.git("log", "-1", "--format=%H %an <%ae> %s", "seat/fix", cwd=clone).strip(),
                         f"{made['commit']} XenTeck seat <seat@xenteck.invalid> Fix the greeting")
        self.assertEqual(self.operator_view(), before)
        self.assertFalse((self.work / ".git" / "worktrees").exists())
        print("The seat committed on its own branch in an isolated clone and the operator's checkout was unchanged")

    def test_a_pull_request_reaches_only_the_local_forge_and_is_never_forced(self):
        tools = self.tools()
        asyncio.run(tools.worktree("feature"))
        clone = self.work / ".worktrees" / "feature"
        (clone / "new.txt").write_text("one\n")
        first = asyncio.run(tools.commit("feature", "Add new.txt"))
        opened = asyncio.run(tools.pull_request("feature", "Add new.txt", "Body text"))
        self.assertEqual((opened["number"], opened["head"], opened["base"], opened["commit"]),
                         (1, "seat/feature", "main", first["commit"]))
        bare = self.forge / "repo.git"
        self.assertEqual(self.git("--git-dir", str(bare), "rev-parse", "seat/feature"), first["commit"] + "\n")
        self.assertEqual(self.git("--git-dir", str(bare), "rev-parse", "main"), self.git("rev-parse", "HEAD"))
        record = json.loads((self.forge / "pulls" / "1.json").read_text())
        self.assertEqual((record["title"], record["body"], record["base"]), ("Add new.txt", "Body text", "main"))
        (clone / "new.txt").write_text("two\n")
        asyncio.run(tools.commit("feature", "Change new.txt"))
        self.assertEqual(asyncio.run(tools.pull_request("feature", "Again"))["number"], 2)
        # Rewritten history in the clone is not forced over what the forge already holds.
        self.git("reset", "-q", "--hard", "HEAD~2", cwd=clone)
        (clone / "other.txt").write_text("x\n")
        asyncio.run(tools.commit("feature", "Diverge"))
        with self.assertRaises(RepositoryError):
            asyncio.run(tools.pull_request("feature", "Forced?"))
        self.assertFalse((self.forge / "pulls" / "3.json").exists())
        print("A pull request reached only the operator's local forge and a diverged branch was never forced")

    def test_a_clone_the_shell_tampered_with_is_refused(self):
        tools = self.tools()
        asyncio.run(tools.worktree("t"))
        clone = self.work / ".worktrees" / "t"
        (clone / "x.txt").write_text("x\n")
        config = clone / ".git" / "config"
        original = config.read_text()
        for tampered in ("[core]\n\tfsmonitor = touch /tmp/owned\n", "[filter \"x\"]\n\tclean = touch /tmp/owned\n",
                         "[include]\n\tpath = /etc/gitconfig\n"):
            config.write_text(original + tampered)
            with self.assertRaises(RepositoryError):
                asyncio.run(tools.commit("t", "should not run"))
        config.write_text(original)
        self.git("switch", "-q", "-c", "elsewhere", cwd=clone)
        with self.assertRaisesRegex(ValueError, "no longer on its branch"):
            asyncio.run(tools.commit("t", "wrong branch"))
        self.git("switch", "-q", "seat/t", cwd=clone)
        # A .git file that points at the operator's repository is not a clone of our own.
        shutil.rmtree(clone / ".git")
        (clone / ".git").write_text(f"gitdir: {self.work / '.git'}\n")
        with self.assertRaises(RepositoryError):
            asyncio.run(tools.commit("t", "redirected"))
        shutil.rmtree(self.work / ".worktrees")
        (self.root / "elsewhere").mkdir()
        (self.work / ".worktrees").symlink_to(self.root / "elsewhere")
        with self.assertRaises(RepositoryError):
            asyncio.run(tools.worktree("u"))
        self.assertEqual(list((self.root / "elsewhere").iterdir()), [])
        self.assertFalse(Path("/tmp/owned").exists())

    def test_names_messages_and_empty_commits_are_checked(self):
        tools = self.tools()
        for bad in ("", "Upper", "../x", "a" * 41, "-dash", 3):
            with self.assertRaises(ValueError):
                asyncio.run(tools.worktree(bad))
        asyncio.run(tools.worktree("ok"))
        with self.assertRaisesRegex(ValueError, "already exists"):
            asyncio.run(tools.worktree("ok"))
        with self.assertRaisesRegex(ValueError, "nothing changed"):
            asyncio.run(tools.commit("ok", "empty"))
        for bad in ("", "  ", "x" * 2001, "nul\0"):
            with self.assertRaises(ValueError):
                asyncio.run(tools.commit("ok", bad))
        with self.assertRaisesRegex(ValueError, "no worktree named"):
            asyncio.run(tools.commit("missing", "message"))
        exclude = (self.work / ".git" / "info" / "exclude").read_text().splitlines()
        self.assertEqual(exclude.count("/.worktrees/"), 1)

    def test_the_forge_is_optional_private_and_outside_the_workspace(self):
        self.assertNotIn(PULL, [spec.name for spec in self.tools(forge=False).specs()])
        with self.assertRaisesRegex(ValueError, "no local forge"):
            asyncio.run(self.tools(forge=False).pull_request("x", "title"))
        inside = self.work / "forge"
        inside.mkdir(mode=0o700)
        with self.assertRaises(ValueError):
            SeatGit(self.ws, GIT, forge=inside)
        public = self.root / "public"
        public.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            SeatGit(self.ws, GIT, forge=public)

    def test_the_command_line_seat_offers_the_tools_and_scopes(self):
        _, engine = build_runtime(self.root / "cli.sqlite", self.ws, None, seat_budget="open", git_executable=GIT,
                                  seat_forge=str(self.forge))
        self.assertTrue({WORKTREE, COMMIT, PULL} <= set(engine.broker.specs))
        self.assertTrue({SCOPE, FORGE_SCOPE} <= set(open_seat_scopes(engine)))
        _, plain = build_runtime(self.root / "plain.sqlite", self.ws, None, seat_budget="open")
        self.assertFalse({WORKTREE, COMMIT, PULL} & set(plain.broker.specs))
        with self.assertRaises(ValueError):
            build_runtime(self.root / "bad.sqlite", self.ws, None, seat_forge=str(self.forge))


if __name__ == "__main__":
    unittest.main()
