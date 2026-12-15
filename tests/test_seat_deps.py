"""deps.install: allow-listed Python packages from the operator's wheelhouse, usable in the seat shell."""
import asyncio
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from seat_acceptance import FAKE_DOCKER, IMAGE
from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.shell_tool import DEPS, DEPS_SCOPE, PACKAGES, ShellTool, ShellUnavailable
from xenteck.wheel_fixture import _assemble
from xenteck.workspace import Workspace


@unittest.skipUnless(sys.platform.startswith("linux") and os.getuid() != 0, "needs Linux and an ordinary user")
class SeatDeps(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.log = self.root / "docker.jsonl"
        self.docker = self.root / "docker"
        self.docker.write_text(FAKE_DOCKER.format(python=sys.executable, log=str(self.log)))
        self.docker.chmod(0o755)
        self.sock = self.root / "docker.sock"
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(self.sock))
        self.addCleanup(server.close)
        self.packages = self.root / "packages"
        self.packages.mkdir(mode=0o755)
        for project, value in (("allowed-probe", "allowed"), ("other-probe", "other")):
            module = project.replace("-", "_")
            (self.packages / f"{module}-1.0-py3-none-any.whl").write_bytes(
                _assemble(project, module, "1.0", f"VALUE = {value!r}\n".encode()))
        (self.packages / "allow.txt").write_text("# the operator's list\nAllowed_Probe  # any spelling\n")

    def shell(self, packages=True):
        return ShellTool(self.ws, IMAGE, docker=str(self.docker), socket=str(self.sock),
                         packages=self.packages if packages else None)

    def runs(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines() if line.startswith('["run"')]

    def test_an_allow_listed_package_installs_and_the_shell_finds_it(self):
        shell = self.shell()
        result = asyncio.run(shell.install("allowed.probe"))
        self.assertEqual((result["package"], result["installed"], result["where"]), ("allowed-probe", True, PACKAGES))
        self.assertTrue((self.work / PACKAGES / "allowed_probe" / "__init__.py").exists())
        ran = asyncio.run(shell.run("python3 -c 'import allowed_probe; print(allowed_probe.VALUE)'"))
        self.assertEqual(ran["output"].strip(), "allowed")
        install, later = self.runs()
        wheelhouse = f"type=bind,src={self.packages},dst=/packages,readonly,bind-propagation=rprivate"
        self.assertIn(wheelhouse, install)
        self.assertNotIn(wheelhouse, later)  # mounted for the install only
        for argv in (install, later):
            self.assertIn("--network=none", argv)
            self.assertIn("--env=PYTHONPATH=/workspace/" + PACKAGES, argv)
        self.assertIn("--no-index", install[-1])
        print("An allow-listed package installed from the operator's wheelhouse and the seat's shell imported it")

    def test_a_package_off_the_list_is_refused_before_any_container(self):
        shell = self.shell()
        with self.assertRaisesRegex(ValueError, "not on the operator's package allow list"):
            asyncio.run(shell.install("other-probe"))
        for bad in ("", "-x", "a b", "x;rm -rf /", "x" * 101, "pkg==1.0", 3):
            with self.assertRaises(ValueError):
                asyncio.run(shell.install(bad))
        self.assertEqual(self.runs(), [])
        self.assertFalse((self.work / ".seat-packages").exists())
        print("A package off the operator's allow list was refused before any container started")

    def test_the_wheelhouse_and_its_list_must_be_the_operators_own(self):
        inside = self.work / "wheels"
        inside.mkdir(mode=0o755)
        open_dir = self.root / "open"
        open_dir.mkdir()
        open_dir.chmod(0o777)
        for folder in (inside, open_dir, self.root / "missing"):
            with self.assertRaises((ValueError, OSError)):
                ShellTool(self.ws, IMAGE, docker=str(self.docker), socket=str(self.sock), packages=folder)
        (self.packages / "allow.txt").chmod(0o666)
        with self.assertRaises(ShellUnavailable):
            asyncio.run(self.shell().install("allowed-probe"))
        (self.packages / "allow.txt").chmod(0o644)
        self.assertNotIn("--env=PYTHONPATH=/workspace/" + PACKAGES,
                         self.shell(packages=False).argv("x", self.root, "true"))

    def test_the_command_line_offers_deps_only_with_a_wheelhouse_and_a_shell(self):
        self.enterContext(patch("shutil.which", return_value=str(self.docker)))
        _, engine = build_runtime(self.root / "a.sqlite", self.ws, None, seat_budget="open", shell_image=IMAGE,
                                  seat_packages=str(self.packages))
        self.assertIn(DEPS, engine.broker.specs)
        self.assertIn(DEPS_SCOPE, open_seat_scopes(engine))
        _, plain = build_runtime(self.root / "b.sqlite", self.ws, None, seat_budget="open", shell_image=IMAGE)
        self.assertNotIn(DEPS, plain.broker.specs)
        self.assertNotIn(DEPS_SCOPE, open_seat_scopes(plain))
        with self.assertRaises(ValueError):
            build_runtime(self.root / "c.sqlite", self.ws, None, seat_packages=str(self.packages))


if __name__ == "__main__":
    unittest.main()
