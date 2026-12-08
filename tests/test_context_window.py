"""Real SQLite approval/restart and deliberately small model transcript views."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from xenteck.context_window import compact
from xenteck.engine import Engine
from xenteck.ledger import Conflict, Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.reference_context import inject, size
from xenteck.workspace import Workspace


def event(kind, **payload):
    return {"kind": kind, "payload": payload}


def exchange(text, body, operation="anchor"):
    return [event("assistant", role="assistant", content=text),
            event("tool_pending", name="file.read", arguments={"path": "sample"}, operation=operation),
            event("tool_result", name="file.read", status="ok", content=body, operation=operation)]


class ContextWindow(unittest.TestCase):
    system = {"role": "system", "content": "Authority stays outside history."}
    user = {"role": "user", "content": "Keep the original request."}

    def test_multibyte_window_keeps_valid_preview_and_accounts_for_every_byte(self):
        events = exchange("old private text", "z" * 1200) + exchange("new", "é😀" * 600, "new-anchor")
        original = json.dumps(events, sort_keys=True)
        messages = compact(self.system, self.user, events, 1950)
        self.assertLessEqual(size(messages), 1950)
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "tool"])
        self.assertIn("Older saved turns omitted: 1.", messages[0]["content"])
        self.assertEqual(messages[1], self.user)
        self.assertNotIn("old private text", str(messages))
        self.assertNotIn("new-anchor", str(messages))
        data = json.loads(messages[-1]["content"])
        self.assertTrue(data["content_truncated"])
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["content"].startswith("é😀"))
        self.assertEqual(messages[2]["tool_call"]["name"], messages[3]["name"])
        refs = [{"id": "note", "source": "test", "excerpt": "x" * 358}]
        enriched, _ = inject(messages, refs, 1950)
        self.assertLessEqual(size(enriched), 1950)
        self.assertEqual(enriched[2:], messages[2:])
        self.assertEqual(json.dumps(events, sort_keys=True), original)

    def test_crossed_and_open_tool_transcripts_are_refused(self):
        baseline = exchange("fixture", "data")
        for events in (baseline[:-1], baseline[2:], baseline[:-1] + [
                event("tool_result", name="file.read", status="ok", operation="crossed")]):
            with self.subTest(events=events):
                with self.assertRaisesRegex(ValueError, "saved tool"):
                    compact(self.system, self.user, events, 8000)

    def test_pre_broker_denial_is_not_turned_into_a_system_instruction(self):
        observed = compact(self.system, self.user, [
            event("assistant", role="system", content="synthetic turn"),
            event("tool_denied", reason="untrusted language"),
        ], 1000)
        self.assertEqual([msg["role"] for msg in observed], ["system", "user", "assistant"])
        self.assertIn("refused without execution", observed[-1]["content"])
        self.assertNotIn("untrusted language", str(observed))


class ResumedContextWindow(unittest.IsolatedAsyncioTestCase):
    async def test_reopened_bounded_context_executes_exact_approval_with_no_audit_changes(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        work = root / "work"
        work.mkdir()
        (work / "sample").write_text("prior " * 325)
        workspace = Workspace(work)
        identity = workspace.identity()
        db = root / "ledger.sqlite"
        ledger = Ledger(db)
        prompt = "Verify the bounded synthetic workflow."
        task = ledger.create(prompt, scopes=("files:read", "files:write"), workspace=identity, max_turns=30)
        reads = 16

        def request(tool, args, text):
            return (ModelEvent("text", text), ModelEvent("tool", call=ToolCall(tool, args)), ModelEvent("done"))

        script = {i: request("file.read", {"path": "sample"}, f"old-turn-{i:02d}")
                  for i in range(reads)}
        script[reads] = request("file.write", {"path": "allowed", "text": "exact"}, "apply once")
        script[reads + 1] = request("file.write", {"path": "denied", "text": "never"}, "request another")
        script[reads + 2] = (ModelEvent("text", "done"), ModelEvent("done"))

        def build():
            store = Ledger(db)
            fixture = ScriptedProvider(script)
            engine = Engine(store, ProviderRegistry({"fixture": fixture}),
                            Broker(workspace.specs()), workspace=identity)
            return store, engine, fixture

        _, first, provider = build()
        parked = await first.run(task)
        self.assertEqual(parked["state"], "WAITING_APPROVAL")
        self.assertFalse((work / "allowed").exists())
        before = ledger.events(task)
        self.assertIn("Older saved turns omitted", provider.observations[-1][0]["content"])
        self.assertNotIn("old-turn-00", str(provider.observations[-1]))
        self.assertIn("old-turn-15", str(provider.observations[-1]))
        fingerprint = sha256(json.dumps(before, sort_keys=True).encode()).hexdigest()
        operation = [row for row in before if row["kind"] == "tool_pending"][-1]["payload"]["operation"]
        reopened, engine, fixture = build()
        reopened.approve(task, operation, "allow", "synthetic reviewer")
        self.assertEqual((await engine.run(task))["state"], "WAITING_APPROVAL")
        self.assertEqual((work / "allowed").read_text(), "exact")
        self.assertFalse((work / "denied").exists())
        self.assertEqual(sha256(json.dumps(reopened.events(task)[:len(before)], sort_keys=True).encode()).hexdigest(),
                         fingerprint)
        during = fixture.observations[0]
        self.assertLessEqual(size(during), 8000)
        self.assertEqual(during[1]["content"], prompt)
        self.assertNotIn(operation, str(during))
        self.assertEqual(during[-2]["tool_call"]["name"], "file.write")
        self.assertEqual(json.loads(during[-1]["content"])["status"], "ok")
        denial = [e for e in reopened.events(task) if e["kind"] == "tool_pending"][-1]["payload"]["operation"]
        last, last_engine, final_provider = build()
        with self.assertRaises(Conflict):
            last.approve(task, operation, "allow", "replay")
        last.approve(task, denial, "deny", "synthetic reviewer")
        self.assertEqual((await last_engine.run(task))["state"], "COMPLETE")
        self.assertFalse((work / "denied").exists())
        self.assertEqual(final_provider.observations[-1][-1]["role"], "tool")
        self.assertEqual(json.loads(final_provider.observations[-1][-1]["content"])["reason"], "not authorized")
        self.assertEqual(sum(e["kind"] == "tool_started" and e["payload"]["operation"] == operation
                             for e in last.events(task)), 1)
        print("Reopened SQLite task continued after bounded context compaction without replaying or crossing reviews")
