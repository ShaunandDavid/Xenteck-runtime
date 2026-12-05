"""Check independent stage bytes and negative boundaries using disposable fixtures."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from zipfile import ZipFile

from xenteck.node_candidate import _metadata, _pack, _stage, _verify_archive
from xenteck.node_tests import SnapshotMismatch, snapshot
from xenteck.workspace import Workspace


class NodeStaging(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        self.private = self.root / "private"
        self.private.mkdir(mode=0o700)
        self.source = self.work / "order.mjs"
        self.source.write_bytes(b"export const amount = 60;\r\n")
        self.test = self.work / "order.test.mjs"
        self.test.write_bytes(b"import { amount } from './order.mjs';\n")
        self.ws = Workspace(self.work)
        self.select = (self.ws, [self.source.name], [self.test.name])

    async def test_publishes_the_one_captured_set_not_a_second_source_read(self):
        report = await snapshot(*self.select)
        pin = report["snapshot_sha256"]
        before = self.source.read_bytes()
        calls = []
        read = self.ws.read

        async def capture(path):
            data = await read(path)
            calls.append(path)
            if path == self.source.name:
                self.source.write_bytes(b"export const amount = 61;\r\n")
            return data

        target = self.private / "candidate.zip"
        with patch.object(self.ws, "read", side_effect=capture):
            outcome = await _stage(*self.select, pin, target)
        self.assertEqual(calls, ["order.mjs", "order.test.mjs"])
        self.assertEqual(outcome["archive_sha256"], sha256(target.read_bytes()).hexdigest())
        self.assertEqual(outcome["archive_sha256"], _verify_archive(target, report))
        self.assertIs(outcome["execution_enabled"], False)
        with ZipFile(target) as z:
            self.assertEqual(z.namelist(), ["selection.json", "order.mjs", "order.test.mjs"])
            self.assertEqual(z.read("order.mjs"), before)
            self.assertEqual(z.read("order.test.mjs"), self.test.read_bytes())
            self.assertEqual(json.loads(z.read("selection.json")), report)
        self.assertNotEqual(self.source.read_bytes(), before)

    async def test_stale_and_moved_selection_do_not_create_a_candidate(self):
        pin = (await snapshot(*self.select))["snapshot_sha256"]
        moved = self.root / "moved"
        moved.mkdir()
        (moved / self.source.name).write_bytes(self.source.read_bytes())
        (moved / self.test.name).write_bytes(self.test.read_bytes())
        with self.assertRaises(SnapshotMismatch):
            await _stage(Workspace(moved), [self.source.name], [self.test.name], pin, self.private / "moved.zip")
        self.source.write_bytes(b"export const amount = 0;\n")
        with self.assertRaises(SnapshotMismatch):
            await _stage(*self.select, pin, self.private / "stale.zip")
        self.assertEqual(list(self.private.iterdir()), [])

    async def test_no_overwrite_and_no_redirected_or_nested_candidates(self):
        pin = (await snapshot(*self.select))["snapshot_sha256"]
        witness = self.private / "witness.zip"
        witness.write_bytes(b"untouched")
        link = self.private / "linked.zip"
        link.symlink_to(witness)
        redirected = self.root / "redirection"
        redirected.symlink_to(self.private, target_is_directory=True)
        for target, kind in (
            (witness, FileExistsError), (link, FileExistsError),
            (redirected / "candidate.zip", ValueError), (self.work / "candidate.zip", ValueError),
        ):
            with self.subTest(target=target.name), self.assertRaises(kind):
                await _stage(*self.select, pin, target)
        self.assertEqual(witness.read_bytes(), b"untouched")
        self.assertTrue(link.is_symlink())
        self.assertFalse((self.private / "candidate.zip").exists())
        self.assertFalse((self.work / "candidate.zip").exists())

    async def test_independent_verification_rejects_extra_changed_and_linked_archives(self):
        report = await snapshot(*self.select)
        entries = {"selection.json": _metadata(report),
                   "order.mjs": self.source.read_bytes(), "order.test.mjs": self.test.read_bytes()}
        target = self.private / "bad.zip"
        for extra in ({"extra.mjs": b""}, {"../outside.mjs": b""},
                      {"order.mjs": entries["order.mjs"].replace(b"60", b"99")},
                      {"selection.json": b"x" * len(entries["selection.json"])}):
            with self.subTest(entries=list(extra)):
                target.write_bytes(_pack(entries | extra))
                target.chmod(0o600)
                with self.assertRaises(ValueError):
                    _verify_archive(target, report)
        link = self.private / "linked.zip"
        link.symlink_to(target)
        with self.assertRaises(OSError):
            _verify_archive(link, report)

    def test_real_synthetic_entrypoint_does_not_accept_a_workspace(self):
        command = [sys.executable, "-m", "scripts.node_staging_rehearsal"]
        done = subprocess.run(command, capture_output=True, text=True, timeout=10)
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertIs(result["execution_enabled"], False)
        self.assertEqual(result["file_count"], 2)
        self.assertTrue(result["stale_preview_refused"] and result["staged_independently"])
        deny = subprocess.run(command + ["--workspace", str(self.work)], capture_output=True, text=True, timeout=10)
        self.assertEqual(deny.returncode, 2)
        self.assertEqual(deny.stdout, "")
