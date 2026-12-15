"""OpenAI-compatible chat completions on literal loopback: strict parsing, pairing, a real round trip."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenteck.cli import build_runtime, open_seat_scopes
from xenteck.models import ProviderLimit, Settings
from xenteck.ollama import _wire_name
from xenteck.openai_compat import DEFAULT_PORT, OpenAICompatProvider, parse, wire_messages
from xenteck.workspace import Workspace

WRITE = _wire_name("file.write")


def reply(message):
    return json.dumps({"choices": [{"index": 0, "message": message}]})


class Peer:
    """A synthetic OpenAI-compatible server: one tool call, then an answer."""

    def __init__(self):
        self.requests = []

    async def serve(self, reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        size = int(next(line.split(":")[1] for line in lines if line.lower().startswith("content-length")))
        body = json.loads(await reader.readexactly(size))
        self.requests.append((lines[0], [line.split(":")[0].lower() for line in lines[1:] if line], body))
        if len(self.requests) == 1:
            out = reply({"role": "assistant", "content": None, "tool_calls": [{"id": "x", "type": "function",
                         "function": {"name": WRITE, "arguments": json.dumps({"path": "o.txt", "text": "hi\n"})}}]})
        else:
            out = reply({"role": "assistant", "content": "done"})
        data = out.encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                     b"Connection: close\r\n\r\n" % len(data) + data)
        await writer.drain()
        writer.close()


class OpenAICompat(unittest.TestCase):
    def test_strict_reply_parsing(self):
        names = {WRITE: "file.write"}
        events = list(parse(reply({"content": "thinking", "tool_calls": [{"function": {
            "name": WRITE, "arguments": "{\"path\": \"a\", \"text\": \"b\"}"}}]}), names))
        self.assertEqual([e.kind for e in events], ["text", "tool", "done"])
        self.assertEqual((events[1].call.name, events[1].call.arguments), ("file.write", {"path": "a", "text": "b"}))
        self.assertEqual([e.kind for e in parse(reply({"content": None}), names)], ["done"])
        self.assertEqual(list(parse(reply({"tool_calls": [{"function": {"name": "nope", "arguments": ""}}]}),
                                    names))[0].call.name, "unknown")
        for bad in ('{"error": {"message": "x"}}', '{"choices": []}', "[]", reply("text"),
                    reply({"content": 3}), reply({"tool_calls": {}}),
                    reply({"tool_calls": [{"function": {"name": WRITE, "arguments": {"path": "a"}}}]}),
                    reply({"tool_calls": [{"function": {"name": WRITE, "arguments": "[1]"}}]}),
                    reply({"tool_calls": [{"function": {"name": WRITE, "arguments": "{\"a\":1,\"a\":2}"}}]}),
                    reply({"tool_calls": [{"function": {"name": WRITE, "arguments": "{\"a\": NaN}"}}]}),
                    '{"choices": [{"message": {"content": "a"}}], "choices": []}', "x" * (1_048_577)):
            with self.assertRaises(ValueError, msg=bad[:80]):
                list(parse(bad, names))

    def test_every_tool_result_answers_its_own_call(self):
        history = wire_messages([
            {"role": "system", "content": "s"}, {"role": "user", "content": "u"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"name": "file.read", "arguments": {"path": "a"}}, {"name": "file.read", "arguments": {"path": "b"}}]},
            {"role": "tool", "name": "file.read", "content": "A"}, {"role": "tool", "name": "file.read", "content": "B"},
            {"role": "assistant", "content": "", "tool_call": {"name": "file.write", "arguments": {"path": "c"}}},
            {"role": "tool", "name": "file.write", "content": "C"}])
        self.assertEqual([(m["role"], m.get("tool_call_id")) for m in history],
                         [("system", None), ("user", None), ("assistant", None), ("tool", "call_2_0"),
                          ("tool", "call_2_1"), ("assistant", None), ("tool", "call_5_0")])
        self.assertEqual(json.loads(history[2]["tool_calls"][1]["function"]["arguments"]), {"path": "b"})
        with self.assertRaises(ValueError):
            wire_messages([{"role": "tool", "name": "x", "content": "orphan"}])

    def test_a_task_completes_through_a_loopback_openai_compatible_server(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "work").mkdir()
            peer = Peer()

            async def main():
                server = await asyncio.start_server(peer.serve, "127.0.0.1", 0)
                port = server.sockets[0].getsockname()[1]
                try:
                    ledger, engine = build_runtime(root / "s.sqlite", Workspace(root / "work"), "local-model",
                                                   model_port=port, seat_budget="open", model_protocol="openai")
                    task = ledger.create("write o.txt", profile="local", max_turns=4,
                                         scopes=("files:read", *open_seat_scopes(engine)), workspace=engine.workspace)
                    return await engine.run(task)
                finally:
                    server.close()
                    await server.wait_closed()

            row = asyncio.run(main())
            self.assertEqual(row["state"], "COMPLETE")
            self.assertEqual((root / "work" / "o.txt").read_text(), "hi\n")
        (first, headers, body), (_, _, second) = peer.requests
        self.assertEqual(first, "POST /v1/chat/completions HTTP/1.1")
        self.assertNotIn("authorization", headers)
        self.assertEqual((body["model"], body["stream"]), ("local-model", False))
        self.assertIn(WRITE, [tool["function"]["name"] for tool in body["tools"]])
        answered = second["messages"][-1]
        self.assertEqual((answered["role"], answered["tool_call_id"]), ("tool", second["messages"][-2]["tool_calls"][0]["id"]))
        print("A seat task completed through an OpenAI-compatible server on loopback with no API key")

    def test_window_limit_defaults_and_choices(self):
        provider = OpenAICompatProvider("m", context_tokens=4096)
        self.assertEqual(provider.port, DEFAULT_PORT)
        huge = [{"role": "user", "content": "x" * 60_000}]

        async def drain():
            return [e async for e in provider.generate(huge, [], Settings(profile="local", context_units=100_000,
                                                                                    output_units=4_000))]
        with self.assertRaises(ProviderLimit):
            asyncio.run(drain())
        with TemporaryDirectory() as folder:
            ws = Workspace(Path(folder))
            with self.assertRaises(ValueError):
                build_runtime(Path(folder).parent / f"{Path(folder).name}.sqlite", ws, "m", model_protocol="grpc")
            with self.assertRaises(ValueError):
                build_runtime(Path(folder).parent / f"{Path(folder).name}-2.sqlite", ws, None, model_protocol="openai")


if __name__ == "__main__":
    unittest.main()
