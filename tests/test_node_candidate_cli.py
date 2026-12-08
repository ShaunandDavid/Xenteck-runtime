"""Real operator handoff and offline verification, without executing source."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from xenteck.node_candidate import _metadata, _pack


class NodeCandidateCli(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.workspace = root / "project"
        self.workspace.mkdir()
        self.private = root / "private"
        self.private.mkdir(mode=0o700)
        self.archive = self.private / "review.zip"
        self.payload = {"source.mjs": b"export const x=1;\r\n",
                        "example.test.mjs": b"throw new Error('do not execute project bytes');\n"}
        for name, data in self.payload.items():
            (self.workspace / name).write_bytes(data)
        (self.workspace / "package.json").write_bytes(b"never load project configuration")
        self.selection = ("--source", "source.mjs", "--test", "example.test.mjs")
        self.preview = self.success(self.cli("preview", *self.selection, workspace=True))

    def cli(self, *args, workspace=False):
        base = [sys.executable, "-m", "xenteck.cli", "node-tests"]
        if workspace:
            base += ["--workspace", str(self.workspace)]
        return subprocess.run([*base, *args], capture_output=True, text=True, timeout=10)

    def success(self, finished):
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return json.loads(finished.stdout)

    def stage(self, target=None):
        return self.cli("stage", "--expect", self.preview["snapshot_sha256"], "--destination",
                        str(target or self.archive), *self.selection, workspace=True)

    def inspect(self, archive_sha, snap=None, path=None, **kwargs):
        return self.cli("inspect-candidate", "--archive", str(path or self.archive),
                        "--expect-archive", archive_sha, "--expect-snapshot",
                        snap or self.preview["snapshot_sha256"], **kwargs)

    def test_real_cli_stages_exact_bytes_and_verifies_without_source_workspace(self):
        report = self.success(self.stage())
        self.assertEqual(report["status"], "candidate_staged")
        self.assertIs(report["execution_enabled"], False)
        self.assertEqual(report["snapshot_sha256"], self.preview["snapshot_sha256"])
        self.assertEqual(report["archive_sha256"], sha256(self.archive.read_bytes()).hexdigest())
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        with ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()), {"selection.json", *self.payload})
            for name, data in self.payload.items():
                self.assertEqual(z.read(name), data)
                self.assertEqual((self.workspace / name).read_bytes(), data)
        self.workspace.rename(self.workspace.with_name("moved"))
        inspected = self.success(self.inspect(report["archive_sha256"]))
        self.assertEqual(inspected, report | {"status": "candidate_verified"})
        self.assertNotIn("do not execute", json.dumps(inspected))

    def test_stage_refuses_stale_destination_overwrite_and_redirect(self):
        result = self.success(self.stage())
        unchanged = self.archive.read_bytes()
        self.assertEqual(self.stage().returncode, 2)
        linked = self.private / "linked.zip"
        linked.symlink_to(self.archive)
        self.assertEqual(self.stage(linked).returncode, 2)
        loose = self.private.parent / "loose"
        loose.mkdir(mode=0o755)
        self.assertEqual(self.stage(loose / "review.zip").returncode, 2)
        self.assertEqual(self.stage(self.workspace / "inside.zip").returncode, 2)
        (self.workspace / "source.mjs").write_bytes(b"export const x=2;\r\n")
        stale = self.private / "stale.zip"
        rejected = self.stage(stale)
        self.assertEqual(rejected.returncode, 3)
        self.assertFalse(stale.exists())
        self.assertEqual(self.archive.read_bytes(), unchanged)
        self.assertEqual(self.success(self.inspect(result["archive_sha256"]))["status"], "candidate_verified")

    def test_inspection_requires_both_independent_pins_and_a_private_regular_path(self):
        result = self.success(self.stage())
        archive = result["archive_sha256"]
        for attempt, expected in ((self.inspect("0" * 64), 3), (self.inspect(archive, "0" * 64), 3),
                                  (self.inspect(archive, workspace=True), 2)):
            self.assertEqual(attempt.returncode, expected)
            self.assertEqual(attempt.stdout, "")
        alias = self.private / "alias.zip"
        alias.symlink_to(self.archive)
        self.assertEqual(self.inspect(archive, path=alias).returncode, 2)
        self.archive.chmod(0o644)
        self.assertEqual(self.inspect(archive).returncode, 2)

    def test_recomputed_archive_hash_does_not_bypass_manifest_or_exact_layout(self):
        staged = self.success(self.stage())
        before = self.archive.read_bytes()
        report = {k: staged[k] for k in ("manifest", "execution_enabled", "snapshot_sha256")}
        entries = {"selection.json": _metadata(report), **dict(sorted(self.payload.items()))}
        for raw in (
            before + b"unlisted trailer",
            _pack(entries | {"unexpected.mjs": b"ignored"}),
            _pack(entries | {"source.mjs": b"export const x=2;\r\n"}),
            _pack(entries | {"selection.json": _metadata(report | {"execution_enabled": True})}),
        ):
            with self.subTest(length=len(raw)):
                self.archive.write_bytes(raw)
                inspected = self.inspect(sha256(raw).hexdigest())
                self.assertEqual(inspected.returncode, 2)
                self.assertEqual(inspected.stdout, "")
