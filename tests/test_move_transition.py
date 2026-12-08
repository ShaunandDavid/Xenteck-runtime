"""Operator move/reversal using real file bytes and independent CLI processes."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from xenteck.move_candidate import stage_move
from xenteck.move_preview import preview_move
from xenteck.move_transition import _rename_no_replace, transition
from xenteck.workspace import Workspace


class CandidateTransition(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        (self.project / "old").mkdir()
        (self.project / "src" / "lib").mkdir(parents=True)
        self.origin_file = self.project / "old/a.bin"
        self.data = b"private payload\x00\xff"
        self.origin_file.write_bytes(self.data)
        self.origin_file.chmod(0o700)
        self.origin = Workspace(self.project)
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.candidate = self.private / "candidate"
        self.tree = self.candidate / "workspace"
        self.old = self.tree / "old/a.bin"
        self.new = self.tree / "src/lib/b.bin"
        self.selection = ("old/a.bin", "src/lib/b.bin")
        self.preview = preview_move(self.origin, *self.selection)["preview_sha256"]

    def cli(self, *args, project=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace",
                               str(project or self.project), *map(str, args)],
                              capture_output=True, timeout=8, text=True)

    def result(self, cli):
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertNotIn("private payload", cli.stdout)
        return json.loads(cli.stdout)

    def prepare(self, target=None, before=True):
        return stage_move(self.origin, *self.selection, self.preview, target or self.candidate, before=before)

    def handling(self, direction="forward", expect=None, **opts):
        args = ("move-candidate", opts.pop("candidate", self.candidate), direction)
        return self.cli(*args, *(("--expect", expect) if expect else ()), **opts)

    def rows(self):
        return {p.relative_to(self.tree).as_posix(): (sha256(p.read_bytes()).hexdigest(), p.stat().st_mode & 0o777)
                for p in self.tree.rglob("*") if p.is_file()}

    def assert_origin_unchanged(self):
        self.assertEqual(self.origin_file.read_bytes(), self.data)
        self.assertEqual(self.origin_file.stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.project / self.selection[1]).exists())

    def test_actual_cross_process_move_reverse_and_no_replay(self):
        self.result(self.cli("move-stage", *self.selection, "--expect", self.preview, "--output",
                             self.candidate, "--before"))
        (self.tree / "unrelated").write_bytes(b"unchanged")
        before = self.rows()
        inode = self.old.stat().st_ino
        read = self.result(self.handling())
        self.assertEqual(read["mode"], "0600")
        self.assertFalse(read["candidate_mutated"])
        self.assertEqual(before, self.rows())
        result = self.result(self.handling(expect=read["review_sha256"]))
        self.assertTrue(result["candidate_mutated"])
        self.assertFalse(result["original_workspace_mutated"])
        self.assertEqual(self.new.stat().st_ino, inode)
        self.assertEqual(self.new.read_bytes(), self.data)
        self.assertFalse(self.old.exists())
        self.assertEqual(set(self.rows()), {self.selection[1], "unrelated"})
        backwards = self.result(self.handling("reverse"))
        self.assertNotEqual(read["review_sha256"], backwards["review_sha256"])
        self.result(self.handling("reverse", backwards["review_sha256"]))
        self.assertEqual(before, self.rows())
        self.assertEqual(self.old.stat().st_ino, inode)
        self.assertEqual(self.handling(expect=read["review_sha256"]).returncode, 2)
        self.assert_origin_unchanged()

    def test_stale_changed_and_untrusted_candidates_are_refused(self):
        self.prepare()
        read = self.result(self.handling())
        pin = read["review_sha256"]
        self.new.write_bytes(b"someone else's file")
        self.assertEqual(self.handling(expect=pin).returncode, 2)
        self.assertEqual(self.new.read_bytes(), b"someone else's file")
        self.new.unlink()
        self.old.write_bytes(b"new data")
        self.assertEqual(self.handling().returncode, 2)
        self.old.write_bytes(self.data)
        self.old.chmod(0o700)
        self.assertEqual(self.handling().returncode, 2)
        self.old.chmod(0o600)
        self.assertEqual(self.handling(expect=pin).returncode, 2)
        other = self.root / "other"
        other.mkdir()
        self.assertEqual(self.handling(project=other).returncode, 2)
        empty = self.private / "old-contract"
        self.prepare(empty, before=False)
        self.assertEqual(self.handling(candidate=empty).returncode, 2)
        self.assert_origin_unchanged()

    def test_links_replaced_file_and_cross_candidate_pin_are_not_followed(self):
        self.prepare()
        first = self.result(self.handling())["review_sha256"]
        another = self.private / "another"
        self.prepare(another)
        self.assertEqual(self.handling(candidate=another, expect=first).returncode, 2)
        self.new.symlink_to(self.origin_file)
        self.assertEqual(self.handling().returncode, 2)
        self.assertTrue(self.new.is_symlink())
        self.new.unlink()
        alias = self.new.with_name("alias")
        alias.hardlink_to(self.old)
        self.assertEqual(self.handling().returncode, 2)
        alias.unlink()
        self.old.unlink()
        self.old.symlink_to(self.origin_file)
        self.assertEqual(self.handling().returncode, 2)
        self.old.unlink()
        self.old.write_bytes(self.data)
        self.old.chmod(0o600)
        self.assertEqual(self.handling(expect=first).returncode, 2)
        leaf_parent = self.new.parent
        leaf_parent.rmdir()
        leaf_parent.symlink_to(self.project / "src/lib", target_is_directory=True)
        self.assertEqual(self.handling().returncode, 2)
        self.assert_origin_unchanged()

    def test_two_clients_can_only_consume_the_current_transition_once(self):
        self.prepare()
        pin = self.result(self.handling())["review_sha256"]
        command = [sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.project),
                   "move-candidate", str(self.candidate), "forward", "--expect", pin]
        with (subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first,
              subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as second):
            observed = [client.communicate(timeout=8) for client in (first, second)]
        self.assertEqual(sorted([first.returncode, second.returncode]), [0, 2])
        self.assertEqual(sum(bool(out) for out, _ in observed), 1)
        self.assertFalse(self.old.exists())
        self.assertEqual(self.new.read_bytes(), self.data)
        self.assert_origin_unchanged()

    def test_kernel_refuses_a_destination_inserted_after_the_review(self):
        self.prepare()
        pin = transition(self.origin, self.candidate, "forward")["review_sha256"]

        def race(old_fd, old, new_fd, new):
            handle = os.open(new, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=new_fd)
            with os.fdopen(handle, "wb") as stream:
                stream.write(b"concurrent file")
            _rename_no_replace(old_fd, old, new_fd, new)

        with patch("xenteck.move_transition._rename_no_replace", side_effect=race):
            with self.assertRaisesRegex(ValueError, "appeared"):
                transition(self.origin, self.candidate, "forward", pin)
        self.assertEqual(self.old.read_bytes(), self.data)
        self.assertEqual(self.new.read_bytes(), b"concurrent file")
        self.assert_origin_unchanged()

    def test_reopens_after_sync_fault_and_reconciles_without_automatic_rollback(self):
        self.prepare()
        pin = transition(self.origin, self.candidate, "forward")["review_sha256"]
        with patch("xenteck.move_transition.os.fsync", side_effect=OSError("synthetic sync fault")):
            with self.assertRaisesRegex(ValueError, "rename occurred"):
                transition(self.origin, self.candidate, "forward", pin)
        self.assertFalse(self.old.exists())
        self.assertEqual(self.new.read_bytes(), self.data)
        reverse = self.result(self.handling("reverse"))["review_sha256"]
        self.result(self.handling("reverse", reverse))
        self.assertEqual(self.old.read_bytes(), self.data)
        self.assertFalse(self.new.exists())
        self.assert_origin_unchanged()
