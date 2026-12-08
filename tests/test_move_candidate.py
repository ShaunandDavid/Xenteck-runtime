"""Stage only the reviewed destination bytes, outside any original workspace."""
import json
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from xenteck.move_candidate import stage_move
from xenteck.move_preview import preview_move
from xenteck.workspace import Workspace


class MoveCandidate(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "lib").mkdir()
        (self.source / "witness").write_bytes(b"untouched")
        self.payload = b"private sample\x00\xc3\xa9"
        self.original = self.source / "old.bin"
        self.original.write_bytes(self.payload)
        self.original.chmod(0o700)
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.ws = Workspace(self.source)
        self.target = self.private / "candidate-001"
        self.pin = preview_move(self.ws, "old.bin", "lib/new.bin")["preview_sha256"]

    def stage(self, *, out=None, expected=None):
        return stage_move(self.ws, "old.bin", "lib/new.bin", expected if expected is not None else self.pin,
                          self.target if out is None else out)

    def test_cli_stages_exact_bytes_only_and_keeps_both_original_paths(self):
        command = [sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.source), "move-stage",
                   "old.bin", "lib/new.bin", "--expect", self.pin, "--output", str(self.target)]
        result = subprocess.run(command, capture_output=True, timeout=8)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"private sample", result.stdout)
        staged = json.loads(result.stdout)
        self.assertEqual((staged["status"], staged["operation_applied"], staged["authorization"]),
                         ("move_candidate_staged", False, "not_granted"))
        self.assertFalse(staged["workspace_mutated"])
        saved = json.loads((self.target / "candidate.json").read_bytes())
        self.assertEqual(saved, {k: v for k, v in staged.items() if k != "workspace"})
        candidate = self.target / "workspace"
        self.assertEqual(sorted(p.relative_to(candidate).as_posix() for p in candidate.rglob("*")),
                         ["lib", "lib/new.bin"])
        leaf = candidate / "lib/new.bin"
        self.assertEqual(leaf.read_bytes(), self.payload)
        for path, mode in ((self.target, 0o700), (candidate, 0o700), (leaf, 0o600),
                           (self.target / "candidate.json", 0o600)):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)
        self.assertEqual(self.original.read_bytes(), self.payload)
        self.assertEqual(stat.S_IMODE(self.original.stat().st_mode), 0o700)
        self.assertFalse((self.source / "lib/new.bin").exists())
        self.assertEqual((self.source / "witness").read_bytes(), b"untouched")
        self.assertEqual(subprocess.run(command, capture_output=True, timeout=8).returncode, 2)
        self.assertEqual(leaf.read_bytes(), self.payload)

    def test_refuses_wrong_pin_changed_files_protected_and_linked_outputs(self):
        for pin in ("0" * 64, "wrong"):
            with self.assertRaisesRegex(ValueError, "review|changed"):
                self.stage(expected=pin)
        link = self.root / "link"
        link.symlink_to(self.private, target_is_directory=True)
        final_link = self.private / "bad"
        final_link.symlink_to(self.root / "missing")
        public = self.root / "public"
        public.mkdir(mode=0o755)
        public.chmod(0o755)
        for path in (link / "new", final_link, public / "new", self.source / "new", self.root / "new"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.stage(out=path)
        self.original.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "preview changed"):
            self.stage()
        self.assertFalse(self.target.exists())

    def test_refuses_workspace_links_and_cleans_partial_candidate_on_drift(self):
        original_preview = preview_move

        def recheck(*args):
            (self.source / "lib/new.bin").write_bytes(b"unreviewed")
            return original_preview(*args)

        with patch("xenteck.move_candidate.preview_move", side_effect=recheck):
            with self.assertRaisesRegex(ValueError, "already exists"):
                self.stage()
        self.assertFalse(self.target.exists())
        self.assertEqual((self.source / "lib/new.bin").read_bytes(), b"unreviewed")
        (self.source / "lib/new.bin").unlink()
        self.original.unlink()
        self.original.symlink_to(self.source / "witness")
        with self.assertRaisesRegex(ValueError, "linked"):
            self.stage()
        self.assertFalse(self.target.exists())
        self.assertTrue(self.original.is_symlink())
        self.assertEqual((self.source / "witness").read_bytes(), b"untouched")

    def test_does_not_remove_replacement_candidate_root_on_failure(self):
        def replace_with_unrelated_directory(*args):
            self.target.rename(self.private / "original-reservation")
            self.target.mkdir(mode=0o700)
            (self.target / "unrelated.txt").write_bytes(b"not ours")
            return preview_move(*args)

        with patch("xenteck.move_candidate.preview_move", side_effect=replace_with_unrelated_directory):
            with self.assertRaisesRegex(ValueError, "candidate location changed"):
                self.stage()
        self.assertEqual((self.target / "unrelated.txt").read_bytes(), b"not ours")
        self.assertFalse((self.target / "workspace").exists())
