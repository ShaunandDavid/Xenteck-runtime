"""Read-only operator approval preview, never a file operation."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from xenteck.move_preview import preview_move
from xenteck.workspace import Workspace


class MovePreview(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        self.dest = self.work / "dest"
        self.dest.mkdir()
        self.src = self.work / "_draft.bin"
        self.content = b"fixture private bytes\x00\xff\n"
        self.src.write_bytes(self.content)
        self.ws = Workspace(self.work)

    def cli(self, *args, work=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source",
                               "--workspace", str(work or self.work), "move-preview", *args],
                              capture_output=True, timeout=8)

    def test_exact_binary_review_and_recheck_do_not_move_or_show_source(self):
        inputs = (self.src.name, "dest/saved.bin")
        start = self.cli(*inputs)
        self.assertEqual(start.returncode, 0, start.stderr)
        metadata = json.loads(start.stdout)
        self.assertEqual(metadata["status"], "move_preview")
        self.assertEqual(metadata["source_sha256"], sha256(self.content).hexdigest())
        self.assertEqual(metadata["source_bytes"], len(self.content))
        self.assertTrue(metadata["destination_absent"])
        self.assertFalse(metadata["workspace_mutated"])
        self.assertEqual(metadata["authorization"], "not_granted")
        self.assertNotIn(b"fixture private", start.stdout)
        self.assertNotIn(str(self.work).encode(), start.stdout)
        again = self.cli(*inputs, "--expect", metadata["preview_sha256"])
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(json.loads(again.stdout), metadata | {"status": "move_preview_verified"})
        self.assertEqual(self.src.read_bytes(), self.content)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_changed_source_metadata_parent_and_workspace_are_stale(self):
        def observed():
            return preview_move(self.ws, self.src.name, "dest/saved.bin")["preview_sha256"]

        pin = observed()
        self.src.write_bytes(b"changed same file")
        with self.assertRaisesRegex(ValueError, "preview changed"):
            preview_move(self.ws, self.src.name, "dest/saved.bin", pin)
        pin = observed()
        self.src.chmod(0o644 if stat.S_IMODE(self.src.stat().st_mode) == 0o600 else 0o600)
        with self.assertRaisesRegex(ValueError, "preview changed"):
            preview_move(self.ws, self.src.name, "dest/saved.bin", pin)
        pin = observed()
        self.dest.rename(self.work / "old-dest")
        self.dest.mkdir()
        with self.assertRaisesRegex(ValueError, "preview changed"):
            preview_move(self.ws, self.src.name, "dest/saved.bin", pin)
        other = self.root / "other"
        other.mkdir()
        (other / self.src.name).write_bytes(self.src.read_bytes())
        (other / "dest").mkdir()
        with self.assertRaisesRegex(ValueError, "preview changed"):
            preview_move(Workspace(other), self.src.name, "dest/saved.bin", observed())

    def test_refuses_occupied_dangling_hardlinked_and_redirected_paths(self):
        target = self.dest / "existing"
        target.write_bytes(b"don't overwrite")
        for name in ("dest", "dest/existing"):
            with self.assertRaisesRegex(ValueError, "already exists"):
                preview_move(self.ws, self.src.name, name)
        self.assertEqual(target.read_bytes(), b"don't overwrite")
        target.unlink()
        target.symlink_to(self.root / "does-not-exist")
        with self.assertRaisesRegex(ValueError, "already exists"):
            preview_move(self.ws, self.src.name, "dest/existing")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "witness").write_bytes(b"unchanged")
        (self.work / "redirect").symlink_to(outside, target_is_directory=True)
        link = self.work / "linked.bin"
        link.symlink_to(outside / "witness")
        with self.assertRaisesRegex(ValueError, "linked"):
            preview_move(self.ws, link.name, "dest/other")
        link.unlink()
        os.link(outside / "witness", link)
        with self.assertRaisesRegex(ValueError, "single-link"):
            preview_move(self.ws, link.name, "dest/other")
        self.assertEqual(self.cli(self.src.name, "redirect/new").returncode, 2)
        fifo = self.work / "pipe"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(ValueError, "regular file"):
            preview_move(self.ws, fifo.name, "dest/new")
        linked_parent = self.root / "linked-parent"
        linked_parent.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "linked parents"):
            preview_move(Workspace(linked_parent / "work"), self.src.name, "dest/new")
        self.assertEqual((outside / "witness").read_bytes(), b"unchanged")
        self.assertFalse((outside / "new").exists())

    def test_invalid_or_protected_selection_is_never_an_authorization(self):
        for path in ("../escape", ".git/config", ".env", "AGENTS.md", "AGENTS.md/other", "dest//x",
                     str(self.root / "absolute"), self.src.name.upper(), "build/new", "missing/new"):
            with self.subTest(path=path):
                result = self.cli(self.src.name, path)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
        self.assertEqual(self.cli(self.src.name, "dest/test", "--expect", "broken").returncode, 2)
        with self.assertRaisesRegex(ValueError, "protected"):
            preview_move(Workspace(self.work, readonly_prefixes=("dest",)), self.src.name, "dest/new")
        self.src.write_bytes(b"x" * 65_537)
        self.assertEqual(self.cli(self.src.name, "dest/test").returncode, 2)
        self.assertEqual(list(self.dest.iterdir()), [])
        # A preview authorizes nothing: the source stays put. The seat's own file.move (run plan
        # v7 B4) is a separate tool with file.write's scope and risk, never granted by a preview.
        self.assertTrue(self.src.is_file())
        move = {spec.name: spec for spec in self.ws.specs()}["file.move"]
        self.assertEqual((move.scope, move.risk), ("files:write", "ask"))
