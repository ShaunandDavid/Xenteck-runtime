"""Verify the deliberate offline wheel hash check with generated inert bytes."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck import wheel_check as check, wheel_fixture as fixture
from xenteck.lock_review import StaleLockReview
from xenteck.workspace import Workspace

GUARD = """
import os, sys, zipfile
def observe(event, args):
    if event.startswith(("socket.", "sqlite3.")) or event in {"subprocess.Popen", "os.system"}:
        raise AssertionError("wheel check attempted runtime activity")
    if event == "open":
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            raise AssertionError("wheel check attempted a write")
        if FORBID_WHEEL and isinstance(args[0], str) and args[0].endswith(".whl"):
            raise AssertionError("wheel check opened a wheel before metadata review")
def forbidden(*args, **kwargs):
    raise AssertionError("wheel check opened an archive")
zipfile.ZipFile = forbidden
sys.addaudithook(observe)
from xenteck.cli import main
raise SystemExit(main())
"""


class WheelCheck(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.base / "workspace"
        self.store = self.root / "wheelhouse"
        self.store.mkdir(parents=True)
        self.manifest = self.root / "pyproject.toml"
        self.lock = self.root / "pylock.toml"
        self.wheel = self.store / fixture.NAME
        self.bytes = fixture.checked_wheel()
        self.wheel.write_bytes(self.bytes)
        self.manifest.write_text(f'[project]\ndependencies=["{fixture.PROJECT}=={fixture.VERSION}"]\n')
        self.descriptor = f'''[[packages.wheels]]
name = "{fixture.NAME}"
url = "https://PRIVATE_AUTH@example.invalid/other.whl"
size = {len(self.bytes)}
hashes = {{sha256 = "{fixture.EXPECTED_SHA256}"}}
'''
        self.lock_body = f'''lock-version = "1.0"
created-by = "PRIVATE_ORIGIN"
[[packages]]
name = "{fixture.PROJECT}"
version = "{fixture.VERSION}"
'''
        self.lock.write_text(self.lock_body + self.descriptor)

    def pins(self):
        return tuple(sha256(p.read_bytes()).hexdigest() for p in (self.manifest, self.lock))

    def cli(self, *, pins=None, name=fixture.PROJECT, version=fixture.VERSION, filename=fixture.NAME,
            forbid=False, workspace=None):
        pins = self.pins() if pins is None else pins
        return subprocess.run([
            sys.executable, "-c", GUARD.replace("FORBID_WHEEL", str(forbid)), "dependency-wheel-check",
            "--workspace", str(workspace or self.root), "--package", name, "--version", version,
            "--wheel", filename, "--expect-manifest", pins[0], "--expect-lock", pins[1],
        ], cwd=self.base, capture_output=True, text=True, timeout=8,
            env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})

    def test_real_cli_matches_only_selected_bytes_and_does_not_read_other_wheels(self):
        (self.store / "not-selected.whl").symlink_to("/nonexistent")
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["status"], "match")
        self.assertEqual(data["observed_bytes"], len(self.bytes))
        self.assertTrue(data["sha256_matches"])
        self.assertTrue(data["declared_size_matches"])
        for field in ("installable", "authenticity_verified", "compatibility_evaluated"):
            self.assertIs(data[field], False)
        for private in ("PRIVATE_", "example.invalid", str(self.base), fixture.EXPECTED_SHA256):
            self.assertNotIn(private, result.stdout)
        self.assertEqual(self.wheel.read_bytes(), self.bytes)
        self.assertEqual(set(self.store.iterdir()), {self.wheel, self.store / "not-selected.whl"})

    def test_wrong_bytes_or_declared_size_reports_mismatch_without_install_authority(self):
        self.wheel.write_bytes(self.bytes[:-1] + bytes([self.bytes[-1] ^ 1]))
        result = self.cli()
        self.assertEqual(result.returncode, 4, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["status"], "mismatch")
        self.assertFalse(data["sha256_matches"])
        self.assertTrue(data["declared_size_matches"])
        self.wheel.write_bytes(self.bytes)
        self.lock.write_text(self.lock_body + self.descriptor.replace(f"size = {len(self.bytes)}",
                                                                       f"size = {len(self.bytes)+1}"))
        result = self.cli()
        self.assertEqual(result.returncode, 4, result.stderr)
        data = json.loads(result.stdout)
        self.assertTrue(data["sha256_matches"])
        self.assertFalse(data["declared_size_matches"])

    def test_stale_missing_and_conditional_metadata_refuse_before_artifact_open(self):
        pins = self.pins()
        for file in (self.manifest, self.lock):
            before = file.read_bytes()
            file.write_bytes(before + b"\n# metadata drift\n")
            result = self.cli(pins=pins, forbid=True)
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertFalse(result.stdout)
            file.write_bytes(before)
        for body in (
            self.lock_body + self.descriptor + self.descriptor,
            self.lock_body + self.descriptor + self.descriptor.replace(fixture.NAME, fixture.NAME.upper()),
            self.lock_body + self.descriptor.replace(f'name = "{fixture.NAME}"\n', ""),
            self.lock_body + self.descriptor.replace("sha256", "sha512").replace(
                fixture.EXPECTED_SHA256, fixture.EXPECTED_SHA256 * 2),
            self.lock_body + 'marker = "PRIVATE_MARKER"\n' + self.descriptor,
            self.lock_body.replace("[[packages]]", 'environments = ["PRIVATE_SCOPE"]\n[[packages]]')
            + self.descriptor,
        ):
            self.lock.write_text(body)
            with self.subTest(length=len(body)):
                result = self.cli(forbid=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(result.stdout)
                self.assertNotIn("PRIVATE_", result.stderr)

    def test_bad_selection_links_and_oversize_never_read_artifacts(self):
        for args in ({"name": fixture.MODULE}, {"version": "0.0.2"}, {"filename": "../" + fixture.NAME},
                     {"filename": "alternate.whl"}, {"filename": fixture.NAME.upper()}):
            result = self.cli(forbid=True, **args)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse(result.stdout)
        external = self.base / "outside"
        self.wheel.rename(external)
        self.wheel.symlink_to(external)
        self.assertEqual(self.cli(forbid=True).returncode, 2)
        self.wheel.unlink()
        os.link(external, self.wheel)
        self.assertEqual(self.cli(forbid=True).returncode, 2)
        self.wheel.unlink()
        external.rename(self.wheel)
        moved = self.base / "external-store"
        self.store.rename(moved)
        self.store.symlink_to(moved)
        self.assertEqual(self.cli(forbid=True).returncode, 2)
        self.store.unlink()
        moved.rename(self.store)
        with self.wheel.open("wb") as stream:
            stream.truncate(check.MAX_WHEEL_BYTES + 1)
        result = self.cli(forbid=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("bounded", result.stderr)

    def test_late_metadata_or_file_replacement_does_not_return_a_match(self):
        workspace = Workspace(self.root)
        selection = (workspace, fixture.PROJECT, fixture.VERSION, fixture.NAME, *self.pins())
        real = check._digest

        def swap_after_hash(*args):
            output = real(*args)
            changed = self.store / "next"
            changed.write_bytes(self.bytes)
            changed.replace(self.wheel)
            return output

        with patch.object(check, "_digest", side_effect=swap_after_hash):
            with self.assertRaisesRegex(ValueError, "wheel changed"):
                check.check(*selection)
        first = (self.manifest.read_text(), self.lock.read_text())
        with patch.object(check, "_capture", side_effect=[first, (first[0], first[1] + "# late drift")]):
            with self.assertRaises(StaleLockReview):
                check.check(*selection)
