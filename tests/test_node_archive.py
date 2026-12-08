"""Bounds, privacy and real Node execution of a reviewed offline package."""
import asyncio
import gzip
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import node_project
from xenteck.node_archive import capture, NodeArchiveMismatch
from xenteck.workspace import Workspace

_MANIFEST = {"name": "fixture-sum", "version": "1.0.0", "type": "module", "main": "./lib/index.js"}
_ENTRY = "package/lib/index.js"
_SOURCE = b"// private-fixture-package-code\nexport const sum = (a,b) => a+b;\n"
_TEST = """import test from 'node:test';
import assert from 'node:assert/strict';
import { sum } from 'fixture-sum';
test('offline package sum', () => assert.equal(sum(2, 3), 5));
"""


def archive(*extras, manifest=None, body=_SOURCE, format=tarfile.USTAR_FORMAT):
    temp = BytesIO()
    with tarfile.open(fileobj=temp, mode="w", format=format) as out:
        items = [("package/package.json", json.dumps(_MANIFEST if manifest is None else manifest).encode()),
                 (_ENTRY, body), *extras]
        for name, data in items:
            if isinstance(data, tarfile.TarInfo):
                out.addfile(data)
            else:
                header = tarfile.TarInfo(name)
                header.size = len(data)
                out.addfile(header, BytesIO(data))
    return gzip.compress(temp.getvalue(), mtime=0)


class NodeOfflineArchive(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.workspace = self.root / "work"
        self.workspace.mkdir()
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.bundle = self.private / "fixture.tgz"
        self.test = "sum.test.mjs"
        (self.workspace / self.test).write_text(_TEST)
        self.pin = self.write(archive())

    def write(self, data):
        self.bundle.write_bytes(data)
        self.bundle.chmod(0o600)
        return sha256(data).hexdigest()

    def cli(self, command, *params, pin=None):
        args = [] if pin is None else ["--dependency-archive", str(self.bundle), "--dependency-sha256", pin]
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "node-tests", "--workspace",
                               str(self.workspace), command, "--test", self.test, *args, *params],
                              capture_output=True, text=True, timeout=45)

    def review(self, pin=None):
        result = self.cli("project-preview", pin=pin)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("private-fixture-package-code", result.stdout)
        self.assertNotIn(str(self.bundle), result.stdout)
        return json.loads(result.stdout)

    def test_exact_archive_changes_only_run_binding_and_does_not_disclose_payload(self):
        prior, report = self.review(), self.review(self.pin)
        self.assertEqual(prior["snapshot_sha256"], report["snapshot_sha256"])
        self.assertNotEqual(prior["run_sha256"], report["run_sha256"])
        meta = report["run_contract"]["offline_dependency"]
        self.assertEqual((meta["name"], meta["version"], meta["archive_sha256"]),
                         ("fixture-sum", "1.0.0", self.pin))
        self.assertEqual([f["path"] for f in meta["files"]], ["lib/index.js", "package.json"])
        self.assertFalse(report["execution_enabled"])
        self.assertEqual(list(self.workspace.iterdir()), [self.workspace / self.test])
        incomplete = self.cli("project-preview", "--dependency-sha256", self.pin)
        self.assertEqual(incomplete.returncode, 2, incomplete.stderr)

    def test_capture_reaches_backend_only_as_admitted_files_and_never_the_archive(self):
        report = self.review(self.pin)
        options = Workspace(self.workspace), [], [self.test], 15, report["run_sha256"]
        with patch.object(node_project, "_execute", new_callable=AsyncMock, return_value={}) as execute:
            asyncio.run(node_project.run(*options, dependency=(self.bundle, self.pin)))
            files = execute.await_args.args[0]
            self.assertEqual(set(files), {self.test, "node_modules/fixture-sum/package.json",
                                         "node_modules/fixture-sum/lib/index.js"})
            self.assertEqual(files["node_modules/fixture-sum/lib/index.js"], _SOURCE)

    def test_drift_crossed_run_pin_and_missing_dependency_refuse_before_backend(self):
        report = self.review(self.pin)
        options = Workspace(self.workspace), [], [self.test], 15, report["run_sha256"]
        new_pin = self.write(archive(body=_SOURCE + b"// changed\n"))
        with patch.object(node_project, "_execute", new_callable=AsyncMock) as execute:
            with self.assertRaises(NodeArchiveMismatch):
                asyncio.run(node_project.run(*options, dependency=(self.bundle, self.pin)))
            with self.assertRaises(node_project.NodeProjectMismatch):
                asyncio.run(node_project.run(*options, dependency=(self.bundle, new_pin)))
            with self.assertRaises(node_project.NodeProjectMismatch):
                asyncio.run(node_project.run(*options))
            execute.assert_not_awaited()
        result = self.cli("project-run", "--approve", report["run_sha256"], pin=self.pin)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(result.stdout, "")
        chosen = self.workspace / "node_modules" / "projection.mjs"
        chosen.parent.mkdir()
        chosen.write_bytes(b"export const value = 1;\n")
        with self.assertRaisesRegex(ValueError, "must not use node_modules"):
            asyncio.run(node_project.preview(options[0], ["node_modules/projection.mjs"],
                                             [self.test], 15, dependency=(self.bundle, new_pin)))

    def test_scripts_transitive_dependencies_and_unselected_entry_are_refused(self):
        checks = (
            _MANIFEST | {"scripts": {"preinstall": "echo not executed"}},
            _MANIFEST | {"dependencies": {"other": "1.0.0"}},
            _MANIFEST | {"main": "./lib/absent.js"},
            _MANIFEST | {"name": "@scope/pkg"},
        )
        for manifest in checks:
            with self.subTest(manifest=manifest):
                pin = self.write(archive(manifest=manifest))
                with self.assertRaises(ValueError):
                    capture(self.bundle, pin, self.workspace)
        self.assertEqual(list(self.workspace.iterdir()), [self.workspace / self.test])

    def test_archive_member_aliases_links_nesting_and_decompression_are_refused(self):
        link = tarfile.TarInfo("package/link.js")
        link.type, link.linkname = tarfile.SYMTYPE, "lib/index.js"
        cases = (
            archive(("package/link.js", link)),
            archive(("package/../other.js", b"")),
            archive(("package/LIB/other.js", b"")),
            archive(("package/lib/INDEX.js", b"")),
            archive(("package/node_modules/hidden.js", b"")),
            archive(*((f"package/item{i}.js", b"") for i in range(31))),
            archive(("package/large.js", b"a" * 65_537)),
            archive(body=b"a\x00b"),
            gzip.compress(b"x" * (512 * 1024 + 1), mtime=0),
            archive()[:-10],
        )
        for data in cases:
            with self.subTest(archive_sha256=sha256(data).hexdigest()):
                pin = self.write(data)
                with self.assertRaises(ValueError):
                    capture(self.bundle, pin, self.workspace)

    def test_archive_must_be_owner_private_outside_workspace_and_link_free(self):
        self.bundle.chmod(0o644)
        with self.assertRaises(ValueError):
            capture(self.bundle, self.pin, self.workspace)
        self.bundle.chmod(0o600)
        alias = self.private / "alias.tgz"
        alias.hardlink_to(self.bundle)
        with self.assertRaises(ValueError):
            capture(self.bundle, self.pin, self.workspace)
        alias.unlink()
        self.private.chmod(0o755)
        with self.assertRaises(ValueError):
            capture(self.bundle, self.pin, self.workspace)
        with self.assertRaises(ValueError):
            capture(self.workspace / "fixture.tgz", self.pin, self.workspace)

    @unittest.skipUnless(os.environ.get("XENTECK_NODE_PROJECT_TEST") == "1", "requires native local Docker")
    def test_native_node_resolves_one_offline_archive_and_refuses_changed_package(self):
        without = self.review()
        missing = self.cli("project-run", "--approve", without["run_sha256"])
        self.assertEqual(missing.returncode, 1, missing.stderr)
        self.assertIn("ERR_MODULE_NOT_FOUND", json.loads(missing.stdout)["output"])
        with_dep = self.review(self.pin)
        passed = self.cli("project-run", "--approve", with_dep["run_sha256"], pin=self.pin)
        self.assertEqual(passed.returncode, 0, passed.stderr)
        observed = json.loads(passed.stdout)
        self.assertIn("ok 1 - offline package sum", observed["output"])
        self.assertTrue(observed["container_removed"])
        new_pin = self.write(archive(body=b"export const sum = (a,b) => a-b;\n"))
        stale = self.cli("project-run", "--approve", with_dep["run_sha256"], pin=new_pin)
        self.assertEqual(stale.returncode, 3, stale.stderr)
        revised = self.review(new_pin)
        regression = self.cli("project-run", "--approve", revised["run_sha256"], pin=new_pin)
        self.assertEqual(regression.returncode, 1, regression.stderr)
        observed = json.loads(regression.stdout)
        self.assertIn("not ok 1 - offline package sum", observed["output"])
        self.assertTrue(observed["container_removed"])
        self.assertEqual(list(self.workspace.iterdir()), [self.workspace / self.test])
        print("Real Docker resolved one pinned offline Node package without npm and confirmed cleanup")
