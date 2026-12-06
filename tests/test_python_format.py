"""Test the fixed check-only Ruff formatter and its closed output."""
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

from xenteck import python_lint as ruff
from xenteck.workspace import Workspace


class PythonFormat(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "code.py"
        self.workspace = Workspace(self.root)

    def source(self, data):
        self.path.write_bytes(data)
        return sha256(data).hexdigest()

    def call(self, digest):
        return asyncio.run(ruff.format_source(self.workspace, "code.py", digest))

    def cli(self, digest):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source",
                               "--workspace", str(self.root), "format-python", "code.py",
                               "--sha256", digest], capture_output=True, text=True, timeout=35)

    def test_format_result_distinguishes_three_states_and_never_leaks_error_text(self):
        self.assertEqual(ruff._project_format(0, b"", b""), {"state": "formatted"})
        self.assertEqual(ruff._project_format(1, b"", b""), {"state": "would_change"})
        err = b"error: Failed to parse selected.py:7:1: PRIVATE source detail\n"
        data = ruff._project_format(2, b"", err)
        self.assertEqual(data, {"state": "syntax_error", "line": 7, "column": 1})
        self.assertNotIn("PRIVATE", json.dumps(data))
        for outcome in ((2, b"", b"error: Docker unavailable\n"), (1, b"replacement", b""),
                        (0, b"", b"warning: unsafe cache"), (2, b"", b"x" * (ruff._ERRORS + 1)),
                        (2, b"", err.replace(b":7:", b":99999:")),
                        (2, b"", err.replace(b"selected.py", b"/different.py")),
                        (2, b"", err.replace(b"selected.py", b"/io/selected.py")),
                        (2, b"", err + b"unexpected record\n")):
            with self.subTest(code=outcome[0], sizes=tuple(map(len, outcome[1:]))):
                with self.assertRaises(ValueError):
                    ruff._project_format(*outcome)

    def test_exact_bytes_and_separate_format_operation_only(self):
        source = b"value=3\n"
        digest = self.source(source)
        with patch.object(ruff, "_run", new_callable=AsyncMock, return_value=(1, b"", b"")) as run:
            result = self.call(digest)
        run.assert_awaited_once_with(source, mode="format")
        self.assertEqual(result, {"state": "would_change", "basis": "isolated_ruff_format_check",
                                  "ruff": ruff.VERSION, "path": "code.py", "sha256": digest})
        self.assertEqual(self.path.read_bytes(), source)
        self.assertNotEqual(ruff._FORMAT_ARGS, ruff._ARGS)
        self.assertIn("--check", ruff._FORMAT_ARGS)
        self.assertEqual(ruff._FORMAT_ARGS[ruff._FORMAT_ARGS.index("--stdin-filename") + 1], "selected.py")

    def test_refuses_stale_input_and_handles_backend_absence(self):
        original = self.source(b"foo=1\n")
        self.source(b"foo=2\n")
        with patch.object(ruff, "_run", new_callable=AsyncMock) as run:
            with self.assertRaisesRegex(ValueError, "changed"):
                self.call(original)
            run.assert_not_called()
        with patch.object(ruff, "socket_identity", side_effect=FileNotFoundError), patch.object(
                ruff, "_exchange", new_callable=AsyncMock) as transport:
            with self.assertRaisesRegex(ValueError, "unavailable"):
                self.call(sha256(self.path.read_bytes()).hexdigest())
            transport.assert_not_called()

    def test_postcheck_change_never_returns_old_format_status(self):
        digest = self.source(b"foo=1\n")

        async def replace(data, *, mode):
            self.assertEqual((data, mode), (b"foo=1\n", "format"))
            self.source(b"foo = 1\n")
            return 1, b"", b""

        with patch.object(ruff, "_run", side_effect=replace), self.assertRaisesRegex(ValueError, "changed"):
            self.call(digest)

    def test_stderr_is_bounded_by_actual_transport(self):
        launch = asyncio.create_subprocess_exec

        async def producer(*_, **kwargs):
            return await launch(sys.executable, "-c", "import os; os.write(2, b'z' * 12000)", **kwargs)

        with patch.object(ruff.asyncio, "create_subprocess_exec", side_effect=producer):
            with self.assertRaisesRegex(ValueError, "byte limit"):
                asyncio.run(ruff._exchange("1" * 64, b"foo = 1\n"))

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_FORMAT_FIXTURE"), "no verified Ruff OCI binary")
    def test_real_pinned_formatter_on_generated_input(self):
        binary = Path(os.environ["XENTECK_RUFF_FORMAT_FIXTURE"]).resolve(strict=True)
        self.assertEqual(sha256(binary.read_bytes()).hexdigest(),
                         "025f4fb898089322c4046a46e5309559023063a058939bc101d687ac92ff4cb6")
        for source, expected in ((b"foo = 1\n", "formatted"), (b"foo=1\n", "would_change"),
                                 (b"def broken(:\n", "syntax_error")):
            out = subprocess.run([str(binary), *ruff._FORMAT_ARGS], cwd=self.root,
                                 env={"PATH": "/usr/bin:/bin"}, input=source, capture_output=True, timeout=5)
            self.assertEqual(ruff._project_format(out.returncode, out.stdout, out.stderr)["state"], expected)
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_FORMAT_FIXTURE"), "no verified Ruff OCI binary")
    def test_real_parser_label_is_stable_from_both_working_directories(self):
        binary = Path(os.environ["XENTECK_RUFF_FORMAT_FIXTURE"]).resolve(strict=True)
        self.assertEqual(sha256(binary.read_bytes()).hexdigest(),
                         "025f4fb898089322c4046a46e5309559023063a058939bc101d687ac92ff4cb6")
        nested = self.root / "child"
        nested.mkdir()
        malformed = b"def PRIVATE_FUNC(:\n"

        def check(args, cwd):
            return subprocess.run([str(binary), *args], cwd=cwd, env={"PATH": "/usr/bin:/bin"},
                                  input=malformed, capture_output=True, timeout=5)

        old_args = list(ruff._FORMAT_ARGS)
        old_args[old_args.index("--stdin-filename") + 1] = str(nested / "selected.py")
        self.assertTrue(check(old_args, nested).stderr.startswith(b"error: Failed to parse selected.py:"))
        self.assertTrue(check(old_args, self.root).stderr.startswith(
            ("error: Failed to parse "+str(nested / "selected.py")+":").encode())
            or check(old_args, self.root).stderr.startswith(b"error: Failed to parse child/selected.py:"))
        for cwd in (self.root, nested):
            out = check(ruff._FORMAT_ARGS, cwd)
            self.assertEqual(ruff._project_format(out.returncode, out.stdout, out.stderr),
                             {"state": "syntax_error", "line": 1, "column": 18})

    @unittest.skipUnless(os.environ.get("XENTECK_RUFF_DOCKER") == "1", "no pinned Docker Ruff fixture")
    def test_real_docker_formatter_keeps_exact_source_bytes(self):
        def containers():
            return ruff.local_docker("ps", "-a", "--filter", "name=xenteck-format-",
                                     "--format", "{{.ID}}").splitlines()

        baseline = containers()
        setting = self.root / "ruff.toml"
        setting.write_text("[format]\nquote-style='single'\n")
        saved_config = setting.read_bytes()
        clean = b'raise RuntimeError("never execute the source")\n'
        unformatted = b'stamp=47\n'
        invalid = b'def PRIVATE_FUNC(:\n'
        for source, state, code in ((clean, "formatted", 0), (unformatted, "would_change", 1),
                                    (invalid, "syntax_error", 1)):
            sha = self.source(source)
            response = self.cli(sha)
            self.assertEqual(response.returncode, code, f"{state}: {response.stderr}")
            self.assertEqual(response.stderr, "")
            payload = json.loads(response.stdout)
            self.assertEqual((payload["state"], payload["sha256"]), (state, sha))
            self.assertNotIn("PRIVATE_FUNC", response.stdout)
            self.assertNotIn("never execute", response.stdout)
            self.assertNotIn("Failed to parse", response.stdout)
            if state == "syntax_error":
                self.assertEqual(payload["line"], 1)
                self.assertGreater(payload["column"], 1)
            self.assertEqual(self.path.read_bytes(), source)
        self.assertEqual(setting.read_bytes(), saved_config)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"code.py", "ruff.toml"})
        self.assertEqual(containers(), baseline)
        print("Real Docker Ruff format check distinguished three states without editing or executing source", flush=True)
