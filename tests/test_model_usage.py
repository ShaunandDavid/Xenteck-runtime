"""Time and token counts of every model call, with per-task totals (run plan v7 item 13, B3).

Each model call the engine makes for a task, a turn or a summary of older turns, records one
`model_usage` event: its wall time on the bench and the token counts the model server reported.
A count the server did not report stays null; nothing is estimated. Totals reach the task's
status (command line and `GET /tasks/{id}`) and the task history (`GET /task-history`).
"""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from xenteck import model_usage
from xenteck.cli import build_runtime, open_seat_scopes, status
from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProfileLimits, ProviderRegistry, ScriptedProvider, ToolCall, Usage, checked_event
from xenteck import ollama, openai_compat
from xenteck.ollama import _wire_name
from xenteck.policy import Broker, OPEN_SEAT
from xenteck.seat_summary import KIND as SUMMARY, REQUEST, SCOPE as SUMMARY_SCOPE
from xenteck.task_history import page
from xenteck.workspace import Workspace

try:
    from fastapi.testclient import TestClient
    from xenteck.api import create_app
except ImportError:
    TestClient = None
try:
    from xenteck.tui_history import _row as history_row
except ImportError:
    history_row = None

PASS_LINE = ("Time and token counts: every model call of a task recorded its wall time and the token counts its "
             "server reported (Ollama's prompt_eval_count and eval_count, the OpenAI-compatible usage block); a "
             "count the server did not report stayed null; a failed call and a summary call were counted too; "
             "the model never saw the counts; and each task's totals reached its status, the web API and the "
             "task history.")

OPEN = ("files:read", "files:write", OPEN_SEAT)
WRITE = _wire_name("file.write")


def usage_events(ledger, task):
    return [e for e in ledger.events(task) if e["kind"] == model_usage.KIND]


class Paced:
    """A fixture model: each turn may wait, then yields its script; a turn of None raises."""

    def __init__(self, turns, summary=None):
        self.turns, self.summary, self.seen, self.real = turns, summary, [], 0

    async def generate(self, messages, tools, settings):
        self.seen.append(list(messages))
        if self.summary is not None and messages[-1] == {"role": "user", "content": REQUEST}:
            for item in self.summary:
                yield item
            return
        turn, self.real = self.turns[self.real], self.real + 1
        delay, script = turn
        await asyncio.sleep(delay)
        if script is None:
            raise ValueError("the fixture model failed")
        for item in script:
            yield item


class Counts(unittest.TestCase):
    """The adapters read the counts their servers report, and nothing else."""

    def frames(self, *frames):
        return [json.dumps(frame).encode() for frame in frames]

    def test_ollama_counts_come_from_the_final_frame_only(self):
        names = {WRITE: "file.write"}
        events = list(ollama.parse(self.frames(
            {"message": {"content": "a"}, "done": False, "prompt_eval_count": 999, "eval_count": 999},
            {"message": {"content": "b"}, "done": True, "prompt_eval_count": 31, "eval_count": 7}), names))
        self.assertEqual([e.kind for e in events], ["text", "text", "done"])
        self.assertEqual(events[-1].usage, Usage(prompt_tokens=31, output_tokens=7))
        self.assertIsNone(list(ollama.parse(self.frames({"message": {}, "done": True}), names))[-1].usage)
        # A prompt Ollama served from its cache may come without prompt_eval_count.
        self.assertEqual(list(ollama.parse(self.frames({"done": True, "eval_count": 5}), names))[-1].usage,
                         Usage(prompt_tokens=None, output_tokens=5))
        for bad in ("31", -1, 3.0, True, None, [1], 2 ** 40):
            ended = list(ollama.parse(self.frames({"done": True, "prompt_eval_count": bad, "eval_count": 2}), names))
            self.assertEqual(ended[-1].usage, Usage(prompt_tokens=None, output_tokens=2), bad)

    def test_openai_counts_come_from_the_usage_block(self):
        names = {WRITE: "file.write"}

        def reply(**extra):
            return json.dumps({"choices": [{"message": {"content": "done"}}]} | extra)

        self.assertEqual(list(openai_compat.parse(reply(usage={"prompt_tokens": 12, "completion_tokens": 5,
                                                               "total_tokens": 17}), names))[-1].usage,
                         Usage(prompt_tokens=12, output_tokens=5))
        self.assertIsNone(list(openai_compat.parse(reply(), names))[-1].usage)
        for odd in ("12", [12], None, {"prompt_tokens": -3, "completion_tokens": 1.5}):
            self.assertIsNone(list(openai_compat.parse(reply(usage=odd), names))[-1].usage, odd)

    def test_only_a_finished_reply_carries_counts_and_they_are_checked(self):
        self.assertEqual(checked_event(ModelEvent("done", usage=Usage(3, None))), ModelEvent("done", usage=Usage(3, None)))
        self.assertEqual(checked_event(ModelEvent("done")), ModelEvent("done"))
        for bad in (ModelEvent("text", "x", usage=Usage(1, 1)),
                    ModelEvent("tool", call=ToolCall("file.read", {}), usage=Usage(1, 1)),
                    ModelEvent("done", usage=Usage(-1, None)), ModelEvent("done", usage=Usage("1", None)),
                    ModelEvent("done", usage=Usage(True, None)), ModelEvent("done", usage=Usage(None, 2 ** 40)),
                    ModelEvent("done", usage={"prompt_tokens": 1})):
            with self.assertRaises(ValueError, msg=repr(bad)):
                checked_event(bad)


class EngineCounts(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()
        self.ws = Workspace(self.work)

    def engine(self, provider, **limits):
        registry = ProviderRegistry({"fixture": provider},
                                    profile_limits={"fixture": ProfileLimits(**limits)} if limits else None)
        return Engine(Ledger(self.root / "ledger.sqlite"), registry, Broker(self.ws.specs()),
                      workspace=self.ws.identity())

    def start(self, engine, prompt="build it", scopes=OPEN):
        return engine.ledger.create(prompt, scopes=scopes, workspace=self.ws.identity(), profile="fixture",
                                    max_turns=50)

    def test_every_turn_records_its_time_and_counts_before_its_answer(self):
        seat = Paced([
            (0.15, (ModelEvent("tool", call=ToolCall("file.write", {"path": "a.txt", "text": "a"})),
                    ModelEvent("done", usage=Usage(prompt_tokens=100, output_tokens=10)))),
            (0.0, (ModelEvent("text", "finished"), ModelEvent("done"))),
        ])
        engine = self.engine(seat)
        task = self.start(engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        events = engine.ledger.events(task)
        calls = [e["payload"] for e in events if e["kind"] == model_usage.KIND]
        self.assertEqual([(c["purpose"], c["turn"], c["outcome"], c["prompt_tokens"], c["output_tokens"])
                          for c in calls], [("turn", 1, "answered", 100, 10), ("turn", 2, "answered", None, None)])
        self.assertGreaterEqual(calls[0]["seconds"], 0.15)
        self.assertLess(calls[0]["seconds"], 30)
        for index, event in enumerate(events):
            if event["kind"] == model_usage.KIND:
                self.assertEqual(events[index + 1]["kind"], "assistant")  # recorded with the turn it timed
        totals = status(engine.ledger, task)["usage"]
        self.assertEqual({k: totals[k] for k in ("model_calls", "prompt_tokens", "output_tokens", "tokens_complete")},
                         {"model_calls": 2, "prompt_tokens": 100, "output_tokens": 10, "tokens_complete": False})
        self.assertEqual(totals["seconds"], round(sum(c["seconds"] for c in calls), 3))
        self.assertEqual(totals, model_usage.totals(events))
        # The counts are the operator's record, never part of what the model is shown.
        for messages in seat.seen:
            self.assertNotIn("prompt_tokens", json.dumps(messages))
            self.assertNotIn(model_usage.KIND, json.dumps(messages))

    def test_a_failed_call_is_counted_and_a_failure_before_any_call_is_not(self):
        engine = self.engine(Paced([(0.1, None)]))
        task = self.start(engine)
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "FAILED")
        self.assertEqual(status(engine.ledger, task)["failure"], "provider failed: ValueError")
        [call] = [e["payload"] for e in usage_events(engine.ledger, task)]
        self.assertEqual((call["purpose"], call["turn"], call["outcome"], call["prompt_tokens"], call["output_tokens"]),
                         ("turn", 1, "failed", None, None))
        self.assertGreaterEqual(call["seconds"], 0.1)
        kinds = [e["kind"] for e in engine.ledger.events(task)]
        self.assertEqual(kinds.index(model_usage.KIND) + 1, kinds.index("failure"))
        self.assertEqual(status(engine.ledger, task)["usage"]["model_calls"], 1)
        # A prompt too large for the window fails before any request: no call, no record, no totals.
        small = self.engine(Paced([(0.0, (ModelEvent("text", "never"), ModelEvent("done")))]), context_bytes=512)
        other = self.start(small, prompt="x" * 2_000)
        self.assertEqual(asyncio.run(small.run(other))["state"], "FAILED")
        self.assertEqual(usage_events(small.ledger, other), [])
        self.assertNotIn("usage", status(small.ledger, other))

    def test_a_summary_call_is_counted_as_a_summary_and_is_not_a_turn(self):
        writes = [(0.0, (ModelEvent("tool", call=ToolCall("file.write", {"path": f"f{n}.txt", "text": str(n) * 600})),
                         ModelEvent("done", usage=Usage(50, 5)))) for n in range(8)]
        seat = Paced([*writes, (0.0, (ModelEvent("text", "finished"), ModelEvent("done", usage=Usage(60, 6))))],
                     summary=(ModelEvent("text", "SUMMARY: wrote the early files"),
                              ModelEvent("done", usage=Usage(70, 7))))
        engine = self.engine(seat, context_bytes=6_000)
        task = self.start(engine, scopes=(*OPEN, SUMMARY_SCOPE))
        row = asyncio.run(engine.run(task))
        self.assertEqual(row["state"], "COMPLETE")
        events = engine.ledger.events(task)
        calls = [e["payload"] for e in events if e["kind"] == model_usage.KIND]
        summaries = [c for c in calls if c["purpose"] == "summary"]
        turns = [c for c in calls if c["purpose"] == "turn"]
        self.assertTrue(summaries)
        self.assertEqual(len(turns), row["turns"])  # a summary request is not a model turn
        self.assertEqual([c["turn"] for c in turns], list(range(1, row["turns"] + 1)))
        self.assertEqual({(c["prompt_tokens"], c["output_tokens"], c["outcome"]) for c in summaries},
                         {(70, 7, "answered")})
        for index, event in enumerate(events):
            if event["kind"] == model_usage.KIND and event["payload"]["purpose"] == "summary":
                self.assertEqual(events[index + 1]["kind"], SUMMARY)
        totals = model_usage.totals(events)
        self.assertEqual((totals["model_calls"], totals["prompt_tokens"], totals["output_tokens"],
                          totals["tokens_complete"]),
                         (len(calls), 50 * 8 + 60 + 70 * len(summaries), 5 * 8 + 6 + 7 * len(summaries), True))


class Server:
    """A synthetic local model server on loopback, answering each request from a list."""

    def __init__(self, replies, content_type="application/json"):
        self.replies, self.requests = list(replies), []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, body))
                data = outer.replies[len(outer.requests) - 1]
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_address[1]
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(10)


def ollama_reply(message, prompt=None, output=None):
    frame = {"model": "local-model", "message": {"role": "assistant"} | message, "done": True}
    if prompt is not None:
        frame |= {"prompt_eval_count": prompt, "eval_count": output}
    return json.dumps(frame).encode() + b"\n"


def openai_reply(message, usage=None):
    reply = {"choices": [{"index": 0, "message": {"role": "assistant"} | message, "finish_reason": "stop"}]}
    if usage is not None:
        reply["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1], "total_tokens": sum(usage)}
    return json.dumps(reply).encode()


class RoundTrip(unittest.TestCase):
    """Real servers on loopback, the real adapters and engine, the real status, API and history."""

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.work = self.root / "work"
        self.work.mkdir()

    def test_openai_compatible_counts_reach_the_status_and_the_task_history(self):
        write = {"content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {
            "name": WRITE, "arguments": json.dumps({"path": "o.txt", "text": "hi\n"})}}]}
        with Server([openai_reply(write, (120, 11)), openai_reply({"content": "done"}, (140, 3)),
                     openai_reply(write), openai_reply({"content": "done"})]) as server:
            ledger, engine = build_runtime(self.root / "s.sqlite", Workspace(self.work), "local-model",
                                           model_port=server.port, model_protocol="openai")
            counted = ledger.create("write o.txt", profile="local", max_turns=4,
                                    scopes=("files:read", *open_seat_scopes(engine)), workspace=engine.workspace)
            self.assertEqual(asyncio.run(engine.run(counted))["state"], "COMPLETE")
            silent = ledger.create("write o.txt again", profile="local", max_turns=4,
                                   scopes=("files:read", *open_seat_scopes(engine)), workspace=engine.workspace)
            self.assertEqual(asyncio.run(engine.run(silent))["state"], "COMPLETE")
        self.assertEqual([path for path, _ in server.requests], ["/v1/chat/completions"] * 4)
        totals = status(ledger, counted)["usage"]
        self.assertEqual((totals["model_calls"], totals["prompt_tokens"], totals["output_tokens"],
                          totals["tokens_complete"]), (2, 260, 14, True))
        unknown = status(ledger, silent)["usage"]
        self.assertEqual((unknown["model_calls"], unknown["prompt_tokens"], unknown["output_tokens"],
                          unknown["tokens_complete"]), (2, None, None, False))
        items = {item["id"]: item for item in page(ledger, workspace=engine.workspace, secret=b"k" * 32)["items"]}
        self.assertEqual(items[counted]["usage"], totals)
        self.assertEqual(items[silent]["usage"], unknown)
        if history_row is not None:  # the terminal history view shows the same totals
            self.assertIn("model calls: 2  time: ", history_row(items[counted]))
            self.assertIn("tokens in: 260  out: 14", history_row(items[counted]))
            self.assertIn("tokens in: unknown  out: unknown", history_row(items[silent]))
        for _, body in server.requests:
            self.assertNotIn("prompt_tokens", json.dumps(body["messages"]))

    @unittest.skipIf(TestClient is None, "optional API dependencies not installed")
    def test_ollama_counts_reach_the_web_api_and_its_task_history(self):
        write = {"content": "", "tool_calls": [{"function": {"name": WRITE,
                                                             "arguments": {"path": "o.txt", "text": "hi\n"}}}]}
        token = "fixture-token-" * 4
        headers = {"Authorization": f"Bearer {token}"}
        with Server([ollama_reply(write, 40, 9), ollama_reply({"content": "done"}, 52, 4)],
                    content_type="application/x-ndjson") as server:
            client = TestClient(create_app(self.root / "api.sqlite", self.work, token, model="local-model",
                                           allowed_hosts=("testserver",), seat={"model_port": server.port}))
            created = client.post("/tasks", headers=headers, json={"prompt": "write o.txt", "open_seat": True})
            self.assertEqual(created.status_code, 201, created.text)
            key = created.json()["id"]
            self.assertNotIn("usage", created.json())
            ran = client.post(f"/tasks/{key}/resume", headers=headers)
            self.assertEqual(ran.status_code, 200, ran.text)
        self.assertEqual([path for path, _ in server.requests], ["/api/chat"] * 2)
        self.assertEqual((self.work / "o.txt").read_text(), "hi\n")
        shown = client.get(f"/tasks/{key}", headers=headers).json()
        self.assertEqual(shown["state"], "COMPLETE")
        totals = shown["usage"]
        self.assertEqual((totals["model_calls"], totals["prompt_tokens"], totals["output_tokens"],
                          totals["tokens_complete"]), (2, 92, 13, True))
        self.assertGreater(totals["seconds"], 0)
        history = client.get("/task-history", headers=headers).json()["items"]
        self.assertEqual([(item["id"], item["usage"]) for item in history], [(key, totals)])
        events = client.get(f"/tasks/{key}/events", headers=headers)
        self.assertEqual(events.status_code, 200)
        self.assertIn(model_usage.KIND, events.text)
        print(PASS_LINE)


if __name__ == "__main__":
    unittest.main()
