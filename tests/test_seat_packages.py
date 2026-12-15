"""Allow-listed package installs for the open seat (deps.install, scoreboard row 8)."""
import asyncio
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZipInfo

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.seat_agents import CALLER
from xenteck.seat_packages import MOUNT, NAME, SCOPE, SeatPackages, load
from xenteck.shell_tool import ShellTool
from xenteck.wheel_fixture import _assemble
from xenteck.workspace import Workspace

IMAGE = "fixture/seat@sha256:" + "a" * 64


def wheel_bytes(project="six", version="1.17.0", source=b'MARK = "operator six"\n'):
    return _assemble(project, project.replace("-", "_"), version, source)


@unittest.skipUnless(hasattr(os, "getuid"), "POSIX ownership checks")
class SeatPackagesTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        os.chmod(self.root, 0o700)
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)
        self.operator = self.root / "operator"
        self.operator.mkdir(mode=0o700)
        self.install = self.root / "installed"

    def wheel(self, name="six-1.17.0-py3-none-any.whl", data=None):
        path = self.operator / name
        path.write_bytes(wheel_bytes() if data is None else data)
        path.chmod(0o600)
        return path

    def config(self, packages=None, **changes):
        if packages is None:
            wheel = self.wheel()
            packages = {"six": {"wheel": str(wheel), "sha256": sha256(wheel.read_bytes()).hexdigest()}}
        body = {"version": 1, "install": str(self.install), "python": packages} | changes
        path = self.operator / "seat-packages.json"
        path.write_text(json.dumps(body))
        path.chmod(0o600)
        return path

    def tool(self, path=None):
        return SeatPackages(load(path or self.config(), self.work), self.work)

    def call(self, tool, name):
        token = CALLER.set(("a" * 32, None))
        try:
            return asyncio.run(tool.install(name))
        finally:
            CALLER.reset(token)

    def test_an_allow_listed_wheel_is_installed_outside_the_workspace(self):
        tool = self.tool()
        result = self.call(tool, "Six")  # names are compared in their normalized form
        self.assertEqual((result["name"], result["version"], result["installed"], result["path"]),
                         ("six", "1.17.0", True, MOUNT))
        site = self.install / "python"
        self.assertEqual((site / "six" / "__init__.py").read_text(), 'MARK = "operator six"\n')
        self.assertTrue((site / "six-1.17.0.dist-info" / "METADATA").is_file())
        self.assertEqual(list(self.work.iterdir()), [])  # the workspace is untouched
        self.assertEqual(os.stat(self.install).st_mode & 0o777, 0o700)
        again = self.call(tool, "six")
        self.assertTrue(again["already"])
        print("An allow-listed wheel was checked against its pin and installed outside the workspace")

    def test_anything_else_is_refused(self):
        tool = self.tool()
        for name, why in (("left-pad", "not on the operator's allow list"), ("", "package name"),
                          ("../six", "package name"), ("six; rm -rf /", "package name")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, why):
                self.call(tool, name)
        self.assertFalse((self.install / "python" / "six").exists())
        # A wheel whose bytes no longer match its pin is refused before anything is written.
        self.wheel(data=wheel_bytes(source=b'MARK = "swapped"\n'))
        with self.assertRaisesRegex(ValueError, "does not match its pinned SHA-256"):
            self.call(tool, "six")
        self.assertEqual(list((self.install / "python").iterdir()), [])
        print("Packages off the allow list, bad names and a wheel that changed after pinning were refused")

    def test_unsafe_or_unsupported_wheels_are_refused(self):
        def zipped(entries, link=None):
            output = BytesIO()
            with ZipFile(output, "w") as archive:
                for name, data in entries.items():
                    info = ZipInfo(name)
                    info.external_attr = (0o120777 if name == link else 0o100644) << 16
                    archive.writestr(info, data)
            return output.getvalue()

        meta = {"evil-1.0.dist-info/METADATA": b"Name: evil\nVersion: 1.0\n",
                "evil-1.0.dist-info/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
                "evil-1.0.dist-info/RECORD": b""}
        cases = {
            "escapes": (meta | {"../outside.py": b"x"}, None, "unsafe path"),
            "absolute": (meta | {"/etc/cron.d/x": b"x"}, None, "unsafe path"),
            "link": (meta | {"evil/link": b"/etc/passwd"}, "evil/link", "link"),
            "platform": ({**meta, "evil-1.0.dist-info/WHEEL":
                          b"Wheel-Version: 1.0\nRoot-Is-Purelib: false\nTag: cp312-cp312-linux_x86_64\n"},
                         None, "pure-Python"),
            "no-metadata": ({"evil/__init__.py": b""}, None, "dist-info"),
        }
        for label, (entries, link, why) in cases.items():
            with self.subTest(label=label):
                data = zipped(entries | {"evil/__init__.py": b""} if label != "no-metadata" else entries, link)
                wheel = self.wheel("evil-1.0-py3-none-any.whl", data)
                tool = self.tool(self.config({"evil": {"wheel": str(wheel),
                                                        "sha256": sha256(data).hexdigest()}}))
                with self.assertRaisesRegex(ValueError, why):
                    self.call(tool, "evil")
                self.assertFalse((self.root / "outside.py").exists())
                self.assertEqual(list((self.install / "python").iterdir()), [])
        print("Wheels with unsafe paths, links, platform code or no metadata were refused")

    def test_the_operator_file_is_checked(self):
        wheel = self.wheel()
        pin = sha256(wheel.read_bytes()).hexdigest()
        bad = {
            "inside the workspace": ({"install": str(self.work / "pkgs")}, "outside the workspace"),
            "relative wheel": ({"python": {"six": {"wheel": "six.whl", "sha256": pin}}}, "absolute"),
            "short pin": ({"python": {"six": {"wheel": str(wheel), "sha256": "abc"}}}, "SHA-256"),
            "wrong name": ({"python": {"seven": {"wheel": str(wheel), "sha256": pin}}}, "does not match"),
            "unnormalized": ({"python": {"Six": {"wheel": str(wheel), "sha256": pin}}}, "normalized"),
            "platform wheel": ({"python": {"six": {"wheel": str(self.wheel("six-1.17.0-cp312-cp312-linux_x86_64.whl")),
                                                    "sha256": pin}}}, "pure-Python"),
            "extra key": ({"node": {}}, "version, install and python"),
        }
        for label, (changes, why) in bad.items():
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, why):
                load(self.config(**changes), self.work)
        path = self.config()
        path.chmod(0o666)
        with self.assertRaisesRegex(ValueError, "writable by other users"):
            load(path, self.work)
        inside = self.work / "seat-packages.json"
        inside.write_text(path.read_text())
        with self.assertRaisesRegex(ValueError, "outside the workspace"):
            load(inside, self.work)

    def test_runtime_offers_the_tool_and_mounts_it_into_the_shell(self):
        docker = self.root / "docker"
        docker.write_text("#!/bin/sh\nexit 0\n")
        docker.chmod(0o700)
        from unittest.mock import patch
        with patch("shutil.which", return_value=str(docker)):
            _, engine = build_runtime(self.root / "a.sqlite", self.ws, None, shell_image=IMAGE,
                                      seat_packages=str(self.config()))
        self.assertEqual(engine.broker.specs[NAME].scope, SCOPE)
        self.assertIn(SCOPE, open_seat_scopes(engine))
        shell = next(r.__self__ for r in engine.releases if isinstance(getattr(r, "__self__", None), ShellTool))
        argv = shell.argv("xenteck-seat-x", self.root, "true")
        site = str((self.install / "python").resolve())
        self.assertIn(f"type=bind,src={site},dst={MOUNT},readonly,bind-propagation=rprivate", argv)
        self.assertIn(f"--env=PYTHONPATH={MOUNT}", argv)
        self.assertLess(argv.index(f"--env=PYTHONPATH={MOUNT}"), argv.index(IMAGE))
        _, plain = build_runtime(self.root / "b.sqlite", self.ws, None)
        self.assertNotIn(NAME, plain.broker.specs)
        self.assertNotIn(SCOPE, open_seat_scopes(plain))
        with self.assertRaisesRegex(ValueError, "needs --shell-image"):
            build_runtime(self.root / "c.sqlite", self.ws, None, seat_packages=str(self.config()))


@unittest.skipUnless(os.getenv("XENTECK_TEST_SANDBOX_IMAGE") and os.path.exists("/var/run/docker.sock"),
                     "requires a preloaded digest-pinned image and local Docker")
class RealDockerPackages(unittest.TestCase):
    def test_an_installed_package_imports_in_the_real_networkless_shell(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        os.chmod(root, 0o700)
        work = root / "work"
        work.mkdir()
        operator = root / "operator"
        operator.mkdir(mode=0o700)
        wheel = operator / "six-1.17.0-py3-none-any.whl"
        wheel.write_bytes(wheel_bytes(source=b'MARK = "real docker six"\n'))
        wheel.chmod(0o600)
        config = operator / "seat-packages.json"
        config.write_text(json.dumps({"version": 1, "install": str(root / "installed"), "python": {
            "six": {"wheel": str(wheel), "sha256": sha256(wheel.read_bytes()).hexdigest()}}}))
        config.chmod(0o600)
        packages = SeatPackages(load(config, work), work)
        token = CALLER.set(("b" * 32, None))
        try:
            asyncio.run(packages.install("six"))
        finally:
            CALLER.reset(token)
        shell = ShellTool(Workspace(work), os.environ["XENTECK_TEST_SANDBOX_IMAGE"], docker="/usr/bin/docker",
                          packages=packages.site)
        result = asyncio.run(shell.run(
            "python3 -c 'import six; print(six.MARK)'; touch /opt/xenteck/python/x 2>/dev/null || echo read-only"))
        self.assertEqual(result["exit_code"], 0, result)
        self.assertEqual(result["output"].splitlines(), ["real docker six", "read-only"])
        leftovers = subprocess.run(["/usr/bin/docker", "ps", "--all", "--quiet", "--filter",
                                    "label=org.xenteck.seat-shell"], capture_output=True, text=True, check=True)
        self.assertEqual(leftovers.stdout.strip(), "")
        print("A real networkless seat shell imported the allow-listed package from its read-only mount")


if __name__ == "__main__":
    unittest.main()
