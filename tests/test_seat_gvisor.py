"""The seat shell under gVisor (runsc): the seat image's languages run, and the kernel the
container sees is not the host's (under Docker's own runtime it would be the same one).
Runs only where hosted CI registered runsc with Docker."""
import asyncio
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from xenteck.shell_tool import ShellTool
from xenteck.workspace import Workspace

IMAGE = os.environ.get("XENTECK_TEST_SEAT_IMAGE", "")
RUNTIME = os.environ.get("XENTECK_TEST_SHELL_RUNTIME", "")
DOCKER = shutil.which("docker") or "/usr/bin/docker"


@unittest.skipUnless(IMAGE and RUNTIME == "runsc" and Path(DOCKER).exists() and os.getuid() != 0,
                     "needs the seat image, runsc registered with Docker and an ordinary user")
class SeatUnderGVisor(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory())) / "work"
        self.work.mkdir()
        self.shell = ShellTool(Workspace(self.work), IMAGE, docker=DOCKER, runtime="runsc")

    def test_the_container_kernel_is_gvisor_and_the_languages_run(self):
        result = asyncio.run(self.shell.run(
            "uname -r; python3 -c 'print(2 + 3)'; node -e 'console.log(2 + 3)';"
            " pwsh -NoProfile -NonInteractive -Command '2 + 3'; echo $((2 + 3)); echo made > made.txt"))
        self.assertEqual(result["exit_code"], 0, result)
        lines = result["output"].split()
        self.assertNotEqual(lines[0], os.uname().release, result)
        self.assertEqual(lines[1:], ["5", "5", "5", "5"])
        self.assertEqual((self.work / "made.txt").stat().st_uid, os.getuid())
        print("The seat shell ran under gVisor: its kernel was not the host's and all four languages ran")

    def test_no_network_under_gvisor_either(self):
        result = asyncio.run(self.shell.run(
            "python3 -c 'import socket; socket.create_connection((\"1.1.1.1\", 53), 3)' 2>/dev/null && echo reached"
            " || echo refused"))
        self.assertEqual(result["output"].strip(), "refused", result)


if __name__ == "__main__":
    unittest.main()
