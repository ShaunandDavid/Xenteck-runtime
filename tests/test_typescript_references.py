"""Operator/reference snapshot checks and a pinned compiler alias witness."""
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

from xenteck import typescript_references as refs, typescript_reference_image as image
from xenteck import typescript_image as checker
from xenteck.workspace import Workspace

_RATE = "export const rate: number = 4;\n"
_APP = ('import { rate as billing } from "./rates";\n'
        'const banner = "🙂"; const charge = billing;\n'
        'function unrelated(billing: number) { return billing; }\n'
        'throw new Error("NOT_EXECUTED");\n')
_PATHS = ("app.ts", "rates.ts")
_EXPECT = [("app.ts", 1, 10, 4, "reference"), ("app.ts", 1, 18, 7, "alias"),
           ("app.ts", 2, 37, 7, "alias"), ("rates.ts", 1, 14, 4, "declaration")]
_MARKER = "Real Docker TypeScript resolved selected aliases and ignored shadowed and unselected references"


class TypeScriptReferences(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root, self.control = base / "workspace", base / "control"
        self.root.mkdir(mode=0o700)
        self.control.mkdir(mode=0o700)
        self.enrollment = self.control / "refs.json"
        self.ws = Workspace(self.root)
        self.args = (_PATHS, "rates.ts", 1, 14)
        self.write("app.ts", _APP)
        self.write("rates.ts", _RATE)
        self.write("outside.ts", 'import { rate } from "./rates"; console.log(rate);')
        self.write("tsconfig.json", "{untrusted config}")

    def write(self, path, text):
        (self.root / path).write_bytes(text.encode())

    @staticmethod
    def rows(result):
        return [tuple(row[k] for k in ("path", "line", "column_utf16", "length_utf16", "kind"))
                for row in result["references"]]

    def cli(self, *args, expect=None, enrollment=None):
        selected, path, line, column = args or self.args
        argv = [sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.root), "references-ts",
                *selected, "--anchor", path, "--line", str(line), "--column", str(column)]
        if expect is not None:
            argv.extend(["--expect", expect, "--enrollment", str(enrollment)])
        result = subprocess.run(argv, capture_output=True, text=True, timeout=35)
        self.assertNotIn("NOT_EXECUTED", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)
        return result

    async def test_offline_preview_binds_anchor_source_and_distinct_operation(self):
        with patch.object(refs, "verify_enrollment") as verify:
            one = await refs.references(self.ws, *self.args)
            alternate = await refs.references(self.ws, _PATHS, "app.ts", 1, 18)
            self.write("outside.ts", "changed unselected")
            self.assertEqual(await refs.references(self.ws, *self.args), one)
            self.assertNotEqual(one["review_sha256"], alternate["review_sha256"])
            self.assertEqual(one["status"], "preview_no_docker")
            self.assertNotIn("billing", json.dumps(one))
            with self.assertRaisesRegex(ValueError, "included source"):
                await refs.references(self.ws, _PATHS, "outside.ts", 1, 1)
            with self.assertRaisesRegex(ValueError, "one-based"):
                await refs.references(self.ws, _PATHS, "app.ts", 0, 18)
            self.write("rates.ts", _RATE.replace("4", "5"))
            with self.assertRaisesRegex(ValueError, "changed since review"):
                await refs.references(self.ws, *self.args, expect=one["review_sha256"], enrollment=self.enrollment)
            verify.assert_not_called()
        self.assertEqual(self.cli().returncode, 0)

    async def test_result_location_bounds_and_recheck_after_worker(self):
        view = await refs.references(self.ws, *self.args)
        good = {"status": "selected_symbol", "truncated": False,
                "references": [{"path": "rates.ts", "line": 1, "column_utf16": 14,
                                "length_utf16": 4, "kind": "declaration"}]}
        selected = {"image_id": "sha256:" + "a" * 64, "socket_sha256": "b" * 64}
        with (patch.object(refs, "verify_enrollment", return_value=selected),
              patch.object(refs, "isolated_request", new_callable=AsyncMock, return_value=good) as run):
            result = await refs.references(self.ws, *self.args, expect=view["review_sha256"], enrollment=self.enrollment)
            self.assertEqual(result["references"], good["references"])
            self.assertEqual(run.await_args.kwargs, {"references": True})
            self.assertEqual(set(x["path"] for x in json.loads(run.await_args.args[2])["files"]), set(_PATHS))
            for fields in ({"path": "outside.ts"}, {"column_utf16": 16385}, {"length_utf16": True},
                           {"kind": "unknown"}, {"extra": "private output"}, {"line": 3}):
                run.return_value = good | {"references": [good["references"][0] | fields]}
                with self.assertRaisesRegex(ValueError, "reference"):
                    await refs.references(self.ws, *self.args, expect=view["review_sha256"], enrollment=self.enrollment)

            async def changed(*a, **kw):
                self.write("rates.ts", _RATE.replace("4", "8"))
                return good

            run.side_effect = changed
            with self.assertRaisesRegex(ValueError, "changed during"):
                await refs.references(self.ws, *self.args, expect=view["review_sha256"], enrollment=self.enrollment)

    def test_other_worker_enrollment_is_not_a_reference_enrollment(self):
        for name, digest in image.REFERENCES_SHA256.items():
            file = Path(__file__).resolve().parent.parent / "scripts/js-parse" / name
            self.assertEqual(sha256(file.read_bytes()).hexdigest(), digest)
        self.assertNotEqual(checker.TYPECHECK_ENTRYPOINT, image.REFERENCES_ENTRYPOINT)
        record = checker._record("sha256:" + "1" * 64, "2" * 64)
        with (patch.object(image, "_read", return_value=record), patch.object(image, "socket_identity", return_value="2"*64),
              patch.object(image, "inspect_local") as inspect):
            with self.assertRaisesRegex(ValueError, "stale"):
                image.verify_enrollment(self.enrollment)
            inspect.assert_not_called()

    @unittest.skipUnless(os.getenv("XENTECK_TS_REFERENCE_NATIVE"), "requires local pinned TypeScript fixture")
    def test_native_compiler_resolves_aliases_utf16_and_bounds_output(self):
        root = Path(os.environ["XENTECK_TS_REFERENCE_NATIVE"])
        worker = root / "find-references.cjs"
        self.assertEqual(sha256(worker.read_bytes()).hexdigest(), image.REFERENCES_SHA256[worker.name])

        def native(*args):
            _, payload = refs._request(self.ws, *(args or self.args))
            p = subprocess.run([shutil.which("node"), "--permission", "--allow-fs-read=" + str(root),
                                "--max-old-space-size=96", str(worker)], input=payload, capture_output=True, timeout=12)
            self.assertEqual((p.returncode, p.stderr), (0, b""))
            self.assertNotIn(b"NOT_EXECUTED", p.stdout)
            return refs._validate(json.loads(p.stdout), payload)

        self.assertEqual(self.rows(native()), _EXPECT)
        self.assertEqual(self.rows(native(_PATHS, "app.ts", 2, 40)), _EXPECT)
        self.assertEqual(native(("app.ts",), "app.ts", 1, 18)["status"], "no_selected_symbol")
        self.assertEqual(native(_PATHS, "app.ts", 2, 15)["status"], "no_selected_symbol")
        self.write("app.ts", _APP + "\n" + "\n".join("void billing;" for i in range(18)))
        many = native()
        self.assertTrue(many["truncated"])
        self.assertEqual(len(many["references"]), 12)
        self.write("app.ts", _APP + "\nconst =")
        self.assertEqual(native()["status"], "syntax_errors")

    @unittest.skipUnless(os.getenv("XENTECK_TS_REFERENCE_DOCKER"), "requires enrolled real Docker references image")
    def test_real_docker_distinguishes_aliases_shadowing_omissions_and_stale_anchor(self):
        target = os.environ["XENTECK_TS_REFERENCE_DOCKER"]
        before = image.local_docker("ps", "--all", "--quiet", "--filter", "name=^/xenteck-parse-").split()

        def lookup(*args, pin=None, exit_code=0):
            preview = self.cli(*args)
            self.assertEqual(preview.returncode, 0, preview.stderr)
            review = json.loads(preview.stdout)["review_sha256"]
            result = self.cli(*args, expect=pin or review, enrollment=target)
            self.assertEqual(result.returncode, exit_code, result.stderr)
            return review, json.loads(result.stdout) if result.stdout else None

        pin, result = lookup()
        self.assertEqual(self.rows(result), _EXPECT)
        _, from_alias = lookup(_PATHS, "app.ts", 2, 37)
        self.assertEqual(self.rows(from_alias), _EXPECT)
        _, missing = lookup(("app.ts",), "app.ts", 1, 18, exit_code=1)
        self.assertEqual(missing["status"], "no_selected_symbol")
        _, stale = lookup(_PATHS, "app.ts", 2, 37, pin=pin, exit_code=2)
        self.assertIsNone(stale)
        self.assertEqual((self.root / "app.ts").read_bytes(), _APP.encode())
        self.assertEqual(before, image.local_docker("ps", "--all", "--quiet", "--filter",
                                                   "name=^/xenteck-parse-").split())
        print(_MARKER, flush=True)
