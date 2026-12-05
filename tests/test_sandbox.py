import os
from pathlib import Path
import shutil
import tempfile
import unittest

from xenteck.sandbox import PythonSyntaxSandbox, SandboxUnavailable
from xenteck.workspace import Workspace

IMAGE = "python@sha256:" + "d" * 64


class BoundaryTests(unittest.IsolatedAsyncioTestCase):
    def test_rejects_unpinned_image_and_uses_deny_by_default_flags(self):
        with self.assertRaises(ValueError):
            PythonSyntaxSandbox("/usr/bin/docker", "/var/run/docker.sock", "python:latest")
        runner = PythonSyntaxSandbox("/usr/bin/docker", "/var/run/docker.sock", IMAGE)
        argv = runner.command("xenteck-" + "a" * 32, Path("/tmp/staged-input"))
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--pull=never",
                     "--security-opt=no-new-privileges", "--user=65534:65534"):
            self.assertIn(flag, argv)
        self.assertIn("type=bind,src=/tmp/staged-input,dst=/fixture,readonly,bind-propagation=rprivate", argv)
        self.assertNotIn("--privileged", argv)

    async def test_missing_socket_refuses_without_host_fallback(self):
        with tempfile.TemporaryDirectory() as temp:
            runner = PythonSyntaxSandbox("/usr/bin/docker", temp + "/unavailable.sock", IMAGE)
            with self.assertRaises(SandboxUnavailable):
                await runner.check(Workspace(temp), "fixture.py")


@unittest.skipUnless(os.environ.get("XENTECK_TEST_SANDBOX_IMAGE"), "requires a preloaded fixture image")
class ContainerTests(unittest.IsolatedAsyncioTestCase):
    async def test_isolated_container_parses_but_never_executes_fixture(self):
        runner = PythonSyntaxSandbox(shutil.which("docker"), "/var/run/docker.sock",
                                     os.environ["XENTECK_TEST_SANDBOX_IMAGE"], timeout=40)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "fixture.py"
            path.write_text("raise RuntimeError('input code must never run')\n")
            self.assertEqual(await runner.check(Workspace(temp), "fixture.py"), {"valid": True})
            path.write_text("def broken(:\n")
            result = await runner.check(Workspace(temp), "fixture.py")
            self.assertFalse(result["valid"])
            self.assertEqual(result["line"], 1)
