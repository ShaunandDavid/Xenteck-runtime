import asyncio
import contextlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.project_tests import LABEL, ProjectTests
from xenteck.repository import Repository
from test_repository import GIT, initialize
from xenteck.sandbox import SandboxUnavailable
from xenteck.workspace import Workspace

IMAGE = "python@sha256:" + "e" * 64
FILES = ["src/calc.py", "tests/test_calc.py"]
TEST_CODE = '''
import os
import socket
import unittest
from pathlib import Path
from calc import add

class TestProject(unittest.TestCase):
    def test_edited_file(self):
        self.assertEqual(add(2, 4), 6)

    def test_only_selected_files_and_no_egress(self):
        self.assertEqual(set(os.listdir('/fixture')), {'tests', 'src'})
        self.assertFalse(Path('/var/run/docker.sock').exists())
        self.assertFalse(Path('/fixture/.env').exists())
        self.assertIsNone(os.getenv('XT_TEST_LOCAL_SECRET'))
        with self.assertRaises(OSError):
            socket.create_connection(('192.0.2.1', 9), timeout=1)
        with self.assertRaises(OSError):
            Path('/fixture/src/calc.py').write_text('unwanted mutation')
'''


def fixture(root):
    (root / "src").mkdir()
    (root / "src/calc.py").write_text("def add(a, b): return a + b\n")
    (root / "tests").mkdir()
    (root / "tests/test_calc.py").write_text(TEST_CODE)
    (root / ".env").write_text("dummy fixture value")
    (root / "unselected.py").write_text("unselected fixture source")
    return Workspace(root)


class ProjectBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_snapshot_changes_when_input_changes_and_rejects_stale_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            runner = ProjectTests("/usr/bin/docker", temp + "/not-a-socket", IMAGE)
            manifest, approved, _ = await runner.snapshot(workspace, FILES)
            self.assertEqual(set(manifest["files"]), set(FILES))
            self.assertEqual(approved, (await runner.snapshot(workspace, FILES[::-1]))[1])
            (root / "src/calc.py").write_text("def add(a, b): return a * b\n")
            with self.assertRaisesRegex(ValueError, "approval does not match"):
                await runner.run_tests(workspace, FILES, approved)
            with self.assertRaisesRegex(SandboxUnavailable, "socket"):
                await runner.run_tests(workspace, FILES, (await runner.snapshot(workspace, FILES))[1])

    async def test_manifest_denies_symlinks_private_paths_and_non_python(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "link.py").symlink_to("unselected.py")
            runner = ProjectTests("/usr/bin/docker", "/var/run/docker.sock", IMAGE)
            for path in (".env", ".git/test.py", "../private.py", "tests/./test_calc.py", "--other.py"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    await runner.snapshot(workspace, FILES + [path])
            with self.assertRaises(OSError):
                await runner.snapshot(workspace, FILES + ["link.py"])
            with self.assertRaises(ValueError):
                await runner.snapshot(workspace, FILES + [FILES[0]])


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires a preloaded fixture image")
class ProjectContainerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.runner = ProjectTests(shutil.which("docker"), "/var/run/docker.sock",
                                   os.environ["XENTECK_TEST_SANDBOX_IMAGE"], timeout=25)

    def containers(self, *args):
        return subprocess.check_output(self.runner.base() + [
            "ps", "--quiet", "--filter", f"label={LABEL}", *args], timeout=5).splitlines()

    async def test_approved_cli_runs_real_tests_and_detects_regression(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fixture(root)
            cmd = [sys.executable, "-m", "xenteck.project_tests", "--workspace", temp,
                   "--image", self.runner.image]
            env = os.environ | {"XT_TEST_LOCAL_SECRET": "local dummy not mounted"}
            for expected in (0, 1):
                with self.subTest(exit_code=expected):
                    approved = json.loads(subprocess.check_output(cmd + FILES, env=env, timeout=8))["snapshot"]
                    call = subprocess.run(cmd + ["--approve", approved, *FILES], env=env,
                                          capture_output=True, timeout=35)
                    self.assertEqual(call.returncode, expected, call.stdout + call.stderr)
                    self.assertIn("Ran 2 tests", json.loads(call.stdout)["output"])
                    self.assertEqual(self.containers("--all"), [])
                    (root / "src/calc.py").write_text("def add(a, b): return a * b\n")

    async def test_cancellation_removes_running_container(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "tests/test_calc.py").write_text(
                "import time, unittest\nclass TestSlow(unittest.TestCase):\n"
                "    def test_slow(self): time.sleep(60)\n")
            approved = (await self.runner.snapshot(workspace, FILES))[1]
            job = asyncio.create_task(self.runner.run_tests(workspace, FILES, approved))
            try:
                async with asyncio.timeout(10):
                    while not await asyncio.to_thread(self.containers):
                        if job.done():
                            await job
                            self.fail("test was not running")
                        await asyncio.sleep(0.1)
            finally:
                job.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await job
            self.assertTrue(job.cancelled())
            self.assertEqual(self.containers("--all"), [])

    async def test_excess_output_removes_container(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "tests/test_calc.py").write_text(
                "import unittest\nclass TestLoud(unittest.TestCase):\n"
                "    def test_loud(self): print('a' * 20_000)\n")
            approved = (await self.runner.snapshot(workspace, FILES))[1]
            with self.assertRaisesRegex(SandboxUnavailable, "output exceeded"):
                await self.runner.run_tests(workspace, FILES, approved)
            self.assertEqual(self.containers("--all"), [])

    @unittest.skipUnless(GIT, "requires trusted local Git")
    async def test_approved_runtime_patch_changes_real_test_outcome_and_can_be_undone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            project = root / "repo"
            project.mkdir()
            workspace = fixture(project)
            ledger = Ledger(root / "events.sqlite")
            relative = "src/calc.py"
            original = "def add(a, b): return a - b\n"
            corrected = "def add(a, b): return a + b\n"
            await workspace.write(relative, original)
            initialize(project)
            repo = Repository(workspace, GIT)
            clean = await repo.inspect(relative)
            self.assertFalse(clean["working_content_changed"])

            async def run_expected(code):
                _, digest, _ = await self.runner.snapshot(workspace, FILES)
                result = await self.runner.run_tests(workspace, FILES, digest)
                self.assertEqual(result["exit_code"], code, result["output"])
                self.assertIn("Ran 2 tests", result["output"])

            async def edit(before, after):
                preview = await workspace.diff(relative, after)
                call = ToolCall("file.patch", {"path": relative, "old": before,
                                              "new": after, "expected_sha256": preview["sha256"]})
                provider = ScriptedProvider({0: (ModelEvent("tool", call=call), ModelEvent("done")),
                                             1: (ModelEvent("text", "Made the approved patch."), ModelEvent("done"))})
                identity = workspace.identity()
                task = ledger.create("Apply the fixture patch", scopes=("files:write",), workspace=identity)
                providers = ProviderRegistry({"fixture": provider})
                engine = Engine(ledger, providers, Broker(workspace.specs()), workspace=identity)
                self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
                self.assertEqual(await workspace.read(relative), before)
                operation = next(event["payload"]["operation"] for event in ledger.events(task)
                                 if event["kind"] == "tool_pending")
                reopened = Ledger(ledger.path)
                reopened.approve(task, operation, "allow", "operator")
                resumed = Engine(reopened, providers, Broker(workspace.specs()), workspace=identity)
                self.assertEqual((await resumed.run(task))["state"], "COMPLETE")
                self.assertEqual(await workspace.read(relative), after)

            await run_expected(1)
            await edit(original, corrected)
            await run_expected(0)
            self.assertTrue((await repo.inspect(relative))["working_content_changed"])
            await edit(corrected, original)
            await run_expected(1)
            self.assertEqual(await repo.inspect(relative), clean)
            self.assertEqual(self.containers("--all"), [])

    async def test_deadline_removes_container(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            workspace = fixture(root)
            (root / "tests/test_calc.py").write_text(
                "import time, unittest\nclass TestSlow(unittest.TestCase):\n"
                "    def test_slow(self): time.sleep(60)\n")
            runner = ProjectTests(self.runner.executable, self.runner.socket, self.runner.image, timeout=3)
            approved = (await runner.snapshot(workspace, FILES))[1]
            with self.assertRaisesRegex(SandboxUnavailable, "time limit"):
                await runner.run_tests(workspace, FILES, approved)
            self.assertEqual(self.containers("--all"), [])
