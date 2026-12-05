"""Exercise codebase navigation and a cross-file repair on isolated fixtures."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from test_repository import GIT, git, initialize
from xenteck.checkout import export_bundle, prepare, verify_bundle
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.project_tests import ProjectTests
from xenteck.repository import Repository
from xenteck.workspace import Workspace

SRC = {
    "src/pricing.py": "from settings import DEFAULT_RATE\ndef charge(amount, rate=None):\n    return amount + amount * (rate or DEFAULT_RATE) // 100\n",
    "src/settings.py": "DEFAULT_RATE = 10\n",
    "src/untouched.py": "CURRENCY = 'USD'\n",
    "tests/test_pricing.py": (
        "import unittest\nfrom pricing import charge\n\nclass PricingTests(unittest.TestCase):\n"
        "    def test_default(self):\n        self.assertEqual(charge(100), 115)\n"
        "    def test_zero_override(self):\n        self.assertEqual(charge(100, 0), 100)\n"
        "    def test_nonzero_override(self):\n        self.assertEqual(charge(100, 5), 105)\n"),
}
PRICING = SRC["src/pricing.py"].replace("rate or DEFAULT_RATE", "DEFAULT_RATE if rate is None else rate")
SETTINGS = "DEFAULT_RATE = 15\n"
IMAGE = os.environ.get("XENTECK_TEST_SANDBOX_IMAGE")
DOCKER = shutil.which("docker")


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_shows_visible_paths_and_literal_locations(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / "work"
            work.mkdir()
            ws = Workspace(work)
            for name in ("src", ".git", "node_modules"):
                (work / name).mkdir()
            for name in ("src/calc.py", ".git/config", ".env.secret", "node_modules/library.js"):
                (work / name).write_text("test (literal)\n")
            (root / "outside.txt").write_text("ours (literal)\n")
            (work / "src/linked.py").symlink_to(root / "outside.txt")
            (work / "pointer").symlink_to(root, target_is_directory=True)
            (work / "src/cross_link.py").hardlink_to(root / "outside.txt")
            (work / "src/binary.py").write_bytes(b"(literal)\0")
            self.assertEqual((await ws.list_directory("."))["entries"], [{"path": "src", "kind": "directory"}])
            self.assertEqual((await ws.grep_directory(".", "(literal)"))["matches"],
                             [{"path": "src/calc.py", "line": 1, "column": 6, "text": "test (literal)"}])
            for path in ("../", ".git", "src/../src", "/tmp", "node_modules"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    await ws.list_directory(path)
            with self.assertRaises(OSError):
                await ws.list_directory("pointer")
            broker = Broker(ws.specs())
            self.assertNotIn("file.grep", [item["name"] for item in broker.catalog(("files:write",))])

    async def test_discovery_returns_valid_bounded_structured_result(self):
        with tempfile.TemporaryDirectory() as folder:
            ws = Workspace(folder)
            for n in range(90):
                (ws.root / f"{n:03}.txt").write_text(("café " * 50) + "marker\n")
            for result in (await ws.list_directory("."), await ws.grep_directory(".", "marker")):
                self.assertTrue(result["truncated"])
                self.assertLessEqual(len(json.dumps(result)), 1800)
            self.assertFalse((await ws.grep_directory(".", "absent"))["matches"])


class RepairFixture:
    async def exercise(self, run_in_container):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "repo"
            original.mkdir()
            for name, text in SRC.items():
                path = original / name
                path.parent.mkdir(exist_ok=True)
                path.write_text(text)
            initialize(original)
            repo = Repository(Workspace(original), GIT)
            commit = git(original, "rev-parse", "HEAD").strip().decode()
            review_dir = root / "repair"
            prepared = await prepare(repo, review_dir, commit, list(SRC))
            ws = Workspace(prepared["workspace"])
            identity = ws.identity()
            if run_in_container:
                runner = ProjectTests(DOCKER, "/var/run/docker.sock", IMAGE, 20)

                async def run_suite(expected):
                    _, digest, _ = await runner.snapshot(ws, list(SRC))
                    result = await runner.run_tests(ws, list(SRC), digest)
                    self.assertEqual(result["exit_code"], expected, result["output"])
                    self.assertIn("Ran 3 tests", result["output"])

                await run_suite(1)

            def patch(path, after):
                return ToolCall("file.patch", {"path": path, "old": SRC[path], "new": after,
                                               "expected_sha256": sha256(SRC[path].encode()).hexdigest()})

            calls = [ToolCall("file.list", {"directory": "."}),
                     ToolCall("file.grep", {"directory": "src", "term": "DEFAULT_RATE"}),
                     ToolCall("file.read", {"path": "tests/test_pricing.py"}),
                     patch("src/pricing.py", PRICING), patch("src/settings.py", SETTINGS)]
            script = {i: (ModelEvent("tool", call=call), ModelEvent("done"))
                      for i, call in enumerate(calls)}
            script[len(calls)] = (ModelEvent("text", "Proposed and applied two fixture edits."), ModelEvent("done"))
            ledger = Ledger(root / "state.sqlite")
            task = ledger.create("Find and update the default rate and preserve zero overrides.",
                                 workspace=identity, scopes=("files:read", "files:write"))
            operations = []
            for i, path in enumerate(("src/pricing.py", "src/settings.py")):
                ledger = Ledger(ledger.path)
                engine = Engine(ledger, ProviderRegistry({"fixture": ScriptedProvider(script)}),
                                Broker(ws.specs()), workspace=identity)
                self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
                self.assertEqual(await ws.read(path), SRC[path])
                pending = [e["payload"] for e in ledger.events(task) if e["kind"] == "tool_pending"][-1]
                self.assertEqual(pending["arguments"]["path"], path)
                operations.append(pending["operation"])
                ledger.approve(task, pending["operation"], "allow", "fixture operator")
            self.assertEqual(len(set(operations)), 2)
            self.assertEqual((await engine.run(task))["state"], "COMPLETE")
            outcomes = [e["payload"] for e in ledger.events(task) if e["kind"] == "tool_result"]
            self.assertEqual([e["name"] for e in outcomes], [c.name for c in calls])
            self.assertTrue(all(e["status"] == "ok" for e in outcomes))
            self.assertEqual([m["path"] for m in json.loads(outcomes[1]["content"])["matches"]],
                             ["src/pricing.py", "src/pricing.py", "src/settings.py"])
            if run_in_container:
                await run_suite(0)
            artifact = root / "report.json"
            info = await export_bundle(repo, review_dir, artifact)
            result = await verify_bundle(repo, artifact, info["bundle_sha256"])
            updated = {"src/pricing.py": PRICING, "src/settings.py": SETTINGS}
            self.assertEqual({e["path"]: e["candidate"] for e in result["review"]["changes"]}, updated)
            self.assertEqual({name: (original / name).read_text() for name in SRC}, SRC)
            self.assertEqual({name: await ws.read(name) for name in SRC}, SRC | updated)


@unittest.skipUnless(GIT, "requires trusted local Git")
class CrossFileRepair(RepairFixture, unittest.IsolatedAsyncioTestCase):
    async def test_scoped_navigation_and_reopened_cross_file_repair(self):
        await self.exercise(False)

    @unittest.skipUnless(IMAGE and DOCKER and Path("/var/run/docker.sock").exists(),
                         "requires the pinned Docker fixture")
    async def test_real_test_failure_to_pass_after_two_file_repair(self):
        await self.exercise(True)
