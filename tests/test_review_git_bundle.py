import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_repository import GIT, git, initialize
from xenteck import git_bundle_receive as receiver
from xenteck import review_git_bundle as snapshot
from xenteck.checkout import export_bundle, prepare
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace


@unittest.skipUnless(GIT, "requires trusted local Git")
class ReviewGitBundle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.base = {
            "src/rate.txt": "rate=3\n", "tests/case.txt":"expected=3\n",
            "src.md": "selected unchanged\n",
        }
        self.after = self.base | {"src/rate.txt":"rate=4\n","tests/case.txt":"expected=4\n"}
        self.private = "UNSELECTED_SYNTHETIC_SENTINEL"
        for path,text in (self.base | {"ignored.txt":self.private}).items():
            dest = self.source / path
            dest.parent.mkdir(exist_ok=True)
            dest.write_text(text)
        initialize(self.source)
        self.repo = Repository(Workspace(self.source), GIT)
        self.head = git(self.source, "rev-parse", "HEAD").strip().decode()
        self.task = self.root / "task"
        created = await prepare(self.repo, self.task, self.head, list(self.base))
        for path, text in self.after.items():
            (Path(created["workspace"]) / path).write_text(text)
        self.artifact = self.root / "review.json"
        await export_bundle(self.repo, self.task, self.artifact)
        self.pin = hashlib.sha256(self.artifact.read_bytes()).hexdigest()
        self.bundle = self.root / "review.bundle"

    def source_state(self):
        return (git(self.source, "rev-parse", "HEAD"), git(self.source, "show-ref"),
                (self.source/".git/index").read_bytes(),
                {path:(self.source/path).read_bytes() for path in self.base | {"ignored.txt":None}})

    async def export(self, *, pin=None, output=None):
        return await snapshot.export_git_bundle(self.repo,self.artifact,output or self.bundle,pin or self.pin)

    async def test_cli_git_bundle_recovers_exact_selected_before_and_after_in_clean_peer(self):
        before = self.source_state()
        child = subprocess.run(
            [sys.executable,"-m","xenteck.checkout","--source",str(self.source),"--destination",str(self.bundle),
             "--git",GIT,"export-git-bundle",str(self.artifact),"--expect",self.pin],
            capture_output=True,text=True,timeout=15,
            env=os.environ | {"GIT_DIR": str(self.source/".git"), "GIT_CONFIG_COUNT":"1",
                              "GIT_CONFIG_KEY_0":"core.hooksPath", "GIT_CONFIG_VALUE_0": str(self.root/"ambient")})
        self.assertEqual(child.returncode,0,child.stderr)
        report = json.loads(child.stdout)
        self.assertEqual(report["source_commit"],self.head)
        self.assertEqual(report["review_sha256"],self.pin)
        self.assertEqual(report["changed_files"],2)
        self.assertEqual(report["selected_files"],3)
        self.assertFalse(report["promotable_branch"])
        self.assertNotIn("rate=4",child.stdout)
        self.assertEqual(stat.S_IMODE(self.bundle.stat().st_mode),0o600)
        self.assertEqual(report["bundle_sha256"],hashlib.sha256(self.bundle.read_bytes()).hexdigest())
        self.assertEqual(report["bytes"],self.bundle.stat().st_size)
        self.assertNotEqual(report["snapshot_base"],self.head)
        self.assertEqual(self.source_state(),before)
        self.assertEqual(set(item.name for item in self.root.iterdir()),
                         {"source","task","review.json","review.bundle"})

        # Independent Git consumer creates a completely new bare repository.
        dest = self.root / "peer.git"
        git(self.root,"init","--bare",str(dest))
        head = report["snapshot_ref"]
        git(dest,"fetch",str(self.bundle),f"{head}:{head}")
        tip, base = report["snapshot_tip"], report["snapshot_base"]
        self.assertEqual(git(dest,"rev-list","--parents",head).decode().splitlines(),[f"{tip} {base}",base])
        self.assertEqual(git(dest,"diff","--name-only",base,tip).decode().splitlines(),
                         ["src/rate.txt","tests/case.txt"])
        for commit, files in ((base,self.base),(tip,self.after)):
            self.assertEqual(git(dest,"ls-tree","-r","--name-only",commit).decode().splitlines(),sorted(files))
            for path,text in files.items():
                self.assertEqual(git(dest,"show",f"{commit}:{path}"),text.encode())
        self.assertNotIn(self.head.encode(),git(dest,"rev-list","--all"))
        print("Independent Git reopened a private two-commit review bundle with exact selected bytes and unchanged source")

    async def test_wrong_hash_stale_source_and_existing_destination_never_publish(self):
        with self.assertRaisesRegex(RepositoryError,"fingerprint"):
            await self.export(pin="0"*64)
        path = self.source/"src/rate.txt"
        path.write_text("local concurrent content\n")
        with self.assertRaisesRegex(RepositoryError,"stale"):
            await self.export()
        self.assertFalse(self.bundle.exists())
        path.write_text(self.base["src/rate.txt"])
        self.bundle.write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError,"new absolute private"):
            await self.export()
        self.assertEqual(self.bundle.read_bytes(),b"previous")

    async def test_late_source_drift_and_publication_collision_do_not_clobber(self):
        original = snapshot._round_trip
        async def source_changed(*args,**kwargs):
            await original(*args,**kwargs)
            (self.source/"src/rate.txt").write_text("late change\n")
        with patch.object(snapshot,"_round_trip",side_effect=source_changed):
            with self.assertRaisesRegex(RepositoryError,"stale"):
                await self.export()
        self.assertFalse(self.bundle.exists())
        (self.source/"src/rate.txt").write_text(self.base["src/rate.txt"])
        async def competitor(*args,**kwargs):
            await original(*args,**kwargs)
            self.bundle.write_bytes(b"competitor")
        with patch.object(snapshot,"_round_trip",side_effect=competitor):
            with self.assertRaises(FileExistsError):
                await self.export()
        self.assertEqual(self.bundle.read_bytes(),b"competitor")
        self.assertFalse(any(self.root.glob(".xenteck-*")))

    async def test_private_unlinked_destination_and_portable_paths_are_required(self):
        exposed = self.root / "exposed"
        exposed.mkdir(mode=0o755)
        alias = self.root / "alias"
        alias.symlink_to(exposed, target_is_directory=True)
        for dest in (exposed/"review.bundle", alias/"review.bundle", self.source/"inside.bundle",
                     self.root/"other.json",Path("relative.bundle")):
            with self.assertRaises((OSError,ValueError)):
                await self.export(output=dest)
        for labels in ({"src/CON":"1"},{"src/invalid.":"2"},{"src/.GitAttributes":"x"},
                       {"src/café":"1"},{"src/a":"1","Src/b":"2"},{"..":"x"},
                       {"src/a":"binary\0"}):
            with self.assertRaises(RepositoryError):
                snapshot._portable(labels)

    async def test_post_verification_bundle_drift_never_publishes(self):
        original = snapshot._round_trip
        async def drift(*args, **kwargs):
            await original(*args, **kwargs)
            args[1].write_bytes(b"not the verified pack")
        with patch.object(snapshot, "_round_trip", side_effect=drift):
            with self.assertRaisesRegex(RepositoryError, "bytes changed during"):
                await self.export()
        self.assertFalse(self.bundle.exists())

    async def test_repeated_export_preserves_review_commit_identity(self):
        first = await self.export()
        second = await self.export(output=self.root/"again.bundle")
        self.assertEqual(first["snapshot_base"],second["snapshot_base"])
        self.assertEqual(first["snapshot_tip"],second["snapshot_tip"])
        self.assertEqual(first["source_commit"],second["source_commit"])

    def receive_cli(self, report, target, *, approval=None, executable=GIT):
        argv = [sys.executable, "-m", "xenteck.cli", "git-bundle-receive", str(self.bundle),
                "--destination", str(target), "--bundle-sha256", report["bundle_sha256"],
                "--base", report["snapshot_base"], "--tip", report["snapshot_tip"], "--git", executable]
        if approval is not None:
            argv += ["--approve", approval]
        return subprocess.run(argv, capture_output=True, text=True, timeout=25,
                              env=os.environ | {"GIT_DIR": str(self.source / ".git"),
                                                "GIT_CONFIG_COUNT": "1",
                                                "GIT_CONFIG_KEY_0": "core.hooksPath",
                                                "GIT_CONFIG_VALUE_0": str(self.root / "ambient")})

    def assert_receive_refused(self, result, message):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(message, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertFalse(any(self.root.glob(".xenteck-git-receive-*")))

    async def test_receiver_verifies_new_private_bare_git_history_without_original_checkout(self):
        report = await self.export()
        before = self.source_state()
        target = self.root / "disconnected.git"
        hidden = self.root / "offline"
        self.source.rename(hidden)
        try:
            preview = self.receive_cli(report, target, executable="/does-not-exist")
            self.assertEqual(preview.returncode, 0, preview.stderr)
            view = json.loads(preview.stdout)
            self.assertEqual(view["status"], "preview_no_git")
            self.assertFalse(target.exists())
            outcome = self.receive_cli(report, target, approval=view["review_sha256"])
            self.assertEqual(outcome.returncode, 0, outcome.stderr)
            received = json.loads(outcome.stdout)
            self.assertEqual(received["status"], "imported_bare")
            self.assertFalse(received["promotable_branch"])
            self.assertEqual(received["selected_files"], 3)
            self.assertEqual(received["changed_files"], 2)
            self.assertNotIn("rate=4", outcome.stdout)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)
            self.assertEqual(git(target, "rev-parse", "--is-bare-repository"), b"true\n")
            self.assertEqual(git(target, "remote"), b"")
            self.assertFalse((target / "index").exists())
            self.assertFalse((target / "hooks").exists())
            base, tip = report["snapshot_base"], report["snapshot_tip"]
            self.assertEqual(git(target, "rev-list", "--parents", "--all"),
                             f"{tip} {base}\n{base}\n".encode())
            for oid, selected in ((base, self.base), (tip, self.after)):
                self.assertEqual(git(target, "ls-tree", "-r", "--name-only", oid).decode().splitlines(),
                                 sorted(selected))
                for path, value in selected.items():
                    self.assertEqual(git(target, "show", f"{oid}:{path}"), value.encode())
            self.assertNotIn(self.head.encode(), git(target, "rev-list", "--all"))
        finally:
            hidden.rename(self.source)
        self.assertEqual(self.source_state(), before)
        self.assertEqual(hashlib.sha256(self.bundle.read_bytes()).hexdigest(), report["bundle_sha256"])
        print("Real Git received an exact XenTeck bundle into a verified private bare repository without the source",
              flush=True)

    async def test_receiver_refuses_wrong_digest_path_shape_and_stale_destination(self):
        report = await self.export()
        target = self.root / "first.git"
        invalid = report | {"bundle_sha256": "0" * 64}
        self.assert_receive_refused(self.receive_cli(invalid, target), "independently reviewed")
        wrong_tip = report | {"snapshot_tip": "0" * 40}
        self.assert_receive_refused(self.receive_cli(wrong_tip, target), "one exact XenTeck ref")
        view = json.loads(self.receive_cli(report, target).stdout)
        wrong_target = self.root / "elsewhere.git"
        self.assert_receive_refused(self.receive_cli(report, wrong_target, approval=view["review_sha256"],
                                                    executable="/does-not-exist"), "destination review")
        self.assert_receive_refused(self.receive_cli(report, self.source / "inside.git"), "outside existing Git")
        target.mkdir()
        (target / "keep").write_bytes(b"unchanged")
        self.assert_receive_refused(self.receive_cli(report, target, approval=view["review_sha256"]), "already exists")
        self.assertEqual((target / "keep").read_bytes(), b"unchanged")
        self.assertFalse(wrong_target.exists())

    async def test_receiver_checks_real_graph_and_rejects_late_destination_collision(self):
        report = await self.export()
        target = self.root / "disconnected.git"

        async def receive(*, expect=None, base=report["snapshot_base"]):
            return await receiver.receive(self.bundle, target, report["bundle_sha256"], base, report["snapshot_tip"],
                                          expect=expect, git=GIT)

        missing_base = "0" * 40
        bad = await receive(base=missing_base)
        with self.assertRaisesRegex(RepositoryError, "exactly the two"):
            await receive(base=missing_base, expect=bad["review_sha256"])
        view = await receive()
        old = receiver._read_commit

        async def competing(*args, **kwargs):
            result = await old(*args, **kwargs)
            if args[1] == report["snapshot_tip"]:
                target.mkdir()
                (target / "keep").write_bytes(b"other writer")
            return result

        with patch.object(receiver, "_read_commit", side_effect=competing):
            with self.assertRaisesRegex(ValueError, "overwrite"):
                await receive(expect=view["review_sha256"])
        self.assertEqual((target / "keep").read_bytes(), b"other writer")
        self.assertFalse(any(self.root.glob(".xenteck-git-receive-*")))

    async def test_receiver_refuses_nonprivate_symlink_hardlink_and_modified_pack(self):
        report = await self.export()
        target = self.root / "target.git"
        raw = self.bundle.read_bytes()
        rehash = lambda data: report | {"bundle_sha256": hashlib.sha256(data).hexdigest()}
        self.bundle.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.assert_receive_refused(self.receive_cli(rehash(self.bundle.read_bytes()), target), "bounded SHA-1 pack")
        self.bundle.write_bytes(raw)
        original = self.root / "retained.bundle"
        os.link(self.bundle, original)
        self.assert_receive_refused(self.receive_cli(report, target), "private regular")
        self.bundle.unlink()
        self.bundle.symlink_to(original)
        self.assert_receive_refused(self.receive_cli(report, target), "private regular")
        self.bundle.unlink()
        original.rename(self.bundle)
        self.bundle.chmod(0o644)
        self.assert_receive_refused(self.receive_cli(report, target), "private regular")
        self.assertFalse(target.exists())
