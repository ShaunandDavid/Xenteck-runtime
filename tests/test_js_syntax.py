"""Actual operator CLI controls; Docker is opt-in for enrolled isolation."""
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

from xenteck.js_dependencies import dependencies, dependency_trail
from xenteck.js_syntax import _exchange, inspect_source, isolated_request
from xenteck.workspace import Workspace


class SourceSyntax(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "work"
        self.root.mkdir()
        state = self.base / "enrollment"
        state.mkdir(mode=0o700)
        self.enrollment = state / "parser.json"
        self.workspace = Workspace(self.root)

    def cli(self, path, *args, enrollment=None):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.root),
                               "syntax", path, "--enrollment", str(enrollment or self.enrollment), *args],
                              capture_output=True, text=True, timeout=20)

    def test_real_cli_rejects_non_source_unsafe_and_unenrolled_inputs(self):
        source = self.root / "panel.ts"
        source.write_text("interface Data {}")
        (self.root / "link.ts").symlink_to(source)
        (self.root / "bad.ts").write_bytes(b"\xff")
        (self.root / "binary.ts").write_bytes(b"\x00")
        (self.root / "huge.ts").write_bytes(b" " * (48 * 1024 + 1))
        (self.root / ".env").mkdir()
        (self.root / ".env" / "private.ts").write_text("const privateValue = 1;")
        for path, reason in (
            ("test.py", "visible relative"), ("../panel.ts", "visible relative"),
            ("link.ts", "symbolic links"), ("bad.ts", "utf-8"), ("binary.ts", "binary"),
            ("huge.ts", "48 KiB"), (".env/private.ts", "visible relative"),
            ("panel.ts", "parser.json"),
        ):
            with self.subTest(path=path):
                result = self.cli(path)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(reason.lower(), result.stderr.lower())
                self.assertEqual(result.stdout, "")
        internal = self.root / "private"
        internal.mkdir(mode=0o700)
        self.assertIn("separate from the workspace", self.cli("panel.ts", enrollment=internal / "parser.json").stderr)

    async def test_source_digest_and_kind_are_host_computed_and_bad_results_fail(self):
        data = "const icon = <i>🌱</i>;\r\n"
        (self.root / "Panel.TSX").write_bytes(data.encode())
        trusted = {"image_id": "sha256:" + "a" * 64, "socket_sha256": "f" * 64}
        result = {"status": "ok", "declarations": [{"kind": "variable", "text": "icon", "line": 1, "column_utf16": 7}],
                  "imports": [], "truncated": False}
        with patch("xenteck.js_syntax.verify_enrollment", return_value=trusted), \
                patch("xenteck.js_syntax.isolated_request", new_callable=AsyncMock, return_value=result) as run:
            report = await inspect_source(self.workspace, "Panel.TSX", self.enrollment)
            request = json.loads(run.call_args.args[2])
            self.assertEqual(request, {"kind": "tsx", "source": data})
            self.assertEqual(report["sha256"], sha256(data.encode()).hexdigest())
            self.assertEqual(report["path"], "Panel.TSX")
            for bad in (result | {"backend": "wrong"}, result | {"declarations": [{}]},
                        result | {"status": "isolation_error"}):
                run.return_value = bad
                with self.assertRaises(ValueError):
                    await inspect_source(self.workspace, "Panel.TSX", self.enrollment)

    async def test_backend_never_sends_bytes_to_a_changed_enrollment_or_policy(self):
        selection = {"image_id": "sha256:" + "a" * 64, "socket_sha256": "f" * 64}
        with patch("xenteck.js_syntax.local_docker") as docker, \
                patch("xenteck.js_syntax.verify_enrollment", return_value={}), \
                patch("xenteck.js_syntax._exchange", new_callable=AsyncMock) as send:
            with self.assertRaisesRegex(ValueError, "enrollment changed"):
                await isolated_request(self.enrollment, selection, b"private")
            docker.assert_not_called()
            send.assert_not_called()
        with patch("xenteck.js_syntax.verify_enrollment", return_value=selection), \
                patch("xenteck.js_syntax.local_docker", side_effect=[b"b" * 64, b"[{}]", b""]), \
                patch("xenteck.js_syntax._same_endpoint"), \
                patch("xenteck.js_syntax._exchange", new_callable=AsyncMock) as send:
            with self.assertRaisesRegex(ValueError, "container no longer matches"):
                await isolated_request(self.enrollment, selection, b"private")
            send.assert_not_called()

    async def test_exchange_caps_actual_process_output(self):
        spawn = asyncio.create_subprocess_exec
        async def flood(*_, **kwargs):
            return await spawn(sys.executable, "-c",
                               "import sys; sys.stdin.buffer.read(); sys.stdout.write('x' * 100000)", **kwargs)
        with patch("xenteck.js_syntax.asyncio.create_subprocess_exec", side_effect=flood):
            with self.assertRaisesRegex(ValueError, "output exceeded"):
                await _exchange("b" * 64, b"synthetic payload")

    def write_import_fixture(self):
        self.root.joinpath("src").mkdir()
        self.root.joinpath("src/ambiguous").mkdir()
        private = self.base / "outside.ts"
        private.write_text("outside-sentinel")
        self.root.joinpath("src/linked.ts").symlink_to(private)
        self.root.joinpath("src", "util.ts").write_text("throw new Error('must not execute');\n")
        self.root.joinpath("src/ambiguous.ts").write_text("export const A = 1;")
        self.root.joinpath("src/ambiguous/index.js").write_text("export const B = 2;")
        self.root.joinpath("root.ts").write_text("export const C = 3;")
        modules = ("./util.ts", "./ambiguous", "./absent", "../root.ts", "../../outside.ts",
                   "./linked.ts", "secret-package", "https://example.invalid/internal")
        source = "".join(f'import "{module}";\n' for module in modules)
        self.root.joinpath("src/main.ts").write_text(source)
        return sha256(source.encode()).hexdigest(), modules

    def assert_import_fixture(self, result):
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["truncated"])
        rows = result["imports"]
        self.assertEqual([row["status"] for row in rows], [
            "candidate", "ambiguous", "absent", "candidate", "outside_workspace",
            "blocked_candidates", "not_relative", "not_relative",
        ])
        self.assertEqual([row["line"] for row in rows], list(range(1, 9)))
        self.assertEqual(rows[0]["candidates"], [{
            "path": "src/util.ts", "sha256": sha256((self.root / "src/util.ts").read_bytes()).hexdigest(),
        }])
        self.assertEqual([i["path"] for i in rows[1]["candidates"]], ["src/ambiguous.ts", "src/ambiguous/index.js"])
        self.assertEqual(rows[3]["candidates"][0]["path"], "root.ts")
        self.assertEqual(rows[5]["blocked_count"], 1)
        for text in ("outside-sentinel", "secret-package", "example.invalid", "must not execute"):
            self.assertNotIn(text, repr(result))

    async def test_relative_import_candidates_are_confined_without_following_links_or_packages(self):
        digest, modules = self.write_import_fixture()
        parser_rows = [{"kind": "import", "line": i, "column_utf16": 8, "text": module}
                       for i, module in enumerate(modules, 1)]
        returned = {"status": "ok", "imports": parser_rows, "declarations": [], "truncated": False}
        with patch("xenteck.js_syntax.verify_enrollment", return_value={}), patch(
                "xenteck.js_syntax.isolated_request", new_callable=AsyncMock, return_value=returned) as run:
            result = await dependencies(self.workspace, "src/main.ts", self.enrollment, digest)
            self.assert_import_fixture(result)
            self.assertEqual(run.await_count, 1)
            self.assertNotIn("must not execute", run.call_args.args[2].decode())
            with self.assertRaisesRegex(ValueError, "source changed"):
                await dependencies(self.workspace, "src/main.ts", self.enrollment, "0" * 64)
            self.assertEqual(run.await_count, 1)

    async def test_changed_source_or_replaced_workspace_refuses_all_candidates(self):
        digest, _ = self.write_import_fixture()
        selected = self.root / "src/main.ts"

        async def replace_source(*args, **kwargs):
            selected.write_text("export {};")
            return {"status": "ok", "imports": []}

        with patch("xenteck.js_dependencies.inspect_source", side_effect=replace_source), patch(
                "xenteck.js_dependencies._probe") as probe:
            with self.assertRaisesRegex(ValueError, "workspace or source changed"):
                await dependencies(self.workspace, "src/main.ts", self.enrollment, digest)
            probe.assert_not_called()

        held = self.root.with_name("held-work")
        async def replace_root(*args, **kwargs):
            self.root.rename(held)
            self.root.mkdir()
            return {"status": "ok", "imports": []}

        with patch("xenteck.js_dependencies.inspect_source", side_effect=replace_root), patch(
                "xenteck.js_dependencies._probe") as probe:
            with self.assertRaisesRegex(ValueError, "workspace or source changed"):
                await dependencies(self.workspace, "src/main.ts", self.enrollment, digest)
            probe.assert_not_called()

    async def test_import_budget_and_failure_status_do_not_report_false_absence(self):
        digest, _ = self.write_import_fixture()
        row = {"kind": "import", "text": "./absent", "line": 1, "column_utf16": 8}
        with patch("xenteck.js_dependencies.inspect_source", new_callable=AsyncMock) as parse:
            parse.return_value = {"status": "ok", "imports": [row] * 13, "truncated": False}
            result = await dependencies(self.workspace, "src/main.ts", self.enrollment, digest)
            self.assertTrue(result["truncated"])
            self.assertEqual(len(result["imports"]), 12)
            parse.return_value = {"status": "syntax_error"}
            self.assertEqual((await dependencies(self.workspace, "src/main.ts", self.enrollment, digest))["status"],
                             "syntax_error")

    def write_trail_fixture(self):
        structure = {
            "start.ts": ("./left.ts", "./right.ts", "./ambiguous", "../outside.ts", "external"),
            "left.ts": ("./leaf.ts",),
            "right.ts": ("./leaf.ts",),
            "leaf.ts": ("./left.ts", "./tail.ts"),
            "tail.ts": (),
            "ambiguous.ts": (),
            "ambiguous.js": (),
        }
        replies = {}
        for name, imports in structure.items():
            source = f"// {name}: no evaluation\n" + "".join(f'export * from "{ref}";\n' for ref in imports)
            self.root.joinpath(name).write_text(source)
            replies[source] = [{"kind": "reexport", "text": ref, "line": i, "column_utf16": 15}
                               for i, ref in enumerate(imports, 2)]
        self.base.joinpath("outside.ts").write_text("const outside = 'private outside marker';")
        digest = sha256(self.root.joinpath("start.ts").read_bytes()).hexdigest()
        return digest, replies

    @staticmethod
    def trail_parser(replies):
        async def respond(_enrollment, _selection, wire):
            source = json.loads(wire)["source"]
            return {"status": "ok", "imports": replies[source], "declarations": [], "truncated": False}
        return respond

    def assert_trail(self, result):
        self.assertEqual([row["source"] for row in result["files"]], ["start.ts", "left.ts", "right.ts", "leaf.ts"])
        self.assertEqual([row["depth"] for row in result["files"]], [0, 1, 1, 2])
        self.assertEqual(result["cycle_edges"], [{"from": "left.ts", "to": "leaf.ts"},
                                                 {"from": "leaf.ts", "to": "left.ts"}])
        self.assertEqual(result["files"][2]["imports"][0]["visit"], "already_selected")
        self.assertEqual([i["status"] for i in result["files"][0]["imports"]], [
            "candidate", "candidate", "ambiguous", "outside_workspace", "not_relative"])
        self.assertEqual(result["files"][-1]["imports"][-1]["visit"], "depth_limit")
        self.assertTrue(result["truncated"])
        self.assertNotIn("private outside marker", repr(result))

    async def test_trail_visits_diamond_once_reports_cycles_and_respects_depth_and_file_budgets(self):
        digest, replies = self.write_trail_fixture()
        with patch("xenteck.js_syntax.verify_enrollment", return_value={"fixture": True}), patch(
                "xenteck.js_syntax.isolated_request", side_effect=self.trail_parser(replies)) as parse:
            result = await dependency_trail(self.workspace, "start.ts", self.enrollment, digest, 2, 6)
            self.assert_trail(result)
            self.assertEqual(parse.await_count, 4)
            self.assertTrue(all("ambiguous.ts:" not in call.args[-1].decode() for call in parse.await_args_list))
            parse.reset_mock()
            bounded = await dependency_trail(self.workspace, "start.ts", self.enrollment, digest, 3, 2)
            self.assertEqual([f["source"] for f in bounded["files"]], ["start.ts", "left.ts"])
            self.assertEqual(bounded["files"][0]["imports"][1]["visit"], "file_limit")
            self.assertEqual(parse.await_count, 2)

    async def test_trail_refuses_earlier_source_drift_foreign_root_and_changed_backend(self):
        digest, replies = self.write_trail_fixture()
        reply = self.trail_parser(replies)
        root_file = self.root / "start.ts"
        original = root_file.read_bytes()

        async def mutate_parent(*args):
            if json.loads(args[-1])["source"].startswith("// right.ts"):
                root_file.write_text("export const changed = 1;")
            return await reply(*args)

        with patch("xenteck.js_syntax.verify_enrollment", return_value={}), patch(
                "xenteck.js_syntax.isolated_request", side_effect=mutate_parent) as parse:
            with self.assertRaisesRegex(ValueError, "source changed during dependency trail"):
                await dependency_trail(self.workspace, "start.ts", self.enrollment, digest, 2, 6)
            self.assertEqual(parse.await_count, 4)
        root_file.write_bytes(original)

        with patch("xenteck.js_syntax.verify_enrollment", side_effect=[{"pin": 1}, {"pin": 2}]), patch(
                "xenteck.js_syntax.isolated_request", side_effect=reply) as parse:
            with self.assertRaisesRegex(ValueError, "enrolled parser changed"):
                await dependency_trail(self.workspace, "start.ts", self.enrollment, digest, 2, 6)
            self.assertEqual(parse.await_count, 1)

        alternate = self.base / "separate"
        alternate.mkdir()
        alternate.joinpath("start.ts").symlink_to(root_file)
        with patch("xenteck.js_syntax.isolated_request") as parse:
            with self.assertRaises(OSError):
                await dependency_trail(Workspace(alternate), "start.ts", self.enrollment, digest, 2, 6)
            parse.assert_not_called()

    async def test_trail_refuses_a_descendant_changed_after_its_initial_pin(self):
        digest, replies = self.write_trail_fixture()
        original = dependencies

        async def wrap(*args, **kwargs):
            report = await original(*args, **kwargs)
            if args[1] == "start.ts":
                (self.root / "left.ts").write_text("export {};")
            return report

        with patch("xenteck.js_dependencies.dependencies", side_effect=wrap), patch(
                "xenteck.js_syntax.verify_enrollment", return_value={}), patch(
                "xenteck.js_syntax.isolated_request", side_effect=self.trail_parser(replies)) as parse:
            with self.assertRaisesRegex(ValueError, "source changed"):
                await dependency_trail(self.workspace, "start.ts", self.enrollment, digest, 2, 6)
            self.assertEqual(parse.await_count, 1)

    @unittest.skipUnless(os.environ.get("XENTECK_JS_PARSE_ENROLLMENT"), "requires enrolled Docker parser")
    def test_enrolled_parser_cli_traverses_a_confined_diamond_and_cycle_once(self):
        digest, _ = self.write_trail_fixture()
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.root),
                                 "js-dependency-trail", "start.ts", "--sha256", digest, "--depth", "2",
                                 "--max-files", "6", "--enrollment", os.environ["XENTECK_JS_PARSE_ENROLLMENT"]],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_trail(json.loads(result.stdout))
        print("Real isolated JS parser traced a pinned diamond and cycle without selecting ambiguous or foreign imports")

    @unittest.skipUnless(os.environ.get("XENTECK_JS_PARSE_ENROLLMENT"), "requires enrolled Docker parser")
    def test_enrolled_parser_cli_reviews_relative_import_candidates_without_resolving_packages(self):
        digest, _ = self.write_import_fixture()
        result = subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", str(self.root),
                                 "js-dependencies", "src/main.ts", "--sha256", digest,
                                 "--enrollment", os.environ["XENTECK_JS_PARSE_ENROLLMENT"]],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_import_fixture(json.loads(result.stdout))
        print("Real isolated JS parser reported confined local import candidates without executing source")

    @unittest.skipUnless(os.environ.get("XENTECK_JS_PARSE_ENROLLMENT"), "requires enrolled Docker parser")
    def test_enrolled_docker_cli_reads_only_the_disposable_selected_file(self):
        source = "import type {Z} from './absent';\ninterface Order {id: number}\nexport const badge = <b/>;\n"
        (self.root / "panel.tsx").write_text(source)
        (self.root / "neighbor.ts").write_text("export class NeverShown {}")
        enrollment = os.environ["XENTECK_JS_PARSE_ENROLLMENT"]
        response = self.cli("panel.tsx", enrollment=enrollment)
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["sha256"], sha256(source.encode()).hexdigest())
        self.assertEqual(report["kind"], "tsx")
        self.assertEqual(report["declarations"], [
            {"kind": "interface", "text": "Order", "line": 2, "column_utf16": 11},
            {"kind": "variable", "text": "badge", "line": 3, "column_utf16": 14},
        ])
        self.assertEqual([r["text"] for r in report["imports"]], ["./absent"])
        self.assertNotIn("NeverShown", response.stdout)
        (self.root / "bad.ts").write_text("interface Broken {")
        syntax = self.cli("bad.ts", enrollment=enrollment)
        self.assertEqual(json.loads(syntax.stdout)["status"], "syntax_error")
