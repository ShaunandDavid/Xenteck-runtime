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
from xenteck import review_git_bundle as snapshot
from xenteck.checkout import export_bundle, prepare
from xenteck.repository import Repository, RepositoryError
from xenteck.workspace import Workspace


@unittest.skipUnless(GIT, "requires trusted local Git")
class ReviewGitBundle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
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
