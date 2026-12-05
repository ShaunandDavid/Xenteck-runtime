"""End-to-end offline lock metadata comparison, with no artifact access."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from xenteck.lock_review import compare
from xenteck.workspace import Workspace

LOCK_HEAD = '''lock-version = "1.0"
created-by = "PRIVATE_LOCK_CREATOR"
requires-python = ">=3.12"
environments = ["PRIVATE_ENVIRONMENT"]

'''
PIN = "ab" * 32


def package(name, version, *, source=None, hash_name="sha256", marker=""):
    if source is None:
        source = 'url = "https://PRIVATE_TOKEN@example.invalid/secret.whl"'
    value = PIN if hash_name == "sha256" else PIN * 2
    return f'''[[packages]]
name = "{name}"
version = "{version}"
{marker}
[[packages.wheels]]
name = "PRIVATE_WHEEL.whl"
{source}
size = 100
hashes = {{{hash_name} = "{value}"}}

'''


class LockReview(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.base / "project"
        self.root.mkdir()
        self.manifest = self.root / "pyproject.toml"
        self.lock = self.root / "pylock.toml"
        self.manifest.write_text('''
[project]
dependencies = ["Foo_Bar==1.0", "different==4", "missing==3.0", "loose>=1",
                "marked==1 ; python_version > 'PRIVATE_MARKER'"]
[project.optional-dependencies]
optional = ["extra==1"]
[build-system]
requires = ["builder==1"]
''')
        self.lock.write_text(LOCK_HEAD + package("foo-bar", "1.0") + package("different", "4.0") +
                             package("extra", "1", source='path = "../PRIVATE_DO_NOT_OPEN.whl"',
                                     marker='marker = "PRIVATE_PACKAGE_MARKER"') +
                             package("transitive", "1.2", hash_name="sha512"))

    def cli(self, *args, root=None, guard=None):
        prefix = [sys.executable, "-c", guard] if guard is not None else [sys.executable, "-m", "xenteck.cli"]
        return subprocess.run([*prefix, "dependency-lock-review", "--workspace", str(root or self.root), *args],
                              cwd=self.base, timeout=8, capture_output=True, text=True,
                              env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})

    def report(self, *args, **kw):
        result = self.cli(*args, **kw)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(result.stderr)
        for private in ("PRIVATE_", "example.invalid", PIN, str(self.base)):
            self.assertNotIn(private, result.stdout)
        return json.loads(result.stdout)

    def test_actual_cli_comparison_distinguishes_pins_and_unclassified_records(self):
        report = self.report()
        self.assertEqual(report["counts"], {"same_literal": 1, "different_literal": 1,
                                            "absent_record": 1, "unclassified_lock_record": 2})
        self.assertEqual(report["locked_records"], 4)
        self.assertEqual(report["declared_exact_runtime_names"], 3)
        self.assertEqual(report["runtime_declarations_not_compared"], 2)
        self.assertTrue(report["lock_has_scope_conditions"])
        for no in ("installable", "artifact_hashes_verified", "applicability_evaluated",
                   "transitive_relationships_verified"):
            self.assertIs(report[no], False)
        rows = {row["name"]: row for row in report["packages"]}
        self.assertEqual(rows["different"]["declared_pin"], "4")
        self.assertEqual(rows["different"]["lock_version"], "4.0")
        self.assertNotIn("lock_version", rows["missing"])
        self.assertIs(rows["extra"]["record_has_conditions"], True)
        self.assertEqual(rows["extra"]["wheels_declaring_sha256"], 1)
        self.assertEqual(rows["transitive"]["wheels_declaring_sha256"], 0)
        self.assertEqual(report["manifest_sha256"], sha256(self.manifest.read_bytes()).hexdigest())
        self.assertEqual(report["lock_sha256"], sha256(self.lock.read_bytes()).hexdigest())

    def test_guarded_offline_recheck_binds_both_exact_files(self):
        guard = """
import os, sys
def observe(event, args):
    if event.startswith(("socket.", "sqlite3.")) or event in {"subprocess.Popen", "os.system"}:
        raise AssertionError("lock review attempted runtime activity")
    if event == "open":
        if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            raise AssertionError("lock review attempted a write")
        if isinstance(args[0], str) and args[0].endswith(".whl"):
            raise AssertionError("lock review attempted artifact access")
sys.addaudithook(observe)
from xenteck.cli import main
raise SystemExit(main())
"""
        witness = self.base / "PRIVATE_DO_NOT_OPEN.whl"
        witness.write_bytes(b"not a wheel")
        report = self.report(guard=guard)
        flags = ("--expect-manifest", report["manifest_sha256"], "--expect-lock", report["lock_sha256"])
        self.assertEqual(self.report(*flags, guard=guard), report)
        self.assertEqual(self.cli(*flags[:2], guard=guard).returncode, 2)
        for file in (self.lock, self.manifest):
            before = file.read_bytes()
            file.write_bytes(before + b"\n# drift even when pin values did not change\n")
            rejected = self.cli(*flags, guard=guard)
            self.assertEqual(rejected.returncode, 3, rejected.stderr)
            self.assertEqual(rejected.stdout, "")
            self.assertNotIn("PRIVATE_", rejected.stderr)
            file.write_bytes(before)
        self.assertEqual(witness.read_bytes(), b"not a wheel")
        self.assertEqual(set(self.root.iterdir()), {self.manifest, self.lock})

    def test_refuses_unknown_versions_ambiguous_records_and_unsupported_sources(self):
        for text in (
            LOCK_HEAD.replace('"1.0"', '"2.0"') + package("name", "1"),
            LOCK_HEAD + package("Dupe_Name", "1") + package("dupe-name", "2"),
            LOCK_HEAD + package("one", "1+PRIVATE_VERSION"),
            LOCK_HEAD + package("one", "1").replace("[[packages.wheels]]", "[packages.vcs]"),
            LOCK_HEAD + package("one", "1", source='url = "private"\npath = "private"'),
            LOCK_HEAD + package("one", "1").replace(PIN, "deadbeef"),
            LOCK_HEAD + "packages = {bad = 'PRIVATE_TABLE'}",
            LOCK_HEAD + "[[packages\nPRIVATE_BROKEN",
        ):
            self.lock.write_text(text)
            with self.subTest(length=len(text)):
                run = self.cli()
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertFalse(run.stdout)
                self.assertNotIn("PRIVATE_", run.stderr)
                self.assertNotIn(str(self.base), run.stderr)

    def test_dynamic_runtime_and_empty_lock_do_not_imply_resolution(self):
        self.manifest.write_text('[project]\ndynamic=["dependencies"]\n[build-system]\nrequires=[]\n')
        report = self.report()
        self.assertFalse(report["runtime_inventory_known"])
        self.assertIn("dynamic_runtime", report["manifest_notices"])
        self.assertEqual(report["counts"]["unclassified_lock_record"], 4)
        self.manifest.write_text('[project]\ndependencies=["My_Pkg==1", "my-pkg==2"]\n')
        rejected = self.cli()
        self.assertEqual(rejected.returncode, 2)
        self.assertFalse(rejected.stdout)
        self.assertIn("ambiguous", rejected.stderr)
        self.manifest.write_text('[project]\ndependencies=["name==1"]\n')
        self.lock.write_text(LOCK_HEAD + "packages = []\n")
        self.assertEqual(self.report()["counts"]["absent_record"], 1)

    def test_linked_paths_and_unstable_pair_refuse_without_partial_report(self):
        for file in (self.manifest, self.lock):
            external = self.base / "outside"
            file.rename(external)
            file.symlink_to(external)
            result = self.cli()
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            file.unlink()
            os.link(external, file)
            self.assertEqual(self.cli().returncode, 2)
            file.unlink()
            external.rename(file)
        linked_root = self.base / "linked-project"
        linked_root.symlink_to(self.root)
        self.assertEqual(self.cli(root=linked_root).returncode, 2)
        self.assertEqual(self.cli("--lock", "../lock.toml").returncode, 2)
        workspace = Workspace(self.root)
        contents = (self.manifest.read_text(), self.lock.read_text())
        with patch.object(workspace, "read_text", side_effect=[*contents, contents[0], contents[1] + "# change"]):
            with self.assertRaisesRegex(ValueError, "stable confined"):
                compare(workspace)
