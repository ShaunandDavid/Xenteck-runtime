"""Cross-process, read-only review of a bounded offline npm lock."""
from copy import deepcopy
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
from unittest.mock import patch

from xenteck import npm_lock_review as review, npm_rehearsal as fixture


def archive(name, version="1.0.0", deps=None, *, scripts=False):
    metadata = {"name": name, "version": version, "type": "commonjs", "main": "index.cjs"}
    if deps:
        metadata["dependencies"] = deps
    if scripts:
        metadata["scripts"] = {"postinstall": "node -e \"process.exit(81)\""}
    buf = BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as stream:
        for key, data in (("package.json", fixture._json(metadata)), ("index.cjs", b"exports.x = 'PRIVATE_CODE';\n")):
            member = tarfile.TarInfo("package/" + key)
            member.size = len(data)
            stream.addfile(member, BytesIO(data))
    return gzip.compress(buf.getvalue(), mtime=0)


class NpmLockReview(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project, self.private = root / "project", root / "private"
        self.project.mkdir()
        self.private.mkdir(mode=0o700)
        self.manifest = {"name": "tooling", "version": "0.0.1", "dependencies": {"direct": "file:archives/direct.tgz"}}
        self.direct, self.leaf = self.private / "direct.tgz", self.private / "leaf-1.0.0.tgz"
        self.write_archive(self.direct, archive("direct", deps={"leaf": "1.0.0"}))
        self.write_archive(self.leaf, archive("leaf"))
        self.lock = {"name": "tooling", "version": "0.0.1", "requires": True,
                     "lockfileVersion": 3, "packages": {"": self.manifest,
                       "node_modules/direct": {"version": "1.0.0", "integrity": fixture._sri(self.direct.read_bytes()),
                                               "resolved": "file:archives/direct.tgz", "dependencies": {"leaf": "1.0.0"}},
                       "node_modules/leaf": {"version": "1.0.0", "integrity": fixture._sri(self.leaf.read_bytes()),
                                             "resolved": "file:archives/leaf-1.0.0.tgz"}}}
        (self.project / "package.json").write_bytes(fixture._json(self.manifest))
        self.write_lock()

    def write_lock(self):
        (self.project / "package-lock.json").write_bytes(fixture._json(self.lock))

    def write_archive(self, path, data):
        path.write_bytes(data)
        path.chmod(0o600)

    def expected(self):
        result = review.inspect(self.project)
        return {"expect_lock": result["lock_sha256"], "expect_manifest": result["manifest_sha256"]}

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "npm-lock-review", "--workspace", str(self.project), *args],
                              capture_output=True, text=True, timeout=10)

    def test_real_cli_reopens_exact_lock_and_private_archives_without_writes(self):
        before = {p: p.read_bytes() for p in [*self.project.iterdir(), *self.private.iterdir()]}
        first = self.cli()
        self.assertEqual(first.returncode, 0, first.stderr)
        summary = json.loads(first.stdout)
        self.assertEqual(summary["status"], "declarations_only")
        self.assertTrue(all("archive_bytes" not in row for row in summary["packages"]))
        flags = ["--archives", str(self.private), "--expect-manifest", summary["manifest_sha256"],
                 "--expect-lock", summary["lock_sha256"]]
        checked = self.cli(*flags)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        view = json.loads(checked.stdout)
        self.assertEqual(view["status"], "archives_verified")
        self.assertEqual(view["roots"], ["direct"])
        self.assertIs(view["execution_enabled"], False)
        self.assertEqual({p["archive_sha256"] for p in view["packages"]},
                         {sha256(before[p]).hexdigest() for p in (self.direct, self.leaf)})
        self.assertNotIn("PRIVATE_CODE", checked.stdout)
        self.assertNotIn(str(self.private), checked.stdout)
        self.assertEqual(before, {p: p.read_bytes() for p in [*self.project.iterdir(), *self.private.iterdir()]})
        self.write_archive(self.leaf, archive("leaf", version="2.0.0"))
        stale = self.cli(*flags)
        self.assertEqual(stale.returncode, 3)
        self.assertEqual(stale.stdout, "")
        print("Real CLI reopened an exact offline npm lock with verified local artifacts, rejected drift, and never installed")

    def test_metadata_pin_gate_precedes_archive_io(self):
        expected = self.expected()
        with patch.object(review, "_read_at", side_effect=AssertionError("premature archive read")):
            with self.assertRaisesRegex(ValueError, "both exact"):
                review.inspect(self.project, archives=self.private)
            self.lock["packages"]["node_modules/leaf"]["resolved"] = "file:archives/leaf.tgz"
            self.write_lock()
            with self.assertRaises(review.LockChanged):
                review.inspect(self.project, archives=self.private, **expected)
            self.assertEqual(review.inspect(self.project)["status"], "declarations_only")

    def test_unsupported_metadata_shapes_and_noncanonical_references(self):
        baseline = deepcopy(self.lock)
        for section, replacement in (
            ("resolved", "https://user:secret@invalid.test/a.tgz"), ("resolved", "file:archives/../x.tgz"),
            ("resolved", "file:archives/leaf%2e-1.0.0.tgz"), ("resolved", "file:archives/DIRECT.tgz"),
            ("hasInstallScript", True), ("dependencies", {"direct": "1.0.0"}),
            ("optional", True), ("version", "^1"), ("integrity", "sha512-AAAA"),
        ):
            self.lock = deepcopy(baseline)
            self.lock["packages"]["node_modules/leaf"][section] = replacement
            self.write_lock()
            with self.subTest(section=section), self.assertRaises(ValueError):
                review.inspect(self.project)
        self.lock = deepcopy(baseline)
        del self.lock["packages"]["node_modules/leaf"]
        self.write_lock()
        with self.assertRaisesRegex(ValueError, "transitive"):
            review.inspect(self.project)
        self.lock = deepcopy(baseline)
        del self.lock["packages"]["node_modules/direct"]["dependencies"]
        self.write_lock()
        with self.assertRaisesRegex(ValueError, "outside"):
            review.inspect(self.project)

    def test_archive_verified_identity_not_just_integrity(self):
        row = self.lock["packages"]["node_modules/leaf"]
        for data in (archive("other"), archive("leaf", "2.0.0"), archive("leaf", scripts=True),
                     archive("leaf", deps={"direct": "1.0.0"})):
            self.write_archive(self.leaf, data)
            row["integrity"] = fixture._sri(data)
            self.write_lock()
            with self.assertRaises(ValueError):
                review.inspect(self.project, archives=self.private, **self.expected())

    def test_links_shared_artifacts_and_duplicate_keys_refused(self):
        expected = self.expected()
        target = self.private / "other.tgz"
        self.leaf.rename(target)
        self.leaf.symlink_to(target)
        with self.assertRaises((OSError, ValueError)):
            review.inspect(self.project, archives=self.private, **expected)
        self.leaf.unlink()
        os.link(target, self.leaf)
        with self.assertRaises(ValueError):
            review.inspect(self.project, archives=self.private, **expected)
        self.leaf.unlink()
        target.rename(self.leaf)
        self.private.chmod(0o755)
        with self.assertRaises((ValueError, review.StaleCapture)):
            review.inspect(self.project, archives=self.private, **expected)
        with self.assertRaises(ValueError):
            review.inspect(self.project, archives=self.project, **expected)
        metadata = self.project / "package-lock.json"
        metadata.write_bytes(b'{"packages":{},"packages":{}}')
        with self.assertRaisesRegex(ValueError, "invalid npm metadata"):
            review.inspect(self.project)

    def test_earlier_artifact_or_metadata_changes_during_verification(self):
        pins = self.expected()
        actual = review._read_at
        count = 0

        def change(fd, name, limit):
            nonlocal count
            result = actual(fd, name, limit)
            count += 1
            if count == 2:
                path = self.project / "package.json"
                path.write_bytes(path.read_bytes() + b" ")
            return result

        with patch.object(review, "_read_at", side_effect=change):
            with self.assertRaises(review.StaleCapture):
                review.inspect(self.project, archives=self.private, **pins)
