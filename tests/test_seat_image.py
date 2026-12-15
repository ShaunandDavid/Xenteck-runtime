"""The seat image recipe (infra/seat): all four languages run in the seat's real networkless shell.

Runs only where an image built from the recipe is named in XENTECK_TEST_SEAT_IMAGE (hosted CI builds it).
"""
import asyncio
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from xenteck.shell_tool import LABEL, ShellTool
from xenteck.workspace import Workspace

IMAGE = os.environ.get("XENTECK_TEST_SEAT_IMAGE", "")
DOCKER = shutil.which("docker") or "/usr/bin/docker"


@unittest.skipUnless(IMAGE and Path(DOCKER).exists() and hasattr(os, "getuid") and os.getuid() != 0,
                     "needs an image built from infra/seat, local Docker and an ordinary user")
class SeatImage(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.shell = ShellTool(Workspace(self.work), IMAGE, docker=DOCKER)

    def test_python_node_bash_and_powershell_run_in_the_networkless_shell(self):
        (self.work / "hello.ps1").write_text("Write-Output (\"pwsh:\" + (2 + 3))\n")
        (self.work / "hello.js").write_text("console.log('node:' + (2 + 3));\n")
        result = asyncio.run(self.shell.run(
            "python3 -c 'print(\"python:\", 2 + 3)'; node hello.js; echo bash:$((2 + 3));"
            " pwsh -NoLogo -NoProfile -NonInteractive -File hello.ps1; ls /sys/class/net"))
        self.assertEqual(result["exit_code"], 0, result)
        self.assertEqual(result["output"].split(), ["python:", "5", "node:5", "bash:5", "pwsh:5", "lo"])
        self.assertEqual(subprocess.run([DOCKER, "ps", "--all", "--quiet", "--filter", "label=" + LABEL],
                                        capture_output=True, text=True, check=True).stdout.strip(), "")
        print("The seat image ran Python, Node, Bash and PowerShell in a networkless container")

    def test_the_workspace_files_the_languages_write_belong_to_the_operator(self):
        result = asyncio.run(self.shell.run(
            "python3 -c 'open(\"p.txt\",\"w\").write(\"p\")'; node -e 'require(\"fs\").writeFileSync(\"n.txt\",\"n\")';"
            " pwsh -NoProfile -NonInteractive -Command 'Set-Content -Path w.txt -Value w -NoNewline'"))
        self.assertEqual(result["exit_code"], 0, result)
        for name in ("p.txt", "n.txt", "w.txt"):
            self.assertEqual((self.work / name).stat().st_uid, os.getuid(), name)

    def test_an_allow_listed_package_installs_with_no_network_and_imports(self):
        from xenteck.wheel_fixture import _assemble
        packages = self.root / "packages"
        packages.mkdir(mode=0o755)
        (packages / "allowed_probe-1.0-py3-none-any.whl").write_bytes(
            _assemble("allowed-probe", "allowed_probe", "1.0", b"VALUE = 'installed offline'\n"))
        (packages / "allow.txt").write_text("allowed-probe\n")
        shell = ShellTool(Workspace(self.work), IMAGE, docker=DOCKER, packages=packages)
        result = asyncio.run(shell.install("allowed-probe"))
        self.assertTrue(result["installed"], result)
        ran = asyncio.run(shell.run("python3 -c 'import allowed_probe; print(allowed_probe.VALUE)'"))
        self.assertEqual(ran["output"].strip(), "installed offline", ran)
        print("The seat image installed an allow-listed package from the wheelhouse with no network and imported it")


if __name__ == "__main__":
    unittest.main()
