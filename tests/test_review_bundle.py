"""Portable multi-file reviews against real, independently prepared Git fixtures."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_repository import GIT, git, initialize
from xenteck.checkout import check_candidate, compose_reviews, export_bundle, materialize, prepare, verify_bundle
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace


@unittest.skipUnless(GIT, "requires trusted local Git")
class ReviewBundles(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.baselines = {
            "a.py": b"value = 3\r\nname = 'baseline'",
            "b.txt": b"before\n" * 3000,
            "other.txt": b"untouched\n",
        }
        for path, content in self.baselines.items():
            (self.source / path).write_bytes(content)
        (self.source / ".env").write_text("synthetic protected file")
        initialize(self.source)
        self.head = git(self.source, "rev-parse", "HEAD").strip().decode()
        self.repo = Repository(Workspace(self.source), GIT)
        self.copy = self.root / "task"
        self.artifact = self.root / "review.json"
        self.receiver = self.root / "receiver"
        git(self.source, "clone", "--quiet", "--no-local", "--", str(self.source), str(self.receiver))
        self.peer = Repository(Workspace(self.receiver), GIT)

    async def edit(self):
        await prepare(self.repo, self.copy, self.head, list(reversed(self.baselines)))
        (self.copy / "workspace/a.py").write_bytes(b"value = 4\r\nname = 'candidate'")
        (self.copy / "workspace/b.txt").write_bytes(b"after\n" * 3000)

    def cli(self, checkout, *args):
        result = subprocess.run([sys.executable, "-m", "xenteck.checkout",
                                 "--source", str(checkout), *args],
                                check=True, capture_output=True, timeout=15)
        return json.loads(result.stdout)

    async def test_cli_roundtrip_full_diffs_and_no_git_changes_after_removing_task_copy(self):
        await self.edit()
        indices = [(checkout / ".git/index").read_bytes() for checkout in (self.source, self.receiver)]
        exported = self.cli(self.source, "--destination", str(self.copy), "bundle", str(self.artifact))
        self.assertEqual(stat.S_IMODE(self.artifact.stat().st_mode), 0o600)
        self.assertEqual(exported["changed_paths"], ["a.py", "b.txt"])
        raw = self.artifact.read_bytes()
        second = await export_bundle(self.repo, self.copy, self.root / "second.json")
        self.assertEqual(exported, second)
        relocated = self.root / "transferred.json"
        relocated.write_bytes(raw)
        shutil.rmtree(self.copy)
        self.artifact.unlink()
        report = self.cli(self.receiver, "verify-bundle", str(relocated), "--expect", exported["bundle_sha256"])
        self.assertEqual(report["review"]["commit"], self.head)
        self.assertEqual(report["review"]["baseline"], {
            path: sha256(base).hexdigest() for path, base in self.baselines.items()})
        a, b = report["review"]["changes"]
        self.assertIn("-value = 3\r\n", a["diff"])
        self.assertIn("+name = 'candidate'\n\\ No newline at end of file\n", a["diff"])
        self.assertEqual(b["candidate"], "after\n" * 3000)
        self.assertEqual((b["diff"].count("-before\n"), b["diff"].count("+after\n")), (3000, 3000))
        for checkout, index in zip((self.source, self.receiver), indices, strict=True):
            self.assertEqual((checkout / ".git/index").read_bytes(), index)
            self.assertEqual(git(checkout, "rev-parse", "HEAD").strip().decode(), self.head)
            for path, content in self.baselines.items():
                self.assertEqual((checkout / path).read_bytes(), content)

    async def test_stale_working_copy_index_or_head_refuses_verification(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        expect = info["bundle_sha256"]
        untouched = self.receiver / "other.txt"
        untouched.write_text("unsaved work\n")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await verify_bundle(self.peer, self.artifact, expect)
        git(self.receiver, "add", "--", untouched.name)
        untouched.write_bytes(self.baselines[untouched.name])
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await verify_bundle(self.peer, self.artifact, expect)
        git(self.receiver, "reset", "--quiet", "HEAD", "--", untouched.name)
        git(self.receiver, "commit", "--quiet", "--allow-empty", "-m", "new commit")
        with self.assertRaisesRegex(RepositoryError, "HEAD changed"):
            await verify_bundle(self.peer, self.artifact, expect)

    async def test_tampered_and_malformed_records_fail_even_with_recomputed_file_hash(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        raw = self.artifact.read_bytes()
        for mutate in (
            lambda obj: obj["changes"][0].update(diff="prettier but false"),
            lambda obj: obj["changes"][0].update(after="0" * 64),
            lambda obj: obj["changes"][0].update(path="../a.py"),
            lambda obj: obj["changes"][1].update(path="a.py"),
            lambda obj: obj["changes"][0].update(candidate="\ud800"),
            lambda obj: obj["baseline"].update({".env": "0" * 64}),
            lambda obj: obj["baseline"].update({"other.txt": "0" * 64}),
            lambda obj: obj.update(version=True),
        ):
            obj = json.loads(raw)
            mutate(obj)
            bad = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()
            self.artifact.write_bytes(bad)
            with self.assertRaises((RepositoryError, ValueError)):
                await verify_bundle(self.peer, self.artifact, sha256(bad).hexdigest())
        for bad in (b"not json", b"[" * 1200, b'{"version":1,' + raw[1:]):
            self.artifact.write_bytes(bad)
            with self.assertRaises(RepositoryError):
                await verify_bundle(self.peer, self.artifact, sha256(bad).hexdigest())
        with self.assertRaisesRegex(RepositoryError, "fingerprint"):
            await verify_bundle(self.peer, self.artifact, info["bundle_sha256"])

    async def test_denies_protected_locations_no_changes_overwrite_links_and_oversize(self):
        await prepare(self.repo, self.copy, self.head, ["a.py"])
        with self.assertRaisesRegex(RepositoryError, "no changed files"):
            await export_bundle(self.repo, self.copy, self.artifact)
        (self.copy / "workspace/a.py").write_text("value = 10\n")
        for target in (self.copy / "workspace/review.json", self.source / "review.json"):
            with self.assertRaises(ValueError):
                await export_bundle(self.repo, self.copy, target)
        info = await export_bundle(self.repo, self.copy, self.artifact)
        raw = self.artifact.read_bytes()
        with self.assertRaises(FileExistsError):
            await export_bundle(self.repo, self.copy, self.artifact)
        self.assertEqual(self.artifact.read_bytes(), raw)
        link = self.root / "alias.json"
        link.symlink_to(self.artifact)
        with self.assertRaises(ValueError):
            await verify_bundle(self.peer, link, info["bundle_sha256"])
        link.unlink()
        link.hardlink_to(self.artifact)
        with self.assertRaisesRegex(RepositoryError, "standalone"):
            await verify_bundle(self.peer, link, info["bundle_sha256"])
        link.unlink()
        with self.artifact.open("wb") as stream:
            stream.truncate(16 * 1_048_576 + 1)
        with self.assertRaisesRegex(RepositoryError, "byte limit"):
            await verify_bundle(self.peer, self.artifact, info["bundle_sha256"])


    async def test_cli_materializes_exact_files_from_separate_checkout(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        shutil.rmtree(self.copy)
        target = self.root / "new-review"
        index = (self.receiver / ".git/index").read_bytes()
        result = self.cli(self.receiver, "--destination", str(target), "materialize", str(self.artifact),
                          "--approve", info["bundle_sha256"])
        candidate = Path(result["workspace"])
        expected = self.baselines | {"a.py": b"value = 4\r\nname = 'candidate'", "b.txt": b"after\n" * 3000}
        self.assertEqual(result["changed_paths"], ["a.py", "b.txt"])
        self.assertEqual(result["unchanged_paths"], ["other.txt"])
        self.assertEqual(result["file_sha256"], {path: sha256(data).hexdigest() for path, data in expected.items()})
        self.assertEqual({p.name: p.read_bytes() for p in candidate.iterdir()}, expected)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)
        self.assertEqual(result, json.loads((target / "candidate.json").read_text()) | {"workspace": str(candidate)})
        self.assertFalse((target / ".building").exists())
        self.assertEqual((self.receiver / ".git/index").read_bytes(), index)
        self.assertEqual(git(self.receiver, "rev-parse", "HEAD").strip().decode(), self.head)
        self.assertEqual({p: (self.receiver / p).read_bytes() for p in self.baselines}, self.baselines)
        with self.assertRaisesRegex(ValueError, "must be new"):
            await materialize(self.peer, self.artifact, target, info["bundle_sha256"])

    async def test_materialize_denies_stale_unapproved_and_invalid_review_without_creating_output(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        target = self.root / "never-created"
        with self.assertRaisesRegex(RepositoryError, "fingerprint"):
            await materialize(self.peer, self.artifact, target, "0" * 64)
        self.assertFalse(target.exists())
        (self.receiver / "a.py").write_text("changed")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await materialize(self.peer, self.artifact, target, info["bundle_sha256"])
        self.assertFalse(target.exists())
        (self.receiver / "a.py").write_bytes(self.baselines["a.py"])
        malformed = json.loads(self.artifact.read_bytes())
        malformed["changes"][0]["diff"] = "not the validated diff"
        raw = json.dumps(malformed, sort_keys=True, separators=(",", ":")).encode()
        self.artifact.write_bytes(raw)
        with self.assertRaisesRegex(RepositoryError, "reconstructed"):
            await materialize(self.peer, self.artifact, target, sha256(raw).hexdigest())
        self.assertFalse(target.exists())

    async def test_failed_staging_never_publishes_partial_candidate(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        target = self.root / "candidate"
        write = Workspace.write

        async def fail_later(workspace, path, text):
            if path == "b.txt":
                self.assertTrue((target / ".building/a.py").exists())
                self.assertFalse((target / "workspace").exists())
                raise OSError("synthetic write failure")
            return await write(workspace, path, text)

        with patch.object(Workspace, "write", fail_later):
            with self.assertRaisesRegex(OSError, "synthetic write"):
                await materialize(self.peer, self.artifact, target, info["bundle_sha256"])
        self.assertFalse(target.exists())
        result = await materialize(self.peer, self.artifact, target, info["bundle_sha256"])
        self.assertTrue(Path(result["workspace"]).is_dir())


    async def test_reopened_check_reports_only_exact_selected_candidate_metadata(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        expected = info["bundle_sha256"]
        target = self.root / "candidate-check"
        built = await materialize(self.peer, self.artifact, target, expected)
        shutil.rmtree(self.copy)
        # Unselected files are deliberately not reviewed, including this local edit.
        (self.receiver / "new-unselected.txt").write_text("UNSELECTED PRIVATE TEXT")
        index = (self.receiver / ".git/index").read_bytes()
        before = {str(p.relative_to(target)): (p.stat().st_mtime_ns, p.read_bytes())
                  for p in target.rglob("*") if p.is_file()}
        args = ["--destination", str(target), "check-candidate", str(self.artifact), "--expect", expected]
        result = self.cli(self.receiver, *args)
        self.assertEqual(result, self.cli(self.receiver, *args))
        self.assertEqual(result["unselected_source"], "not_inspected")
        self.assertIs(result["authorizes_execution"], False)
        self.assertEqual([(row["path"], row["state"]) for row in result["selected_files"]], [
            ("a.py", "reviewed_replacement"), ("b.txt", "reviewed_replacement"), ("other.txt", "selected_baseline"),
        ])
        for row in result["selected_files"]:
            exact = before["workspace/" + row["path"]][1]
            self.assertEqual(row["sha256"], built["file_sha256"][row["path"]])
            self.assertEqual(len(exact), row["bytes"])
            self.assertNotIn("candidate", row)
        self.assertNotIn("UNSELECTED PRIVATE TEXT", str(result))
        self.assertNotIn("value = 4", str(result))
        self.assertNotIn(str(self.root), str(result))
        self.assertEqual({str(p.relative_to(target)): (p.stat().st_mtime_ns, p.read_bytes())
                          for p in target.rglob("*") if p.is_file()}, before)
        self.assertEqual((self.receiver / ".git/index").read_bytes(), index)
        self.assertEqual(git(self.receiver, "rev-parse", "HEAD").strip().decode(), self.head)

    async def test_candidate_check_refuses_drift_and_untrusted_layout_without_partial_output(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        expected = info["bundle_sha256"]
        target = self.root / "candidate-check"
        await materialize(self.peer, self.artifact, target, expected)
        candidate = target / "workspace/a.py"
        original = candidate.read_bytes()
        candidate.write_bytes(b"tampered")
        args = [sys.executable, "-m", "xenteck.checkout", "--source", str(self.receiver),
                "--destination", str(target), "check-candidate", str(self.artifact), "--expect", expected]
        refused = subprocess.run(args, capture_output=True, timeout=15)
        self.assertEqual(refused.returncode, 2)
        self.assertEqual(refused.stdout, b"")
        self.assertIn(b"bytes differ", refused.stderr)
        candidate.write_bytes(original)
        candidate.chmod(0o700)
        with self.assertRaisesRegex(RepositoryError, "nonprivate or nonregular"):
            await check_candidate(self.peer, self.artifact, target, expected)
        candidate.chmod(0o600)
        candidate.unlink()
        with self.assertRaisesRegex(RepositoryError, "missing"):
            await check_candidate(self.peer, self.artifact, target, expected)
        candidate.symlink_to(self.receiver / "a.py")
        with self.assertRaises(OSError):
            await check_candidate(self.peer, self.artifact, target, expected)
        candidate.unlink()
        candidate.write_bytes(original)
        candidate.chmod(0o600)
        extra = target / "workspace/new.py"
        extra.write_text("unreviewed replacement")
        with self.assertRaisesRegex(RepositoryError, "unapproved file"):
            await check_candidate(self.peer, self.artifact, target, expected)
        extra.unlink()
        (target / ".building").mkdir()
        with self.assertRaisesRegex(RepositoryError, "candidate layout"):
            await check_candidate(self.peer, self.artifact, target, expected)

    async def test_candidate_check_reconstructs_manifest_and_refuses_stale_source_or_review(self):
        await self.edit()
        info = await export_bundle(self.repo, self.copy, self.artifact)
        expected = info["bundle_sha256"]
        target = self.root / "candidate-check"
        await materialize(self.peer, self.artifact, target, expected)
        manifest = target / "candidate.json"
        raw = manifest.read_bytes()
        forged = json.loads(raw)
        forged["file_sha256"]["a.py"] = "0" * 64
        manifest.write_text(json.dumps(forged))
        with self.assertRaisesRegex(RepositoryError, "manifest does not match"):
            await check_candidate(self.peer, self.artifact, target, expected)
        manifest.write_bytes(raw)
        with self.assertRaisesRegex(RepositoryError, "fingerprint"):
            await check_candidate(self.peer, self.artifact, target, "0" * 64)
        (self.receiver / "other.txt").write_text("selected source changed")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await check_candidate(self.peer, self.artifact, target, expected)


    async def composition_inputs(self, *, conflict=False):
        await self.edit()
        primary = (await export_bundle(self.repo, self.copy, self.artifact))["bundle_sha256"]
        original = self.root / "materialized"
        await materialize(self.peer, self.artifact, original, primary)
        anchor = (await check_candidate(self.peer, self.artifact, original, primary))["candidate_anchor"]
        other = self.root / "second-task"
        await prepare(self.repo, other, self.head, ["a.py", "other.txt"])
        selected = "a.py" if conflict else "other.txt"
        (other / "workspace" / selected).write_bytes(b"second replacement\n")
        additional = self.root / "additional.json"
        secondary = (await export_bundle(self.repo, other, additional))["bundle_sha256"]
        return original, primary, additional, secondary, anchor

    async def test_compose_disjoint_reviews_then_verify_and_materialize_in_independent_processes(self):
        first, primary, extra, secondary, anchor = await self.composition_inputs()
        combined = self.root / "combined.json"
        index = (self.receiver / ".git/index").read_bytes()
        original_copy = sorted((str(path.relative_to(first)), path.read_bytes(), path.stat().st_ino)
                               for path in first.rglob("*") if path.is_file())
        first_review, second_review = self.artifact.read_bytes(), extra.read_bytes()
        result = self.cli(self.receiver, "--destination", str(combined), "compose-reviews", str(self.artifact),
                          "--expect", primary, "--candidate", str(first), "--candidate-anchor", anchor,
                          "--additional", str(extra), "--additional-sha256", secondary)
        self.assertEqual(result["changed_paths"], ["a.py", "b.txt", "other.txt"])
        self.assertFalse(result["authorizes_execution"])
        self.assertEqual(stat.S_IMODE(combined.stat().st_mode), 0o600)
        checked = self.cli(self.receiver, "verify-bundle", str(combined), "--expect", result["bundle_sha256"])
        self.assertEqual(checked["review"]["baseline"], {name: sha256(data).hexdigest()
                                                             for name, data in self.baselines.items()})
        final = self.root / "combined-candidate"
        built = self.cli(self.receiver, "--destination", str(final), "materialize", str(combined),
                         "--approve", result["bundle_sha256"])
        self.assertEqual(built["changed_paths"], result["changed_paths"])
        self.assertEqual((final / "workspace/a.py").read_bytes(), b"value = 4\r\nname = 'candidate'")
        self.assertEqual((final / "workspace/b.txt").read_bytes(), b"after\n" * 3000)
        self.assertEqual((final / "workspace/other.txt").read_bytes(), b"second replacement\n")
        self.assertEqual((self.receiver / ".git/index").read_bytes(), index)
        self.assertEqual(git(self.receiver, "rev-parse", "HEAD").strip().decode(), self.head)
        self.assertEqual({name: (self.receiver / name).read_bytes() for name in self.baselines}, self.baselines)
        self.assertEqual(sorted((str(path.relative_to(first)), path.read_bytes(), path.stat().st_ino)
                                for path in first.rglob("*") if path.is_file()), original_copy)
        self.assertEqual((self.artifact.read_bytes(), extra.read_bytes()), (first_review, second_review))
        print("Independent Git checkout commands composed and materialized three reviewed files without changing either input")

    async def test_compose_rejects_overlapping_replacements_and_existing_output(self):
        first, primary, extra, secondary, anchor = await self.composition_inputs(conflict=True)
        target = self.root / "combined.json"
        with self.assertRaisesRegex(RepositoryError, "same path"):
            await compose_reviews(self.peer, first, self.artifact, primary, extra, secondary, anchor, target)
        self.assertFalse(target.exists())
        target.write_text("existing")
        with self.assertRaisesRegex(ValueError, "must be new"):
            await compose_reviews(self.peer, first, self.artifact, primary, extra, secondary, anchor, target)
        self.assertEqual(target.read_text(), "existing")

    async def test_compose_checks_tampering_bytes_permissions_and_original_anchor(self):
        first, primary, extra, secondary, anchor = await self.composition_inputs()
        target = self.root / "combined.json"
        args = (self.peer, first, self.artifact, primary, extra, secondary, anchor, target)
        extra.chmod(0o644)
        with self.assertRaisesRegex(RepositoryError, "private operator-owned"):
            await compose_reviews(*args)
        extra.chmod(0o600)
        changed = first / "workspace/a.py"
        exact = changed.read_bytes()
        changed.write_bytes(b"changed materialization")
        with self.assertRaisesRegex(RepositoryError, "bytes differ"):
            await compose_reviews(*args)
        changed.write_bytes(exact)
        (self.receiver / "other.txt").write_bytes(b"unsaved source work")
        with self.assertRaisesRegex(RepositoryError, "stale"):
            await compose_reviews(*args)
        (self.receiver / "other.txt").write_bytes(self.baselines["other.txt"])
        first.rename(self.root / "old-materialized")
        shutil.copytree(self.root / "old-materialized", first)
        with self.assertRaisesRegex(RepositoryError, "anchor changed"):
            await compose_reviews(*args)
        self.assertFalse(target.exists())

    async def test_compose_publication_failure_leaves_no_partial_then_retries(self):
        first, primary, extra, secondary, anchor = await self.composition_inputs()
        target = self.root / "combined.json"
        args = (self.peer, first, self.artifact, primary, extra, secondary, anchor, target)
        saved_link = os.link

        def fail_composed(src, dst, **kwargs):
            if Path(dst) == target:
                raise OSError("synthetic publish failure")
            return saved_link(src, dst, **kwargs)

        with patch("xenteck.private_artifact.os.link", side_effect=fail_composed):
            with self.assertRaisesRegex(OSError, "synthetic publish failure"):
                await compose_reviews(*args)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob(".xenteck-artifact-*")), [])
        result = await compose_reviews(*args)
        self.assertEqual(result["bundle_sha256"], sha256(target.read_bytes()).hexdigest())
