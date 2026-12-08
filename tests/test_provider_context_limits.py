"""Trusted per-profile context limits through actual fixture and adapter turns."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Conflict, Ledger
from xenteck.models import DEFAULT_CONTEXT_BYTES, ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.ollama import OllamaProvider
from xenteck.policy import Broker
from xenteck.reference_context import grant, size
from xenteck.state import State
from xenteck.workspace import Workspace


class ProviderCeilings(unittest.TestCase):
    def test_settings_are_scoped_copied_and_bounded(self):
        provider = ScriptedProvider({})
        chosen = {"short": 1300}
        registry = ProviderRegistry({"short": provider, "normal": provider}, context_bytes=chosen)
        chosen["short"] = 8000
        observed = registry.settings_for("short", prior_turns=3)
        self.assertEqual((observed.context_units, observed.prior_turns, observed.profile), (1300, 3, "short"))
        self.assertEqual(registry.settings_for("normal", prior_turns=0).context_units, DEFAULT_CONTEXT_BYTES)
        with self.assertRaisesRegex(ValueError, "unknown"):
            registry.settings_for("missing", prior_turns=0)
        for config in ({"missing": 1300}, {"short": True}, {"short": 1300.0},
                       {"short": "1300"}, {"short": 511}, {"short": 8001}, [("short", 1300)]):
            with self.subTest(config=config), self.assertRaises(ValueError):
                ProviderRegistry({"short": provider}, context_bytes=config)


class RealProviderCeilings(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        folder = self.root / "work"
        folder.mkdir()
        self.work = Workspace(folder)
        self.db = self.root / "ledger.sqlite"

    def engine(self, providers, ceilings):
        ledger = Ledger(self.db)
        return ledger, Engine(ledger, ProviderRegistry(providers, context_bytes=ceilings),
                              Broker(self.work.specs()), workspace=self.work.identity())

    async def test_two_profiles_restore_exact_review_and_compact_only_the_small_window(self):
        source = self.work.root / "sample"
        source.write_text("synthetic sample " * 90)
        target = self.work.root / "result"

        def request(tool, args, text):
            return (ModelEvent("text", text), ModelEvent("tool", call=ToolCall(tool, args)), ModelEvent("done"))

        script = {
            0: request("file.read", {"path": "sample"}, "earliest fixture turn"),
            1: request("file.read", {"path": "sample"}, "latest read turn"),
            2: request("file.write", {"path": "result", "text": "exact reviewed bytes"}, "write fixture"),
            3: (ModelEvent("text", "done"), ModelEvent("done")),
        }
        profiles = {profile: ScriptedProvider(script) for profile in ("short", "normal")}
        ledger, runner = self.engine(profiles, {"short": 1300})
        prompt = "Inspect sample and verify the synthetic output."
        identity = self.work.identity()
        State(ledger).remember("project", "fixture://notes", "sample " * 40, workspace=identity)
        scopes = ("files:read", "files:write", grant("project"))
        short = ledger.create(prompt, profile="short", workspace=identity, scopes=scopes)
        normal = ledger.create(prompt, profile="normal", workspace=identity, scopes=scopes)
        for task in (short, normal):
            self.assertEqual((await runner.run(task))["state"], "WAITING_APPROVAL")
        self.assertFalse(target.exists())
        for profile in profiles:
            latest = profiles[profile].observations[-1]
            self.assertIn("latest read turn", str(latest))
            self.assertEqual("earliest fixture turn" in str(latest), profile == "normal")
            self.assertTrue(latest[1]["content"].startswith(prompt))
            cap = 1300 if profile == "short" else DEFAULT_CONTEXT_BYTES
            self.assertTrue(all(size(view) <= cap for view in profiles[profile].observations))
            self.assertEqual(latest[-2]["tool_call"]["name"], latest[-1]["name"])
        before = ledger.events(short)
        normal_before = ledger.events(normal)
        self.assertTrue(any(e["kind"] == "memory_context" for e in normal_before))
        exact = next(e["payload"]["operation"] for e in reversed(before) if e["kind"] == "tool_pending")
        reopened_profiles = {profile: ScriptedProvider(script) for profile in profiles}
        reopened, resumed = self.engine(reopened_profiles, {"short": 1300})
        reopened.approve(short, exact, "allow", "synthetic reviewer")
        self.assertFalse(target.exists())
        self.assertEqual((await resumed.run(short))["state"], "COMPLETE")
        self.assertEqual(target.read_text(), "exact reviewed bytes")
        self.assertEqual(reopened.events(short)[:len(before)], before)
        self.assertEqual(reopened.events(normal), normal_before)
        current = reopened_profiles["short"].observations[0]
        self.assertLessEqual(size(current), 1300)
        self.assertEqual(current[-2]["tool_call"]["name"], "file.write")
        self.assertEqual(json.loads(current[-1]["content"])["status"], "ok")
        self.assertNotIn(exact, str(current))
        with self.assertRaises(Conflict):
            reopened.approve(short, exact, "allow", "duplicate reviewer")
        completed = reopened.events(short)
        self.assertEqual((await resumed.run(short))["state"], "COMPLETE")
        self.assertEqual(reopened.events(short), completed)
        print("Real SQLite re-opened a reviewed task under its profile context ceiling without replay or scope drift")

    async def test_unfit_prompt_never_reaches_the_provider(self):
        provider = ScriptedProvider({0: (ModelEvent("text", "not reached"), ModelEvent("done"))})
        ledger, runner = self.engine({"small": provider}, {"small": 512})
        key = ledger.create("é" * 300, profile="small", workspace=self.work.identity())
        self.assertEqual((await runner.run(key))["state"], "FAILED")
        self.assertEqual(provider.observations, [])
        self.assertFalse(any(e["kind"].startswith("tool_") for e in ledger.events(key)))
        self.assertEqual(list(self.work.root.iterdir()), [])

    async def test_runtime_byte_ceiling_does_not_override_separate_wire_token_options(self):
        requests = []

        def transport(body):
            requests.append(body)
            return [json.dumps({"done": True, "message": {"content": "synthetic"}})]

        provider = OllamaProvider("fixture-only", transport=transport)
        ledger, runner = self.engine({"wire": provider}, {"wire": 512})
        key = ledger.create("Run the local transport fixture.", profile="wire", workspace=self.work.identity())
        self.assertEqual((await runner.run(key))["state"], "COMPLETE")
        self.assertEqual(len(requests), 1)
        self.assertLessEqual(size(requests[0]["messages"]), 512)
        self.assertEqual(requests[0]["options"], {"num_ctx": 8000, "num_predict": 2000})
        self.assertEqual(list(self.work.root.iterdir()), [])
