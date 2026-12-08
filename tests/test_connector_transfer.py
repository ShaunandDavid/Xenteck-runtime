"""Independent process tests for offline connector review and transfer."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenteck import connector_transfer as transfer

_GUARD = """
import os
import socket
import sys
action = sys.argv[4]
if action in {"export-profile", "review-profile", "import-profile"}:
    environ_type = type(os.environ)
    original = environ_type.__getitem__
    def no_token(self, key):
        prefixes = (b"XENTECK_MCP_",) if isinstance(key, bytes) else ("XENTECK_MCP_",)
        if isinstance(key, (str, bytes)) and key.startswith(prefixes):
            raise RuntimeError("transfer must not resolve a connector credential")
        return original(self, key)
    environ_type.__getitem__ = no_token
def guard(event, args):
    if event == "socket.__new__" and args[1] == socket.AF_UNIX and action == "check":
        return  # asyncio's private self-pipe for the deterministic fixture
    if event.startswith(("socket.", "subprocess.")) or event in {"os.system", "os.posix_spawn", "os.exec"}:
        raise RuntimeError("connector transfer must not use network or subprocesses")
sys.addaudithook(guard)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
_TOKEN = "private-token-" + "x" * 48


@unittest.skipUnless(hasattr(os, "O_PATH"), "requires Linux descriptor paths")
class ConnectorTransfer(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.source = self.root / "source"
        self.dest = self.root / "destination"
        self.bundle = self.root / "manuals.xtconnector.json"

    def cli(self, store, *args, success=True):
        result = subprocess.run([sys.executable, "-B", "-c", _GUARD, "connectors", "--store", str(store), *map(str, args)],
                                capture_output=True, text=True, timeout=10,
                                env=dict(os.environ, XENTECK_MCP_DOCS_TOKEN=_TOKEN))
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)
        self.assertNotIn(_TOKEN, result.stdout + result.stderr)
        if not success:
            self.assertEqual(result.stdout, "")
            return result.stderr
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def enroll(self, name="manuals"):
        return self.cli(self.source, "enroll", name, "fixture-search")

    def export(self):
        self.enroll()
        return self.cli(self.source, "export-profile", "manuals", self.bundle)["bundle_sha256"]

    def put(self, body):
        self.bundle.write_bytes(body)
        self.bundle.chmod(0o600)

    def test_exact_independent_transfer_redacts_tokens_and_stays_offline(self):
        self.cli(self.source, "enroll", "manuals", "mcp-reference", "http://127.0.0.1:8877/mcp",
                 "--resource", "manual", "--prompt", "checklist", "--credential-env", "XENTECK_MCP_DOCS_TOKEN")
        before = (self.source / "manuals.json").read_bytes()
        report = self.cli(self.source, "export-profile", "manuals", self.bundle)
        self.assertNotIn("configuration", report)
        self.assertEqual(self.bundle.stat().st_mode & 0o777, 0o600)
        payload = self.bundle.read_bytes()
        self.assertNotIn(_TOKEN.encode(), payload)
        digest = sha256(payload).hexdigest()
        self.assertEqual(report["bundle_sha256"], digest)
        self.assertFalse(report["contacted"])
        self.assertFalse(report["authorizes_use"])
        review = self.cli(self.dest, "review-profile", self.bundle)
        self.assertFalse(self.dest.exists())
        self.assertEqual(review["configuration"], json.loads(before))
        self.assertEqual(review["bundle_sha256"], digest)
        installed = self.cli(self.dest, "import-profile", "new-manuals", self.bundle, "--expect", digest)
        self.assertEqual(installed["state"], "imported")
        self.assertFalse(installed["authorizes_use"])
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o700)
        path = self.dest / "new-manuals.json"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(path.read_bytes()), json.loads(before))
        self.assertEqual((self.source / "manuals.json").read_bytes(), before)
        self.assertEqual(self.bundle.read_bytes(), payload)
        print("Independent connector CLI processes transferred an exact reviewed profile without reading tokens or using a network",
              flush=True)

    def test_successful_transferred_fixture_runs_as_existing_local_profile(self):
        digest = self.export()
        self.cli(self.dest, "import-profile", "manuals", self.bundle, "--expect", digest)
        self.assertEqual(self.cli(self.dest, "check", "manuals"),
                         {"name": "manuals", "state": "ready", "contacted": False, "hits": 1})

    def test_wrong_digest_or_unsafe_bundle_creates_no_target_store(self):
        digest = self.export()
        self.bundle.write_bytes(self.bundle.read_bytes() + b" ")
        self.assertIn("does not match", self.cli(self.dest, "import-profile", "manuals", self.bundle,
                                                 "--expect", digest, success=False))
        original = {"format": "xenteck-connector-profile", "version": 1, "source_name": "manuals",
                    "profile": {"version": 1, "kind": "fixture-search"}}
        for data in (
            transfer._raw(original).replace(b'"version":1}', b'"version":1,"version":1}'),
            transfer._raw(original | {"credential": _TOKEN}),
            transfer._raw(original | {"profile": {"version": 1, "kind": "searxng", "origin": "http://192.0.2.1:80"}}),
            transfer._raw(original) + b" ",
        ):
            with self.subTest(size=len(data)):
                self.put(data)
                self.cli(self.dest, "import-profile", "manuals", self.bundle,
                         "--expect", sha256(data).hexdigest(), success=False)
                self.assertFalse(self.dest.exists())

    def test_existing_and_linked_destinations_are_never_replaced(self):
        digest = self.export()
        old = self.bundle.read_bytes()
        self.cli(self.source, "export-profile", "manuals", self.bundle, success=False)
        self.assertEqual(self.bundle.read_bytes(), old)
        self.cli(self.dest, "enroll", "manuals", "fixture-search")
        path = self.dest / "manuals.json"
        before = path.read_bytes()
        self.cli(self.dest, "import-profile", "manuals", self.bundle, "--expect", digest, success=False)
        self.assertEqual(path.read_bytes(), before)
        alias = self.root / "alias"
        alias.symlink_to(self.dest, target_is_directory=True)
        self.cli(alias, "import-profile", "other", self.bundle, "--expect", digest, success=False)
        self.assertFalse((self.dest / "other.json").exists())
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["manuals.json"])

    def test_reads_refuse_links_public_files_and_private_path_replacement(self):
        self.export()
        alias = self.root / "alias.xtconnector.json"
        alias.symlink_to(self.bundle)
        self.cli(self.dest, "review-profile", alias, success=False)
        alias.unlink()
        os.link(self.bundle, alias)
        self.cli(self.dest, "review-profile", alias, success=False)
        alias.unlink()
        self.bundle.chmod(0o644)
        self.cli(self.dest, "review-profile", self.bundle, success=False)
        self.bundle.chmod(0o600)
        old = transfer._validate_bundle

        def swap(*args, **kwargs):
            result = old(*args, **kwargs)
            moved = self.root.with_name(self.root.name + "-moved")
            self.addCleanup(shutil.rmtree, moved)
            self.root.rename(moved)
            self.root.mkdir(mode=0o700)
            return result

        with patch.object(transfer, "_validate_bundle", side_effect=swap), self.assertRaisesRegex(
                ValueError, "directory changed"):
            transfer.review_profile(self.bundle)

    def test_concurrent_import_of_one_name_has_exactly_one_winner(self):
        digest = self.export()

        def install():
            try:
                transfer.import_profile(self.dest, "one", self.bundle, digest)
                return True
            except ValueError as error:
                if "destination already exists" not in str(error):
                    raise
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: install(), range(2)))
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual([p.name for p in self.dest.iterdir()], ["one.json"])
