"""Run the real read-only dependency inventory CLI against disposable manifests."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class DependencyInventory(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.workspace = self.root / "project"
        self.workspace.mkdir()
        self.manifest = self.workspace / "pyproject.toml"
        self.manifest.write_text('''
[project]
name = "redacted-project"
dependencies = ["Example_Name[Fast.Mode]==1.2.3", "ranges>=2.0,<3", "floating", "series==2.*",
                "conditional==4 ; python_version > 'PRIVATE_MARKER'",
                "direct @ https://PRIVATE_TOKEN@example.invalid/secret.whl",
                "./private_path", "candidate===PRIVATE_ARBITRARY"]
[project.optional-dependencies]
"Test.Tools" = ["example-name==2.0", "safe==1.3rc2"]
[dependency-groups]
qa = ["coverage==7.0", {include-group = "PRIVATE_GROUP_REFERENCE"}]
[build-system]
requires = ["wheel==0.45.1"]
build-backend = "PRIVATE_BUILD_MODULE"
[tool.uv.sources]
fallback = {url = "https://PRIVATE_OVERRIDE@example.invalid/private.zip"}
''')

    def cli(self, *arguments, workspace=None, guard=None):
        prefix = [sys.executable, "-c", guard] if guard else [sys.executable, "-m", "xenteck.cli"]
        return subprocess.run([*prefix, "dependency-inventory", "--workspace", str(workspace or self.workspace),
                               *arguments], cwd=self.root, capture_output=True, text=True, timeout=8,
                              env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})

    def read(self, *args, **kwargs):
        run = self.cli(*args, **kwargs)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, "")
        self.assertNotIn("PRIVATE_", run.stdout)
        self.assertNotIn(str(self.root), run.stdout)
        self.assertNotIn("example.invalid", run.stdout)
        return json.loads(run.stdout)

    def test_actual_cli_redacts_sources_and_classifies_pin_range_group_and_marker(self):
        report = self.read()
        self.assertEqual(report["manifest_sha256"], sha256(self.manifest.read_bytes()).hexdigest())
        self.assertEqual(report["coverage"], "partial")
        groups = {(row["section"], row["group"]): row["declarations"] for row in report["groups"]}
        self.assertEqual(groups["runtime", None], [
            {"name": "example-name", "extras": ["fast-mode"], "kind": "exact_pin", "version": "1.2.3"},
            {"name": "ranges", "kind": "constrained"}, {"name": "floating", "kind": "unpinned"},
            {"name": "series", "kind": "constrained"}, {"name": "conditional", "kind": "conditional"},
            {"name": "direct", "kind": "direct_reference"}, {"kind": "unsupported"},
            {"name": "candidate", "kind": "unsupported"},
        ])
        self.assertIn(("optional", "test-tools"), groups)
        for marker in ("conditional_not_resolved", "direct_reference_not_resolved",
                       "group_include_not_resolved", "uv_resolution_settings_not_examined"):
            self.assertIn(marker, report["notices"])
        self.assertIn({"kind": "group_include"}, groups["dependency_group", "qa"])
        lock = report["lock_preview"]
        self.assertIs(lock["installable"], False)
        self.assertIs(lock["artifact_hashes_verified"], False)
        self.assertIs(lock["resolves_transitive_dependencies"], False)
        self.assertEqual(len(lock["declared_exact_pins"]), 5)
        self.assertEqual(lock["multiple_declared_versions"], ["example-name"])
        self.assertNotIn("conditional", [row["name"] for row in lock["declared_exact_pins"]])

    def test_no_tool_process_network_database_or_writes_and_exact_content_recheck(self):
        guard = """
import os, sys
def observe(event, args):
    if event.startswith(("socket.", "sqlite3.")) or event in {"subprocess.Popen", "os.system"}:
        raise AssertionError("dependency inventory attempted runtime activity")
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise AssertionError("dependency inventory attempted a write")
sys.addaudithook(observe)
from xenteck.cli import main
raise SystemExit(main())
"""
        before = self.manifest.read_bytes()
        report = self.read(guard=guard)
        digest = report["manifest_sha256"]
        self.assertEqual(self.read("--expect", digest, guard=guard), report)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(list(self.workspace.iterdir()), [self.manifest])
        self.manifest.write_bytes(before + b"\n# meaningful for the exact byte pin\n")
        stale = self.cli("--expect", digest, guard=guard)
        self.assertEqual(stale.returncode, 3, stale.stderr)
        self.assertEqual(stale.stdout, "")
        self.assertIn("changed", stale.stderr)
        self.assertNotEqual(self.read()["manifest_sha256"], digest)

    def test_dynamic_absent_or_conditionally_unsupported_is_not_empty_complete(self):
        self.manifest.write_text('''
[project]
dynamic = ["dependencies", "optional-dependencies"]
[tool.poetry.dependencies]
"PRIVATE_SOURCE" = {path = "PRIVATE_PATH"}
''')
        dynamic = self.read()
        self.assertEqual(dynamic["groups"], [])
        self.assertEqual(dynamic["coverage"], "partial")
        self.assertEqual(sorted(dynamic["notices"]), [
            "build_requirements_unspecified", "dynamic_optional", "dynamic_runtime",
            "poetry_configuration_not_examined",
        ])
        self.manifest.write_text('[build-system]\nrequires = ["wheel==1.0"]\n')
        static = self.read()
        self.assertIn("no_static_project_table", static["notices"])
        self.assertEqual(static["coverage"], "partial")
        self.assertEqual([g["section"] for g in static["groups"]], ["build"])
        self.manifest.write_text('[project]\ndependencies = []\n[build-system]\nrequires = []\n')
        self.assertEqual(self.read()["coverage"], "static_declarations_only")

    def test_linked_and_unrecognized_paths_refused_without_fallback(self):
        other = self.root / "external.toml"
        self.manifest.rename(other)
        self.manifest.symlink_to(other)
        denied = self.cli()
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertIn("confined regular", denied.stderr)
        self.manifest.unlink()
        os.link(other, self.manifest)
        self.assertEqual(self.cli().returncode, 2)
        self.manifest.unlink()
        other.rename(self.manifest)
        alias = self.root / "alias"
        alias.symlink_to(self.workspace)
        self.assertEqual(self.cli(workspace=alias).returncode, 2)
        subdir = self.workspace / "subdir"
        subdir.mkdir()
        self.assertEqual(self.cli(workspace=str(subdir) + "/..").returncode, 2)
        self.assertEqual(self.cli("--manifest", "../external.toml").returncode, 2)

    def test_malformed_tables_and_alias_collisions_fail_without_raw_output(self):
        for bad in (
            "[project\nPRIVATE_TOML",
            '[project]\ndependencies=["PRIVATE_ENTRY", 3]\n',
            '[project]\ndynamic=["dependencies"]\ndependencies=[]\n',
            '[project.optional-dependencies]\n"Private/Slash"=[]\n',
            '[dependency-groups]\n"Docs_QA"=[]\n"docs-qa"=[]\n',
            '[build-system]\nbuild-backend="PRIVATE_BACKEND"\n',
            "[project]\ndependencies=[" + ",".join('"sample"' for _ in range(129)) + "]\n",
        ):
            self.manifest.write_text(bad)
            with self.subTest(length=len(bad)):
                run = self.cli()
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assertEqual(run.stdout, "")
                self.assertNotIn("PRIVATE_", run.stderr)
                self.assertNotIn("Private/Slash", run.stderr)
                self.assertNotIn(str(self.root), run.stderr)
