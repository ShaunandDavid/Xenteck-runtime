import asyncio
import contextlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from xenteck.project_tests import LABEL, ProjectTests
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
            import sys
            cmd = [sys.executable, "-m", "xenteck.project_tests", "--workspace", temp,
                   "--image", self.runner.image]
            env = os.environ | {"XT_TEST_LOCAL_SECRET": "local dummy not mounted"}
            for expected in (0, 1):
                with self.subTest(exit_code=expected):
                    import json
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
