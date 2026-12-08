"""Qualify isolated, nonmutating lint on generated source only."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import python_lint as lint
from xenteck.workspace import Workspace


class LintReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "code.py"
        self.workspace = Workspace(self.root)

    def fixture(self, text):
        self.source.write_bytes(text)
        return sha256(text).hexdigest()

    def call(self, digest, path="code.py"):
        return asyncio.run(lint.lint_source(self.workspace, path, digest))

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source",
                               "--workspace", str(self.root), *args],
                              capture_output=True, text=True, timeout=35)

    @staticmethod
    def diagnostic(code="F401", location=None):
        return {"code": code, "filename": lint._FILENAME,
                "location": location or {"row": 2, "column": 4},
                "message": "SENSITIVE source", "fix": {"edits": ["SENSITIVE proposed patch"]}}

    def test_projects_codes_not_source_fixes_and_caps_rows(self):
        payload = json.dumps([self.diagnostic()] * 34).encode()
        d = lint._project(1, payload)
        self.assertEqual(d["state"], "findings")
        self.assertEqual(d["diagnostics"], [{"code": "F401", "line": 2, "column": 4}] * 32)
        self.assertTrue(d["truncated"])
        self.assertNotIn("SENSITIVE", json.dumps(d))
        self.assertEqual(lint._project(1, json.dumps([self.diagnostic("invalid-syntax")]).encode())["state"],
                         "syntax_error")
        self.assertEqual(lint._project(0, b"[]")["state"], "clean")

    def test_refuses_mismatched_exit_unknown_codes_wrong_origin_and_invalid_locations(self):
        cases = [(1, b"[]"), (0, b"{\"refusal\":true}"), (0, b"x" * (lint._OUTPUT + 1)),
                 (1, json.dumps([self.diagnostic("F403")]).encode()),
                 (1, json.dumps([self.diagnostic(location={"row": True, "column": 1})]).encode()),
                 (1, json.dumps([self.diagnostic() | {"filename": "/not-input.py"}]).encode())]
        for code, body in cases:
            with self.subTest(code=code, size=len(body)), self.assertRaisesRegex(ValueError, "invalid"):
                lint._project(code, body)

    def test_stale_source_links_binary_and_oversized_input_never_dispatch(self):
        digest = self.fixture(b"value = 3\n")
        (self.root / "linked.py").symlink_to(self.source)
        (self.root / "large.py").write_bytes(b"x" * (lint._SOURCE + 1))
        (self.root / "binary.py").write_bytes(b"x=3\0")
        with patch.object(lint, "_run", new_callable=AsyncMock) as runner:
            for path, pin in [("code.py", "a" * 64), ("../code.py", digest), ("linked.py", digest),
                              ("large.py", digest), ("binary.py", sha256(b"x=3\0").hexdigest())]:
                with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                    self.call(pin, path)
            runner.assert_not_called()

    def test_rechecks_bytes_after_backend_before_reporting(self):
        digest = self.fixture(b"value = 3\n")

        async def changed(data):
            self.assertEqual(data, b"value = 3\n")
            self.fixture(b"value = 4\n")
            return 0, b"[]", b""

        with patch.object(lint, "_run", side_effect=changed), self.assertRaisesRegex(ValueError, "changed"):
            self.call(digest)

    def test_missing_socket_and_incorrect_image_identity_fail_closed(self):
        digest = self.fixture(b"value = 3\n")
        with patch.object(lint, "socket_identity", side_effect=FileNotFoundError), patch.object(lint, "_exchange") as wire:
            with self.assertRaisesRegex(ValueError, "unavailable"):
                self.call(digest)
            wire.assert_not_called()
        with patch.object(lint, "socket_identity", return_value="a" * 64), patch.object(
                lint, "_inspect", return_value={"Id": "sha256:" + "b" * 64}), patch.object(lint, "_exchange") as wire:
            with self.assertRaisesRegex(ValueError, "exact release"):
                self.call(digest)
            wire.assert_not_called()

    @staticmethod
    def release_descriptor():
        return {"mediaType": lint._MANIFEST_TYPE, "digest": lint.MANIFEST_DIGEST,
                "size": lint._MANIFEST_BYTES}

    def test_image_identity_requires_same_exact_layers_and_registry_in_both_stores(self):
        base = {"Os": "linux", "Architecture": "amd64", "RepoDigests": [lint.IMAGE],
                "RootFS": {"Type": "layers", "Layers": list(lint._ROOT_LAYERS)},
                "Config": {"Entrypoint": ["/ruff"], "WorkingDir": "/io"}}
        self.assertEqual(lint._local_image_id(base | {"Id": lint.IMAGE_ID}), lint.IMAGE_ID)
        desc = self.release_descriptor()
        modern = base | {"Id": lint.MANIFEST_DIGEST, "Descriptor": desc}
        self.assertEqual(lint._local_image_id(modern), lint.MANIFEST_DIGEST)
        for wrong in (
            modern | {"Descriptor": None},
            modern | {"Descriptor": desc | {"size": lint._MANIFEST_BYTES + 1}},
            modern | {"Descriptor": desc | {"mediaType": "application/vnd.oci.image.index.v1+json"}},
            modern | {"Descriptor": desc | {"digest": lint.IMAGE_ID}},
            modern | {"RootFS": {"Type": "layers", "Layers": lint._ROOT_LAYERS[::-1]}},
            modern | {"Architecture": "arm64"}, modern | {"RepoDigests": []},
            base | {"Id": lint.IMAGE_ID, "Descriptor": desc | {"size": 0}},
        ):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "exact release"):
                lint._local_image_id(wrong)

    def test_container_identity_refuses_missing_or_crossed_manifest(self):
        desc = self.release_descriptor()
        self.assertTrue(lint._container_image({"Image": lint.IMAGE_ID}, lint.IMAGE_ID))
        modern = {"Image": lint.MANIFEST_DIGEST, "ImageManifestDescriptor": desc}
        self.assertTrue(lint._container_image(modern, lint.MANIFEST_DIGEST))
        self.assertFalse(lint._container_image(modern, lint.IMAGE_ID))
        self.assertFalse(lint._container_image({"Image": lint.MANIFEST_DIGEST}, lint.MANIFEST_DIGEST))
        self.assertFalse(lint._container_image(
            modern | {"ImageManifestDescriptor": desc | {"digest": lint.IMAGE_ID}},
            lint.MANIFEST_DIGEST))

    def test_create_uses_exact_reference_and_crossed_post_run_identity_is_not_reported(self):
        digest = self.fixture(b"print(1)\n")
        container_id = "1" * 64
        calls = []

        def control(*args, timeout):
            calls.append(args)
            return container_id.encode() if args[0] == "create" else b""

        with patch.object(lint, "socket_identity", return_value="a" * 64), patch.object(
                lint, "_image", return_value=lint.MANIFEST_DIGEST), patch.object(
                lint, "local_docker", side_effect=control), patch.object(
                lint, "_container", side_effect=[
                    {"State": {"Status": "created", "Running": False}}, ValueError("crossed container"),
                ]) as inspect, patch.object(lint, "_exchange", new_callable=AsyncMock, return_value=(0, b"[]", b"")):
            with self.assertRaisesRegex(ValueError, "crossed container"):
                self.call(digest)
        self.assertIn(lint.IMAGE, calls[0])
        self.assertNotIn(lint.IMAGE_ID, calls[0])
        self.assertEqual(calls[0][calls[0].index("--pull") + 1], "never")
        self.assertEqual(calls[-1], ("rm", "--force", calls[0][calls[0].index("--name") + 1]))
        self.assertEqual([row.args[-1] for row in inspect.call_args_list], [lint.MANIFEST_DIGEST] * 2)

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_FIXTURE_BINARY"), "no pinned local Ruff fixture binary")
    def test_real_ruff_for_generated_source_projection_without_docker(self):
        binary = Path(os.environ["XENTECK_RUFF_FIXTURE_BINARY"]).resolve(strict=True)
        self.assertEqual(sha256(binary.read_bytes()).hexdigest(),
                         "8fb6a01bcc4c3e610aeb445642d4dbd928889bb0aee66aad50bbf9606414757d")
        source = b"import os\nprint(absent_name)\n"
        digest = self.fixture(source)

        async def fixture_check(data):
            self.assertEqual(data, source)
            proc = subprocess.run([str(binary), *lint._ARGS], cwd=self.root,
                                  env={"PATH": "/usr/bin:/bin"}, input=data, capture_output=True, timeout=5)
            return proc.returncode, proc.stdout, proc.stderr

        with patch.object(lint, "_run", side_effect=fixture_check):
            result = self.call(digest)
        self.assertEqual(result["diagnostics"], [{"code": "F401", "line": 1, "column": 8},
                                                 {"code": "F821", "line": 2, "column": 7}])
        self.assertEqual(self.source.read_bytes(), source)

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_DOCKER") == "1", "no pinned Docker Ruff fixture")
    def test_actual_docker_checks_clean_failing_and_syntax_without_source_execution(self):
        def containers():
            return lint.local_docker("ps", "-a", "--filter", "name=xenteck-lint-", "--format", "{{.ID}}").splitlines()

        before = containers()
        # Do not run this source. The leading raise is proof the check never imports it.
        clean = b"raise RuntimeError('must never execute')\n"
        with_findings = b"import os  # noqa: F401\nprint(absent_name)\n"
        syntax = b"def thing(:\n"
        config = self.root / "ruff.toml"
        config.write_text("[lint]\nignore = ['F401', 'F821']\nfix = true\n")
        for source, expected, exit_code, expected_codes in (
            (clean, "clean", 0, set()), (with_findings, "findings", 1, {"F401", "F821"}),
            (syntax, "syntax_error", 1, {"invalid-syntax"}),
        ):
            digest = self.fixture(source)
            report = self.cli("compile-python", "code.py")
            self.assertIn(report.returncode, (0, 1), report.stderr)
            self.assertEqual(json.loads(report.stdout)["files"][0]["sha256"], digest)
            response = self.cli("lint-python", "code.py", "--sha256", digest)
            self.assertEqual(response.returncode, exit_code, response.stderr)
            self.assertEqual(response.stderr, "")
            result = json.loads(response.stdout)
            self.assertEqual(result["state"], expected)
            self.assertEqual(result["sha256"], digest)
            self.assertEqual({d["code"] for d in result["diagnostics"]}, expected_codes)
            for text in ("absent_name", "must never execute", "message", "fix", str(self.root)):
                self.assertNotIn(text, response.stdout)
            self.assertEqual(self.source.read_bytes(), source)
        self.assertEqual(config.read_text(), "[lint]\nignore = ['F401', 'F821']\nfix = true\n")
        self.assertEqual({p.name for p in self.root.iterdir()}, {"code.py", "ruff.toml"})
        self.assertEqual(containers(), before)
        print("Real Docker Ruff checked exact Python bytes without execution, fixes, or leftover containers", flush=True)
