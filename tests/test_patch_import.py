"""Produce a standard Git patch and independently compare real applied bytes."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_repository import GIT, git, initialize


@unittest.skipUnless(GIT, "requires local Git")
class PatchImport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.baseline = {
            "alpha.txt": "".join(f"baseline {index}\n" for index in range(1, 20)).encode(),
            "beta.txt": b"PRIVATE_PATCH_TEXT\r\nold text",
            "unchanged.txt": b"baseline-only sentinel\n",
        }
        self.changed = {
            "alpha.txt": b"new first\n" + self.baseline["alpha.txt"].split(b"\n", 1)[1] + b"new last\n",
            "beta.txt": b"PRIVATE_PATCH_TEXT\r\nnew text\r\n",
        }
        for path, data in self.baseline.items():
            (self.repo / path).write_bytes(data)
        initialize(self.repo)
        self.head = git(self.repo, "rev-parse", "HEAD").strip().decode()
        self.patch = self.root / "result.patch"
        self.bundle = self.root / "bundle.json"
        for path, data in self.changed.items():
            (self.repo / path).write_bytes(data)
        self.original = git(self.repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--full-index",
                            "-U1", "--", *self.changed)
        for path, data in self.baseline.items():
            (self.repo / path).write_bytes(data)
        self.write_patch(self.original)
        self.source_index = (self.repo / ".git/index").read_bytes()

    def write_patch(self, raw):
        self.patch.write_bytes(raw)
        self.patch.chmod(0o600)

    def call(self, command, *args, destination=None):
        argv = [sys.executable, "-m", "xenteck.checkout", "--source", str(self.repo)]
        if destination:
            argv += ["--destination", str(destination)]
        return subprocess.run(argv + [command, *args], check=False, capture_output=True, text=True, timeout=18)

    def invoke(self, *, pin=None, paths=None, commit=None, patch=None):
        patch = self.patch if patch is None else patch
        digest = sha256(self.patch.read_bytes()).hexdigest() if pin is None else pin
        result = self.call("import-patch", str(patch), "--expect", digest, "--commit", commit or self.head,
                           *(self.baseline if paths is None else paths), destination=self.bundle)
        self.assertNotIn("PRIVATE_PATCH_TEXT", result.stdout + result.stderr)
        return result

    def accepted(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def refused(self, **kw):
        result = self.invoke(**kw)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(self.bundle.exists())
        self.assertEqual(list(self.root.glob(".xenteck-document-*")), [])
        return result.stderr

    def test_independent_git_application_matches_private_review_and_materialized_bytes(self):
        self.assertGreaterEqual(self.original.count(b"\n@@"), 3)
        result = self.accepted(self.invoke())
        self.assertEqual(result["changed_paths"], sorted(self.changed))
        self.assertEqual(stat.S_IMODE(self.bundle.stat().st_mode), 0o600)
        self.assertEqual(result["bundle_sha256"], sha256(self.bundle.read_bytes()).hexdigest())
        self.assertFalse(result["authorizes_execution"])
        self.assertFalse(result["source_modified"])
        review = self.accepted(self.call("verify-bundle", str(self.bundle), "--expect", result["bundle_sha256"]))
        self.assertEqual(review["review"]["commit"], self.head)
        candidate = self.root / "candidate"
        self.accepted(self.call("materialize", str(self.bundle), "--approve", result["bundle_sha256"],
                                destination=candidate))
        oracle = self.root / "oracle"
        oracle.mkdir()
        for name, data in self.baseline.items():
            (oracle / name).write_bytes(data)
        initialize(oracle)
        git(oracle, "apply", "--index", str(self.patch))
        for name in self.baseline:
            self.assertEqual((candidate / "workspace" / name).read_bytes(), (oracle / name).read_bytes())
            self.assertEqual((self.repo / name).read_bytes(), self.baseline[name])
        self.assertEqual(self.source_index, (self.repo / ".git/index").read_bytes())
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip().decode(), self.head)
        self.assertFalse((candidate / "workspace" / ".git").exists())
        print("Real Git CLI verified the exact multi-file patch review and materialization without changing the source", flush=True)

    def test_fail_closed_for_modified_bodies_selectors_git_ids_and_file_metadata(self):
        for raw in (
            self.original + b"\n",
            self.original + self.original,
            self.original.replace(b"diff --git a/alpha.txt b/alpha.txt", b"diff --git a/alpha.txt b/other.txt", 1),
            self.original.replace(b"--- a/alpha.txt", b"--- /dev/null", 1),
            self.original.replace(b"--- a/alpha.txt", b"new file mode 100644\n--- a/alpha.txt", 1),
            self.original.replace(b"100644", b"100755", 1),
            self.original.replace(b" baseline 2\n", b" wrong preimage\n", 1),
            self.original.replace(b"@@ -1,2 +1,2 @@", b"@@ -1,2 +2,2 @@", 1),
            self.original.replace(b"new first", b"different replacement", 1),
            b"x" * (256 * 1024 + 1),
        ):
            self.assertNotEqual(raw, self.original)
            with self.subTest(case=sha256(raw).hexdigest()[:10]):
                self.write_patch(raw)
                self.refused()
        self.write_patch(self.original)
        self.refused(paths=["alpha.txt", "unchanged.txt"])
        self.refused(pin="0"*64)
        self.refused(commit="0"*40)
        self.assertEqual(self.source_index, (self.repo / ".git/index").read_bytes())

    def test_exact_zero_context_insertions_and_deletions_match_git(self):
        (self.repo / "alpha.txt").write_bytes(b"")
        (self.repo / "beta.txt").write_bytes(self.baseline["beta.txt"] + b" plus")
        patch = git(self.repo, "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--full-index",
                    "-U0", "--", *self.changed)
        for path, data in self.baseline.items():
            (self.repo / path).write_bytes(data)
        self.write_patch(patch)
        outcome = self.accepted(self.invoke())
        review = json.loads(self.bundle.read_text())
        self.assertEqual(outcome["changed_paths"], ["alpha.txt", "beta.txt"])
        self.assertEqual({row["path"]: row["candidate"].encode() for row in review["changes"]},
                         {"alpha.txt": b"", "beta.txt": self.baseline["beta.txt"] + b" plus"})

    def test_staged_unstaged_and_linked_or_existing_artifacts_never_publish(self):
        selected = self.repo / "unchanged.txt"
        selected.write_bytes(b"uncommitted change\n")
        self.refused()
        git(self.repo, "add", "unchanged.txt")
        selected.write_bytes(self.baseline["unchanged.txt"])
        self.refused()
        git(self.repo, "reset", "--quiet", "HEAD", "--", "unchanged.txt")
        link = self.root / "linked.patch"
        link.symlink_to(self.patch)
        self.refused(patch=link)
        link.unlink()
        os.link(self.patch, link)
        self.refused()
        link.unlink()
        self.patch.chmod(0o644)
        self.refused()
        self.patch.chmod(0o600)
        self.bundle.write_bytes(b"unchanged destination")
        result = self.invoke()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.bundle.read_bytes(), b"unchanged destination")
