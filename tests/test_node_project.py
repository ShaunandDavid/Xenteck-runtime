"""Exact Node project CLI contracts and opt-in real Docker execution."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import docker_batch, node_project as project
from xenteck.workspace import Workspace


class NodeProject(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "src").mkdir()
        (self.root / "test").mkdir()
        self.source = "src/sum.mjs"
        self.test = "test/sum.test.mjs"
        self.write(self.source, "export const sum = (a, b) => a + b;\n")
        self.write(self.test, """import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { sum } from '../src/sum.mjs';
test('reviewed sum', () => assert.equal(sum(2, 3), 5));
test('child process denied', () => {
  assert.throws(() => spawnSync(process.execPath, ['--version']), { code: 'ERR_ACCESS_DENIED' });
});
""")
        self.write("test/unselected.test.mjs", "throw new Error('unselected file loaded');\n")

    def write(self, path, text):
        (self.root / path).write_text(text, encoding="utf-8")

    def cli(self, command, *flags, root_dispatch=False):
        entry = ["xenteck.cli", "node-tests"] if root_dispatch else ["xenteck.node_tests"]
        return subprocess.run([sys.executable, "-m", *entry, "--workspace",
                               str(self.root), command, "--source", self.source, "--test", self.test,
                               *flags], capture_output=True, text=True, timeout=90)

    def review(self, *flags):
        result = self.cli("project-preview", *flags)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_exact_plan_is_separate_from_existing_snapshot_and_does_not_contact_docker(self):
        result = self.review()
        contract = result["run_contract"]
        self.assertEqual(contract["node_args"][-2:], ["--", "./" + self.test])
        self.assertIn("--test-isolation=none", contract["node_args"])
        self.assertIn("--network=none", contract["docker_policy"])
        self.assertNotEqual(result["run_sha256"], result["snapshot_sha256"])
        self.assertFalse(result["execution_enabled"])
        self.assertDictEqual(self.review()["manifest"], result["manifest"])
        self.write("test/unselected.test.mjs", "throw new Error('must stay unselected');\n")
        self.assertEqual(self.review()["run_sha256"], result["run_sha256"])
        self.assertNotEqual(self.review("--timeout", "20")["run_sha256"], result["run_sha256"])

    def test_stale_workspace_file_timeout_and_data_only_pin_do_not_reach_backend(self):
        workspace = Workspace(self.root)
        opt = (workspace, [self.source], [self.test])
        plan = self.review()
        with patch.object(project, "_execute", new_callable=AsyncMock) as backend:
            with self.assertRaises(project.NodeProjectMismatch):
                asyncio.run(project.run(*opt, 15, plan["snapshot_sha256"]))
            with self.assertRaises(project.NodeProjectMismatch):
                asyncio.run(project.run(*opt, 16, plan["run_sha256"]))
            with tempfile.TemporaryDirectory() as copy:
                target = Path(copy)
                for file in (self.source, self.test):
                    path = target / file
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes((self.root / file).read_bytes())
                with self.assertRaises(project.NodeProjectMismatch):
                    asyncio.run(project.run(Workspace(target), [self.source], [self.test],
                                            15, plan["run_sha256"]))
            self.write(self.source, "export const sum = (a, b) => a - b;\n")
            with self.assertRaises(project.NodeProjectMismatch):
                asyncio.run(project.run(*opt, 15, plan["run_sha256"]))
            backend.assert_not_awaited()

    def test_stale_exit_contract_matches_for_direct_module_and_root_cli(self):
        plan = self.review()
        self.write(self.source, "export const sum = (a, b) => a - b;\n")
        for root_dispatch in (False, True):
            with self.subTest(root_dispatch=root_dispatch):
                stale = self.cli("project-run", "--approve", plan["run_sha256"],
                                 root_dispatch=root_dispatch)
                self.assertEqual(stale.returncode, 3, stale.stderr)
                self.assertEqual(stale.stdout, "")
                self.assertIn("review differs; preview again", stale.stderr)
                invalid = self.cli("project-run", "--approve", "not-a-pin",
                                   root_dispatch=root_dispatch)
                self.assertEqual(invalid.returncode, 2, invalid.stderr)
                self.assertIn("exact lowercase Node run SHA-256", invalid.stderr)
        print("Both Node CLI entry points refused a stale run pin with exit 3")

    def test_exact_capture_passes_only_selected_bytes_after_approval(self):
        plan = self.review()
        with patch.object(project, "_execute", new_callable=AsyncMock, return_value={
                "image_id": "sha256:" + "a" * 64, "exit_code": 1, "output": "fixture failure"}) as backend:
            result = asyncio.run(project.run(Workspace(self.root), [self.source], [self.test],
                                              15, plan["run_sha256"]))
            files, contract, root = backend.await_args.args
            self.assertEqual(files, {name: (self.root / name).read_bytes() for name in (self.source, self.test)})
            self.assertEqual(contract, plan["run_contract"])
            self.assertEqual(root, self.root)
            self.assertEqual(result["exit_code"], 1)

    def test_image_inspection_rejects_local_tag_and_unrelated_digest(self):
        identity = "sha256:" + "3" * 64
        meta = {"Id": identity, "Os": "linux", "RepoDigests": ["node@" + project.BASE]}
        self.assertEqual(project._image_identity(meta), identity)
        for value in ([], ["locally-tagged@" + project.BASE], ["node@" + identity]):
            with self.assertRaises(ValueError):
                project._image_identity(meta | {"RepoDigests": value})

    def test_drift_before_attach_never_runs_and_checks_cleanup(self):
        plan = self.review()
        ident = "f" * 64
        image = "sha256:" + "3" * 64
        calls = []

        async def backend(args, limit):
            calls.append(args)
            if args[4:6] == ["image", "inspect"]:
                return 0, json.dumps([{"Id": image, "Os": "linux",
                                       "RepoDigests": ["node@" + project.BASE]}]).encode()
            if args[4] == "create":
                return 0, ident.encode()
            if args[4:6] == ["container", "inspect"]:
                return 0, b'[{"State":{"Status":"created"},"HostConfig":{"NetworkMode":"host"}}]'
            if args[4] == "rm":
                self.assertEqual(args[-1], ident)
                return 0, b""
            if args[4] == "ps":
                return 0, b""
            self.fail("unexpected call or attempted attach")

        with (
            patch.object(docker_batch, "socket_identity", return_value="same-socket"),
            patch.object(docker_batch.ProjectTests, "docker", side_effect=backend),
        ):
            with self.assertRaisesRegex(ValueError, "isolation policy"):
                asyncio.run(project.run(Workspace(self.root), [self.source], [self.test],
                                        15, plan["run_sha256"]))
        self.assertEqual([x[4] for x in calls], ["image", "create", "container", "rm", "ps"])

    @unittest.skipUnless(os.environ.get("XENTECK_NODE_PROJECT_TEST") == "1", "requires native local Docker")
    def test_native_docker_runs_only_reviewed_files_distinguishes_failure_and_removes_container(self):
        # 45 seconds, not the default 15: hosted CI's Docker once stalled for about 22 (2026-12-25), and how
        # long it takes is not what this test is about.
        room = ("--timeout", "45")
        original = self.review(*room)
        passed = self.cli("project-run", "--approve", original["run_sha256"], *room)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        receipt = json.loads(passed.stdout)
        self.assertEqual(receipt["exit_code"], 0)
        self.assertTrue(receipt["container_removed"])
        self.assertIn("ok 1 - reviewed sum", receipt["output"])
        self.assertIn("ok 2 - child process denied", receipt["output"])
        self.assertNotIn("unselected", receipt["output"])
        self.write(self.source, "export const sum = (a, b) => a - b;\n")
        stale = self.cli("project-run", "--approve", original["run_sha256"], *room)
        self.assertEqual(stale.returncode, 3, stale.stderr)
        self.assertEqual(stale.stdout, "")
        changed = self.review(*room)
        failed = self.cli("project-run", "--approve", changed["run_sha256"], *room)
        self.assertEqual(failed.returncode, 1, failed.stderr)
        receipt = json.loads(failed.stdout)
        self.assertEqual(receipt["exit_code"], 1)
        self.assertTrue(receipt["container_removed"])
        self.assertIn("not ok 1 - reviewed sum", receipt["output"])
        self.assertIn("ok 2 - child process denied", receipt["output"])
        print("Real Docker ran only reviewed Node files, caught a regression and confirmed cleanup")
