"""Exact TypeScript selection and real pinned-compiler witnesses."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import js_parser_image as syntax_image
from xenteck import typescript_image as images
from xenteck import typescript_check as checker
from xenteck.workspace import Workspace

SOURCES = ("app.ts", "rates.ts")
MARKER = "Real Docker TypeScript checked exact virtual sources without executing or reading unselected files"


class TypeScriptCheck(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.root, self.control = base / "workspace", base / "control"
        for path in (self.root, self.control):
            path.mkdir(mode=0o700)
        self.workspace = Workspace(self.root)
        (self.root / "rates.ts").write_text("export const rate: number = 4;\n")
        (self.root / "app.ts").write_text('import { rate } from "./rates";\nconst value: number = rate;\nthrow new Error("EXECUTED_SENTINEL");\n')
        (self.root / "tsconfig.json").write_text("not a usable config")
        (self.root / "omitted.ts").write_text("export const absent: number = 42;\n")

    def cli(self, paths=SOURCES, *, expect=None, enrollment=None):
        args = [sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.root), "typecheck-ts", *paths]
        if expect is not None:
            args.extend(["--expect", expect, "--enrollment", str(enrollment)])
        proc = subprocess.run(args, capture_output=True, text=True, timeout=28)
        self.assertNotIn("EXECUTED_SENTINEL", proc.stdout + proc.stderr)
        return proc

    async def test_offline_preview_binds_source_bytes_workspace_policy_and_exact_set(self):
        with patch.object(checker, "verify_enrollment", side_effect=AssertionError("no backend on preview")):
            original = await checker.check(self.workspace, SOURCES)
            self.assertEqual(original, await checker.check(self.workspace, tuple(reversed(SOURCES))))
            self.assertEqual(original["status"], "preview_no_docker")
            other = await checker.check(self.workspace, ("app.ts",))
            self.assertNotEqual(original["review_sha256"], other["review_sha256"])
            (self.root / "rates.ts").write_text("export const rate: number = 5;\n")
            with self.assertRaisesRegex(ValueError, "changed since review"):
                await checker.check(self.workspace, SOURCES, expect=original["review_sha256"],
                                    enrollment=self.control / "checker.json")
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("const", result.stdout)
        self.assertEqual(len(json.loads(result.stdout)["files"]), 2)

    async def test_selection_aliases_protected_files_and_limits_refuse(self):
        (self.root / "link.ts").symlink_to("app.ts")
        (self.root / "public.d.ts").write_text("declare const rate: number;\n")
        (self.root / "large.ts").write_text("x" * (16 * 1024 + 1))
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules/index.ts").write_text("")
        for paths in ((), ("app.ts", "APP.ts"), ("public.d.ts",), ("tsconfig.json",),
                      ("node_modules/index.ts",), ("../app.ts",), ("link.ts",), ("large.ts",)):
            with self.subTest(paths=paths), self.assertRaises((ValueError, OSError)):
                await checker.check(self.workspace, paths)

    async def test_diagnostics_closed_and_drift_after_backend_prevents_output(self):
        view = await checker.check(self.workspace, SOURCES)
        enrollment = self.control / "checker.json"
        basic = {"status": "type_errors", "truncated": False,
                 "diagnostics": [{"path": "app.ts", "code": 2322, "line": 2, "column_utf16": 7}]}
        chosen = {"image_id": "sha256:" + "1" * 64, "socket_sha256": "2" * 64}
        with patch.object(checker, "verify_enrollment", return_value=chosen) as verify, patch.object(
                checker, "isolated_request", new_callable=AsyncMock, return_value=basic) as start:
            report = await checker.check(self.workspace, SOURCES, expect=view["review_sha256"], enrollment=enrollment)
            self.assertEqual(report["diagnostics"], basic["diagnostics"])
            verify.assert_called_once_with(enrollment)
            start.assert_awaited_once()
            sent = json.loads(start.await_args.args[2])
            self.assertEqual({f["path"] for f in sent["files"]}, set(SOURCES))
            self.assertEqual(start.await_args.kwargs, {"typecheck": True})
            start.return_value = basic | {"diagnostics": [basic["diagnostics"][0] | {"path": "omitted.ts"}]}
            with self.assertRaisesRegex(ValueError, "diagnostic"):
                await checker.check(self.workspace, SOURCES, expect=view["review_sha256"], enrollment=enrollment)

            async def drift(*args, **kwargs):
                (self.root / "rates.ts").write_text("export const rate: number = 7;\n")
                return basic

            start.side_effect = drift
            with self.assertRaisesRegex(ValueError, "changed during"):
                await checker.check(self.workspace, SOURCES, expect=view["review_sha256"], enrollment=enrollment)

    def test_syntax_enrollment_cannot_authorize_type_checker_and_assets_are_exact(self):
        root = Path(__file__).resolve().parent.parent
        for name, digest in images.TYPECHECK_SHA256.items():
            self.assertEqual(sha256((root / "scripts/js-parse" / name).read_bytes()).hexdigest(), digest)
        existing = syntax_image._record("sha256:" + "1" * 64, "a" * 64)
        with patch.object(images, "_read", return_value=existing), patch.object(images, "socket_identity",
                  return_value="a" * 64), patch.object(images, "inspect_local") as inspect:
            with self.assertRaisesRegex(ValueError, "stale"):
                images.verify_enrollment(self.control / "record.json")
            inspect.assert_not_called()

    @unittest.skipUnless(os.environ.get("XENTECK_TS_NATIVE_WORKER"), "requires pinned local TypeScript fixture assets")
    def test_pinned_native_worker_distinguishes_local_types_omissions_and_redacts_output(self):
        root = Path(os.environ["XENTECK_TS_NATIVE_WORKER"])
        worker = root / "check-types.cjs"
        self.assertEqual(sha256(worker.read_bytes()).hexdigest(), images.TYPECHECK_SHA256[worker.name])

        def native(paths=SOURCES):
            _, payload = checker.capture(self.workspace, paths)
            p = subprocess.run([shutil.which("node"), "--permission", "--allow-fs-read=" + str(root),
                                "--max-old-space-size=96", str(worker)], input=payload, capture_output=True, timeout=10)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn(b"EXECUTED_SENTINEL", p.stdout + p.stderr)
            self.assertEqual(p.stderr, b"")
            return checker._validate(json.loads(p.stdout), set(paths))

        self.assertEqual(native()["status"], "clean")
        self.assertEqual([r["code"] for r in native(("app.ts",))["diagnostics"]], [2307])
        path = self.root / "app.ts"
        path.write_text(path.read_text().replace("value: number", "value: string"))
        self.assertEqual([r["code"] for r in native()["diagnostics"]], [2322])
        noisy = 'import type { PrivateSynthetic } from "private-synthetic-pkg";\n'
        path.write_text(noisy + "\n".join(f'const n{i}: number = "secret";' for i in range(16)))
        result = native()
        self.assertEqual(len(result["diagnostics"]), 12)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["diagnostics"][0]["code"], 2307)

    @unittest.skipUnless(os.environ.get("XENTECK_TS_DOCKER_ENROLLMENT"), "requires enrolled Docker TypeScript image")
    def test_real_docker_checks_selected_virtual_closure_regression_and_cleanup(self):
        enrollment = os.environ["XENTECK_TS_DOCKER_ENROLLMENT"]
        before = images.local_docker("ps", "--all", "--quiet", "--filter", "name=^/xenteck-parse-").split()

        def run(paths=SOURCES, expect=None, exit_code=0):
            preview = self.cli(paths)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            pin = json.loads(preview.stdout)["review_sha256"]
            result = self.cli(paths, expect=pin if expect is None else expect, enrollment=enrollment)
            self.assertEqual(result.returncode, exit_code, result.stderr)
            return pin, json.loads(result.stdout) if result.stdout else None

        good, first = run()
        self.assertEqual(first["status"], "clean")
        _, missing = run(("app.ts",), exit_code=1)
        self.assertEqual([r["code"] for r in missing["diagnostics"]], [2307])
        path = self.root / "app.ts"
        failure = path.read_text().replace("value: number", "value: string")
        path.write_text(failure)
        _, stale = run(expect=good, exit_code=2)
        self.assertIsNone(stale)
        _, actual = run(exit_code=1)
        self.assertEqual([r["code"] for r in actual["diagnostics"]], [2322])
        self.assertEqual(path.read_text(), failure)
        self.assertEqual(before, images.local_docker("ps", "--all", "--quiet", "--filter", "name=^/xenteck-parse-").split())
        print(MARKER, flush=True)
