"""Exact offline Node dependency graphs and the disposable native runner."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import node_project
from xenteck.node_archive import NodeArchiveMismatch, capture_set
from xenteck.workspace import Workspace
from test_node_archive import archive

_TEST = """import test from 'node:test';
import assert from 'node:assert/strict';
import { result } from 'fixture-calculation';
test('offline package closure', () => assert.equal(result(), 42));
"""
_ROOT = "fixture-calculation"
_DEP = "fixture-number"
_ENTRY = b"import { value } from 'fixture-number'; export const result = () => value + 2;\n"
_PRIVATE = b"// never disclose this captured package body\nexport const value = 40;\n"


class OfflinePackageSet(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.work, self.private = (self.root / name for name in ("work", "private"))
        self.work.mkdir()
        self.private.mkdir(mode=0o700)
        self.test = "calculation.test.mjs"
        (self.work / self.test).write_text(_TEST)
        self.first = self.package("calculation", _ROOT, _ENTRY, dependencies={_DEP: "1.0.0"})
        self.second = self.package("number", _DEP, _PRIVATE)
        self.selected = [self.first, self.second]

    def package(self, filename, name, body, *, version="1.0.0", **options):
        data = archive(manifest={"name": name, "version": version, "type": "module",
                                 "main": "./lib/index.js", **options}, body=body)
        path = self.private / (filename + ".tgz")
        path.write_bytes(data)
        path.chmod(0o600)
        return path, sha256(data).hexdigest()

    def cli(self, command, *flags, selected=None, roots=None):
        options = []
        for path, pin in selected or []:
            options.extend(("--offline-package", str(path), pin))
        for name in roots or []:
            options.extend(("--dependency-root", name))
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "node-tests", "--workspace", str(self.work),
                               command, "--test", self.test, *options, *flags],
                              capture_output=True, text=True, timeout=45)

    def preview(self, selected=None, roots=None):
        result = self.cli("project-preview", selected=selected, roots=roots)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertNotIn(str(self.private), result.stdout)
        self.assertNotIn("never disclose", result.stdout)
        self.assertNotIn("value + 2", result.stdout)
        return json.loads(result.stdout)

    def test_exact_set_binds_roots_and_closure_but_not_argument_order(self):
        pinned = self.preview(self.selected, [_ROOT])
        reordered = self.preview(list(reversed(self.selected)), [_ROOT])
        without = self.preview()
        self.assertEqual(pinned, reordered)
        self.assertEqual(pinned["snapshot_sha256"], without["snapshot_sha256"])
        self.assertNotEqual(pinned["run_sha256"], without["run_sha256"])
        self.assertEqual(pinned["run_contract"]["version"], 2)
        self.assertEqual(without["run_contract"]["version"], 1)
        package_set = pinned["run_contract"]["offline_package_set"]
        self.assertEqual(package_set["roots"], [_ROOT])
        self.assertEqual([(p["name"], p["dependencies"], p["archive_sha256"]) for p in package_set["packages"]],
                         [(_ROOT, {_DEP: "1.0.0"}, self.first[1]), (_DEP, {}, self.second[1])])
        two_roots = self.preview(self.selected, [_DEP, _ROOT])
        self.assertNotEqual(pinned["run_sha256"], two_roots["run_sha256"])
        self.assertFalse(pinned["execution_enabled"])
        self.assertEqual(list(self.work.iterdir()), [self.work / self.test])

    def test_missing_wrong_version_duplicate_unrelated_and_cycle_are_refused(self):
        cases = [
            ([self.first, self.package("third", "unrelated", b"export {}")], [_ROOT], "missing an exact"),
            ([self.first, self.package("different", _DEP, _PRIVATE, version="1.0.1")], [_ROOT], "missing an exact"),
            ([self.first, self.package("duplicate", _ROOT, _ENTRY)], [_ROOT], "two archives"),
            (self.selected, [_DEP], "outside the declared closure"),
            (self.selected, ["unknown"], "missing a selected root"),
            ([self.first, self.package("cycle", _DEP, _PRIVATE, dependencies={_ROOT: "1.0.0"})],
             [_ROOT], "dependency cycle"),
            (self.selected, [_ROOT, _ROOT], "distinct explicit package roots"),
        ]
        for selections, roots, error in cases:
            with self.subTest(error=error):
                with self.assertRaisesRegex(ValueError, error):
                    capture_set(selections, roots, self.work)

    def test_scripts_urls_ranges_extra_manifest_fields_and_wrong_mode_are_refused(self):
        for fields in (
            {"dependencies": {_ROOT: "https://invalid.example/package"}},
            {"dependencies": {_ROOT: "^1.0.0"}},
            {"dependencies": {_ROOT: "file:./package"}},
            {"scripts": {"postinstall": "echo not run"}},
            {"devDependencies": {}},
            {"exports": "./lib/index.js"},
        ):
            with self.subTest(fields=fields):
                bad = self.package("bad", _DEP, _PRIVATE, **fields)
                rejected = self.cli("project-preview", selected=[self.first, bad], roots=[_ROOT])
                self.assertEqual((rejected.returncode, rejected.stdout), (2, ""))
        for failed in (
            self.cli("project-preview", selected=self.selected),
            self.cli("project-preview", roots=[_ROOT]),
            self.cli("project-preview", selected=[self.first], roots=[_ROOT]),
            self.cli("project-preview", "--dependency-archive", str(self.second[0]),
                     "--dependency-sha256", self.second[1], selected=self.selected, roots=[_ROOT]),
        ):
            self.assertEqual((failed.returncode, failed.stdout), (2, ""))
        self.assertEqual(list(self.work.iterdir()), [self.work / self.test])

    def test_aggregate_limit_is_enforced_after_individually_bounded_decodes(self):
        extras = [(f"package/p{index}.js", b" " * 61_000) for index in range(6)]
        options, roots = [], []
        for index in range(3):
            name = f"fixture-large-{index}"
            data = archive(*extras, manifest={"name":name,"version":"1.0.0",
                                               "type":"module","main":"./lib/index.js"})
            path = self.private / f"{name}.tgz"
            path.write_bytes(data)
            path.chmod(0o600)
            options.append((path,sha256(data).hexdigest()))
            roots.append(name)
        capture_set(options[:2], roots[:2], self.work)
        with self.assertRaisesRegex(ValueError, "aggregate captured byte limit"):
            capture_set(options, roots, self.work)

    def test_only_exact_admitted_modules_stage_and_stale_pin_never_reaches_backend(self):
        pinned = self.preview(self.selected, [_ROOT])["run_sha256"]
        args = Workspace(self.work), [], [self.test], 15, pinned
        with patch.object(node_project, "_execute", new_callable=AsyncMock, return_value={}) as engine:
            asyncio.run(node_project.run(*args, package_set=(self.selected, [_ROOT])))
            files = engine.await_args.args[0]
            self.assertEqual(set(files), {self.test, *(f"node_modules/{name}/{rel}"
                for name in (_ROOT,_DEP) for rel in ("package.json","lib/index.js"))})
            self.assertEqual(files[f"node_modules/{_DEP}/lib/index.js"], _PRIVATE)
            engine.reset_mock()
            revised = self.package("number", _DEP, b"export const value = 41;\n")
            with self.assertRaises(NodeArchiveMismatch):
                asyncio.run(node_project.run(*args, package_set=(self.selected, [_ROOT])))
            with self.assertRaises(node_project.NodeProjectMismatch):
                asyncio.run(node_project.run(*args, package_set=([self.first, revised], [_ROOT])))
            with self.assertRaises(node_project.NodeProjectMismatch):
                asyncio.run(node_project.run(*args))
            engine.assert_not_awaited()
        stale = self.cli("project-run", "--approve", pinned, selected=[self.first, revised], roots=[_ROOT])
        self.assertEqual((stale.returncode, stale.stdout), (3, ""))

    @unittest.skipUnless(os.environ.get("XENTECK_NODE_PROJECT_TEST") == "1", "requires native local Docker")
    def test_real_docker_resolves_complete_set_and_detects_reviewed_regression(self):
        before = self.preview()
        missing = self.cli("project-run", "--approve", before["run_sha256"])
        self.assertEqual(missing.returncode, 1, missing.stderr)
        self.assertIn("ERR_MODULE_NOT_FOUND", json.loads(missing.stdout)["output"])
        blocked = self.cli("project-preview", selected=[self.first], roots=[_ROOT])
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        pin = self.preview(self.selected, [_ROOT])["run_sha256"]
        passed = self.cli("project-run", "--approve", pin, selected=self.selected, roots=[_ROOT])
        self.assertEqual(passed.returncode, 0, passed.stderr)
        observed = json.loads(passed.stdout)
        self.assertIn("ok 1 - offline package closure", observed["output"])
        self.assertTrue(observed["container_removed"])
        newer = [self.first, self.package("number", _DEP, b"export const value = 39;\n")]
        stale = self.cli("project-run", "--approve", pin, selected=newer, roots=[_ROOT])
        self.assertEqual((stale.returncode, stale.stdout), (3, ""))
        fresh_pin = self.preview(newer, [_ROOT])["run_sha256"]
        failed = self.cli("project-run", "--approve", fresh_pin, selected=newer, roots=[_ROOT])
        self.assertEqual(failed.returncode, 1, failed.stderr)
        observed = json.loads(failed.stdout)
        self.assertIn("not ok 1 - offline package closure", observed["output"])
        self.assertTrue(observed["container_removed"])
        own = subprocess.run(["/usr/bin/docker", "--host=unix:///var/run/docker.sock", "ps", "-aq",
                              "--filter", "label=org.xenteck.node-project=v1"],
                             text=True, capture_output=True, check=True, timeout=10)
        self.assertEqual(own.stdout, "")
        self.assertEqual(list(self.work.iterdir()), [self.work / self.test])
        print("Real Docker resolved a reviewed two-package Node closure offline and removed both outcomes")
