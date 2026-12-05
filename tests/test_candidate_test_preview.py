"""Connect real disposable Git review bytes to a non-executing test preview."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from test_repository import GIT, git, initialize
from xenteck.checkout import export_bundle, materialize, prepare, preview_candidate_tests
from xenteck.project_tests import ProjectTests
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace

IMAGE = "python@sha256:" + "1" * 64
PATHS = ["src/value.py", "tests/test_value.py"]


@unittest.skipUnless(GIT, "requires trusted local Git")
class CandidateTestPreview(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        for name in PATHS:
            path = self.source / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("raise RuntimeError('PRIVATE fixture must not execute')\n")
        (self.source / "README.md").write_text("Unexecuted fixture\n")
        initialize(self.source)
        self.head = git(self.source, "rev-parse", "HEAD").strip().decode()
        self.repo = Repository(Workspace(self.source), GIT)
        self.task = self.root / "task"
        self.bundle = self.root / "review.json"
        self.candidate = self.root / "candidate"
        await prepare(self.repo, self.task, self.head, PATHS + ["README.md"])
        (self.task / "workspace/src/value.py").write_text("raise RuntimeError('PRIVATE reviewed replacement')\n")
        exported = await export_bundle(self.repo, self.task, self.bundle)
        self.pin = exported["bundle_sha256"]
        await materialize(self.repo, self.bundle, self.candidate, self.pin)

    def cli(self, *paths, timeout=20):
        return subprocess.run([
            sys.executable, "-m", "xenteck.checkout", "--source", str(self.source),
            "--destination", str(self.candidate), "candidate-test-preview",
            "--expect", self.pin, "--image", IMAGE, "--timeout", str(timeout),
            str(self.bundle), *paths,
        ], capture_output=True, timeout=12)

    async def test_preview_matches_existing_cli_without_docker_execution_or_private_data(self):
        index = (self.source / ".git/index").read_bytes()
        witness = self.cli(*PATHS)
        self.assertEqual(witness.returncode, 0, witness.stderr)
        preview = json.loads(witness.stdout)
        old = subprocess.run([
            sys.executable, "-m", "xenteck.project_tests", "--workspace", str(self.candidate / "workspace"),
            "--docker", "/does/not/exist", "--image", IMAGE, "--timeout", "20", *PATHS,
        ], capture_output=True, timeout=12)
        self.assertEqual(old.returncode, 0, old.stderr)
        reference = json.loads(old.stdout)
        self.assertEqual(preview["snapshot"], reference["snapshot"])
        self.assertEqual(preview["files"], reference["manifest"]["files"])
        self.assertEqual(preview["runner"], reference["manifest"]["runner"])
        self.assertEqual(preview["bundle_sha256"], self.pin)
        self.assertEqual(preview["commit"], self.head)
        self.assertIs(preview["authorizes_execution"], False)
        self.assertNotIn(b"PRIVATE", witness.stdout)
        self.assertNotIn(str(self.root).encode(), witness.stdout)
        self.assertEqual(index, (self.source / ".git/index").read_bytes())
        self.assertEqual(self.cli(*PATHS[::-1]).stdout, witness.stdout)
        self.assertNotEqual(json.loads(self.cli(*PATHS, timeout=21).stdout)["snapshot"], preview["snapshot"])

    async def test_unselected_nonpython_duplicate_and_escaping_files_do_not_issue_preview(self):
        for paths in (["../source/src/value.py", PATHS[1]], PATHS + ["README.md"],
                      [PATHS[0]], [PATHS[1], PATHS[1]], PATHS + [str(self.bundle)]):
            with self.subTest(paths=paths):
                result = self.cli(*paths)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")

    async def test_bytes_replaced_during_handoff_do_not_reach_an_output_or_docker(self):
        snapshot = ProjectTests.snapshot

        async def changed(runner, workspace, paths):
            (workspace.root / PATHS[1]).write_text("# changed after candidate verification\n")
            return await snapshot(runner, workspace, paths)

        with (patch.object(ProjectTests, "snapshot", changed),
              patch.object(ProjectTests, "docker", new_callable=AsyncMock) as docker):
            with self.assertRaisesRegex(RepositoryError, "changed before test snapshot"):
                await preview_candidate_tests(self.repo, self.bundle, self.candidate, self.pin, PATHS, IMAGE)
            docker.assert_not_awaited()

    async def test_workspace_replacement_cannot_reuse_another_workspace_pin(self):
        snapshot = ProjectTests.snapshot

        async def crossed(runner, workspace, paths):
            before = workspace.root
            moved = self.root / "moved"
            before.rename(moved)
            before.mkdir(mode=0o700)
            for path in paths:
                target = before / path
                target.parent.mkdir(exist_ok=True)
                target.write_bytes((moved / path).read_bytes())
            return await snapshot(runner, workspace, paths)

        with patch.object(ProjectTests, "snapshot", crossed):
            with self.assertRaisesRegex(RepositoryError, "changed before test snapshot"):
                await preview_candidate_tests(self.repo, self.bundle, self.candidate, self.pin, PATHS, IMAGE)
