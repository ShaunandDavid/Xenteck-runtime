"""Local build-boundary checks; actual Node execution is required in Docker CI."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from scripts import node_staged_execution as fixture
from scripts import node_staging_rehearsal as staging
from xenteck.node_candidate import _stage
from xenteck.node_tests import snapshot
from xenteck.workspace import Workspace


class StagedNodeExecution(IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    async def test_exact_staged_contexts_change_only_the_imported_sibling(self):
        contexts = await fixture._prepare(self.root)
        good, good_evidence = contexts["baseline"]
        bad, bad_evidence = contexts["regression"]
        hashes, altered = good_evidence["inputs"], bad_evidence["inputs"]
        path = "staged/" + staging._SOURCE
        self.assertEqual({p for p in hashes if hashes[p] != altered[p]}, {path})
        self.assertNotEqual(good_evidence["archive_sha256"], bad_evidence["archive_sha256"])
        self.assertEqual((good / path).read_bytes(), staging._BYTES[staging._SOURCE])
        self.assertEqual((bad / path).read_bytes(), fixture._REGRESSION)
        self.assertEqual((good / "staged" / staging._TEST).read_bytes(), staging._BYTES[staging._TEST])
        self.assertIn(b"require('./staged/test/order.test.mjs')", (good / "suite.cjs").read_bytes())
        self.assertFalse((self.root / "private" / "stale.zip").exists())
        self.assertEqual(sorted(hashes), ["Dockerfile", "runner.cjs", "staged/src/order.mjs",
                                          "staged/test/order.test.mjs", "suite.cjs"])
        fixture._verify_context(good, hashes)
        fixture._verify_context(bad, altered)

    async def test_no_backend_call_if_closed_build_context_is_altered_or_linked(self):
        good, evidence = (await fixture._prepare(self.root))["baseline"]
        target = good / "staged" / staging._SOURCE
        before = target.read_bytes()
        with patch.object(fixture.worker, "local_docker") as docker:
            target.write_bytes(b"rewritten\n")
            with self.assertRaisesRegex(ValueError, "context bytes changed"):
                fixture._build_and_run(self.root, good, evidence["inputs"], "synthetic", "baseline")
            target.unlink()
            witness = self.root / "witness"
            witness.write_bytes(before)
            target.symlink_to(witness)
            with self.assertRaisesRegex(ValueError, "unexpected metadata"):
                fixture._build_and_run(self.root, good, evidence["inputs"], "synthetic", "baseline")
            docker.assert_not_called()

    async def test_rejects_archive_from_a_different_fixed_case_before_build_context(self):
        work, private = self.root / "workspace", self.root / "private"
        work.mkdir()
        private.mkdir(mode=0o700)
        for name, data in fixture._fixed_modules("regression").items():
            target = work / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
        selection = Workspace(work), [staging._SOURCE], [staging._TEST]
        preview = await snapshot(*selection)
        candidate = private / "candidate.zip"
        stage = await _stage(*selection, preview["snapshot_sha256"], candidate)
        new = self.root / "should-not-create"
        with self.assertRaisesRegex(ValueError, "not the fixed committed staged Node case"):
            fixture._build_context(new, candidate, preview, stage["archive_sha256"], "baseline")
        with self.assertRaisesRegex(ValueError, "archive hash changed"):
            fixture._build_context(new, candidate, preview, sha256(b"wrong").hexdigest(), "regression")
        self.assertFalse(new.exists())

    def test_entrypoint_rejects_project_arguments_and_missing_backend(self):
        command = [sys.executable, "-m", "scripts.node_staged_execution"]
        rejected = subprocess.run(command + ["--workspace", str(self.root)], capture_output=True, timeout=10)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, b"")
        with (patch.object(fixture.worker, "socket_identity", side_effect=OSError),
              patch.object(fixture.worker, "local_docker") as docker,
              self.assertRaises(SystemExit) as stopped):
            fixture.main([])
        self.assertEqual(stopped.exception.code, 2)
        docker.assert_not_called()
