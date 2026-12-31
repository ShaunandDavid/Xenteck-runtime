"""Hosted seats, Anthropic protocol (run plan v9, item 21, D3): Anthropic's Messages API as a second hosted protocol.

Everything here runs against stand-in HTTPS servers on loopback, each with its own certificate made for the test,
and a made-up key. No real provider is called and no real key exists anywhere in this test. The transport rules
(the profile's host only, port 443, TLS verified for that name, public addresses only, no redirect, the hold's last
look before the request is written) are the ones item 19 proved for the OpenAI-compatible protocol; they are shared
code, and these tests prove them again through the Anthropic adapter.

Pass line: "Hosted seat, Anthropic protocol: the same task and tool calls passed against a stand-in; keys, refusals,
caps and the hold behaved as in items 19 and 20."

It is printed once, at the end of this module, when every test that proves a part has passed in the same run.
"""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

import xenteck
from xenteck import anthropic_messages, hosted
from xenteck.cli import build_runtime, status
from xenteck.models import ModelEvent, ProviderRefused, ToolCall, Usage
from xenteck.workspace import Workspace

from test_hosted_seats import (FAKE_DOCKER, IMAGE, PUBLIC, SHELL, WRAPPER, WRITE, Ed25519PrivateKey, Lab, StandIn,
                               certificate, failure)

PASS_LINE = ("Hosted seat, Anthropic protocol: the same task and tool calls passed against a stand-in; keys, refusals, "
             "caps and the hold behaved as in items 19 and 20.")
MODEL = "stand-in-claude"
ENDPOINT = "https://provider.test/v1/messages"
PARTS = set()
ALL_PARTS = {"request", "reply", "ran", "refused", "capped", "held"}


def tearDownModule():
    if PARTS == ALL_PARTS:
        print(PASS_LINE)


def message(content, stop_reason, usage=None):
    """One reply in the Messages API's form."""
    return {"id": "msg_standin", "type": "message", "role": "assistant", "model": MODEL, "content": content,
            "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 10} if usage is None else usage}


def tool_use(ident, name, arguments):
    return {"type": "tool_use", "id": ident, "name": name, "input": arguments}


def anthropic_lab(root, **changes):
    """Item 19's lab with the operator's profile switched to the Anthropic protocol."""
    lab = Lab(root)
    lab.profile = lab.write_profile("anthropic.json", ENDPOINT, protocol="anthropic", model=MODEL, **changes)
    return lab


class AnthropicStandIn(StandIn):
    """Item 19's stand-in, plus mode "status": read the request, then answer an error status with an error body
    in the Messages API's form."""

    def __init__(self, key, cert, *, code=401, **options):
        super().__init__(key, cert, **options)
        self.code = code

    async def serve(self, reader, writer):
        if self.mode != "status":
            return await super().serve(reader, writer)
        self.connections += 1
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            headers = {name.strip().lower(): value.strip() for name, _, value in
                       (line.partition(":") for line in lines[1:] if line)}
            body = json.loads(await reader.readexactly(int(headers.get("content-length", "0"))))
            self.requests.append((lines[0], headers, body))
            data = json.dumps({"type": "error", "error": {"type": "authentication_error",
                                                          "message": "stand-in provider text"}}).encode()
            writer.write(b"HTTP/1.1 %d Error\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                         b"Connection: close\r\n\r\n" % (self.code, len(data)) + data)
            await writer.drain()
        finally:
            writer.close()


class AnthropicWire(unittest.TestCase):
    """The adapter's own translation, with no network: history to request body, reply to model events."""

    def test_history_and_tools_become_a_messages_request(self):
        call = {"name": "file.write", "arguments": {"path": "a.txt", "text": "hi"}}
        history = [{"role": "system", "content": "the brief"}, {"role": "user", "content": "write a.txt"},
                   {"role": "assistant", "content": "", "tool_calls": [call, {"name": "shell.run",
                                                                             "arguments": {"command": "ls"}}]},
                   {"role": "tool", "name": "file.write", "content": '{"status": "ok"}'},
                   {"role": "tool", "name": "shell.run", "content": '{"status": "ok", "content": "a.txt"}'},
                   {"role": "assistant", "content": "done"},
                   {"role": "user", "content": "use the tools"}]
        tools = [{"name": "file.write", "description": "Write a file.", "parameters": {
            "type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}]
        body = anthropic_messages.request(MODEL, history, tools, 2000, hosted.plain_name)
        self.assertEqual(set(body), {"model", "max_tokens", "system", "messages", "tools"})
        self.assertEqual((body["model"], body["max_tokens"], body["system"]), (MODEL, 2000, "the brief"))
        self.assertEqual(body["tools"], [{"name": WRITE, "description": "Write a file.",
                                          "input_schema": tools[0]["parameters"]}])
        turns = body["messages"]
        self.assertEqual([t["role"] for t in turns], ["user", "assistant", "user", "assistant", "user"])
        self.assertEqual(turns[0]["content"], [{"type": "text", "text": "write a.txt"}])
        ids = [block["id"] for block in turns[1]["content"]]
        self.assertEqual(turns[1]["content"], [tool_use(ids[0], WRITE, call["arguments"]),
                                               tool_use(ids[1], SHELL, {"command": "ls"})])
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(turns[2]["content"], [
            {"type": "tool_result", "tool_use_id": ids[0], "content": '{"status": "ok"}'},
            {"type": "tool_result", "tool_use_id": ids[1], "content": '{"status": "ok", "content": "a.txt"}'}])
        self.assertEqual(turns[3]["content"], [{"type": "text", "text": "done"}])
        self.assertEqual(turns[4]["content"], [{"type": "text", "text": "use the tools"}])
        # Without tools the field is left out; a tool result followed by the runtime's own words stays one user
        # turn with the results first.
        tail = [*history[:5], {"role": "user", "content": "summarize"}]
        body = anthropic_messages.request(MODEL, tail, [], 100)
        self.assertNotIn("tools", body)
        self.assertEqual([b["type"] for b in body["messages"][-1]["content"]],
                         ["tool_result", "tool_result", "text"])
        # Histories the protocol cannot carry are refused here, before anything is sent.
        for bad, words in (([history[1]], "instructions"),
                           ([history[0], history[1], {"role": "system", "content": "x"}], "instructions"),
                           ([*history[:3], history[3]], "no result"),
                           ([history[0], history[1], history[3]], "no matching call"),
                           ([*history[:3], {"role": "user", "content": "x"}, *history[3:5]], "no result"),
                           ([*history[:6]], "ends with the model's own turn")):
            with self.assertRaises(ValueError, msg=bad) as caught:
                anthropic_messages.request(MODEL, bad, [], 100)
            self.assertIn(words, str(caught.exception))
        PARTS.add("request")

    def test_replies_become_model_events(self):
        names = {WRITE: "file.write"}
        raw = json.dumps(message([{"type": "thinking", "thinking": "", "signature": "s"},
                                  {"type": "text", "text": "Writing it."},
                                  tool_use("toolu_1", WRITE, {"path": "a.txt", "text": "hi"}),
                                  tool_use("toolu_2", "xt_unknown", {})], "tool_use",
                                 {"input_tokens": 100, "cache_creation_input_tokens": 5,
                                  "cache_read_input_tokens": 15, "output_tokens": 30})).encode()
        self.assertEqual(list(anthropic_messages.parse(raw, names)), [
            ModelEvent("text", "Writing it."), ModelEvent("tool", call=ToolCall("file.write", {"path": "a.txt", "text": "hi"})),
            ModelEvent("tool", call=ToolCall("unknown", {})), ModelEvent("done", usage=Usage(120, 30))])
        for stop in ("end_turn", "stop_sequence"):
            self.assertEqual(list(anthropic_messages.parse(json.dumps(message(
                [{"type": "text", "text": "All done."}], stop)), names)),
                [ModelEvent("text", "All done."), ModelEvent("done", usage=Usage(100, 10))])
        # Counts the provider did not report stay unknown, never zero.
        self.assertEqual(list(anthropic_messages.parse(json.dumps(message([], "end_turn", {"output_tokens": 3})),
                                                       names)), [ModelEvent("done", usage=Usage(None, 3))])
        # Malformed or contradictory replies are refused, never half-used.
        good = message([{"type": "text", "text": "x"}], "end_turn")
        for bad in ('{"type": "message", "type": "message"}', json.dumps(good | {"type": "error"}),
                    json.dumps(good | {"role": "user"}), json.dumps(good | {"stop_reason": None}),
                    json.dumps(good | {"stop_reason": "something_new"}),
                    json.dumps(good | {"content": [{"type": "image"}]}),
                    json.dumps(good | {"content": [tool_use("t", WRITE, {})]}),
                    json.dumps(good | {"stop_reason": "tool_use"}),
                    json.dumps(good | {"content": [tool_use("t", WRITE, ["not", "an", "object"])],
                                       "stop_reason": "tool_use"}),
                    json.dumps(good | {"content": [{"type": "text", "text": 5}]}),
                    '{"type": "message", "usage": {"input_tokens": NaN}}'):
            with self.assertRaises(ValueError, msg=bad):
                list(anthropic_messages.parse(bad, names))
        # A reply the provider stopped short is never used: its tool calls do not run, its text is not taken as
        # the answer, the reason is named, and the provider's counts still reach the record.
        for stop, words in (("max_tokens", "output limit"), ("model_context_window_exceeded", "context window"),
                            ("refusal", "declined"), ("pause_turn", "paused")):
            raw = json.dumps(message([tool_use("t", WRITE, {"path": "a"})], stop,
                                     {"input_tokens": 50, "output_tokens": 7}))
            with self.assertRaises(ProviderRefused) as caught:
                list(anthropic_messages.parse(raw, names))
            self.assertIn(words, str(caught.exception))
            self.assertIn(stop, str(caught.exception))
            self.assertTrue(caught.exception.sent)
            self.assertEqual(caught.exception.usage, Usage(50, 7))
        # At the output limit what arrived is kept, not thrown away: the words it had said, and of a call it was
        # in the middle of, the name and the input as far as it came. That call is never run, whole-looking or not.
        for blocks, text, cut in (
                ([{"type": "text", "text": "Half an ans"}], "Half an ans", None),
                ([{"type": "text", "text": "Writing."}, tool_use("t", WRITE, {"path": "a"})], "Writing.", ("file.write", '{"path": "a"}')),
                ([{"type": "tool_use", "id": "t", "name": WRITE, "cut": '{"path": "r.md", "text": "# Rep'}], "",
                 ("file.write", '{"path": "r.md", "text": "# Rep')),
                ([{"type": "tool_use", "id": "t", "name": WRITE, "input": {}}], "", ("file.write", ""))):
            with self.assertRaises(anthropic_messages.ReplyCut) as caught:
                list(anthropic_messages.parse(json.dumps(message(blocks, "max_tokens", {"input_tokens": 5, "output_tokens": 9})), names))
            self.assertEqual((caught.exception.text, caught.exception.cut, caught.exception.usage), (text, cut, Usage(5, 9)))
        # A call before the last one is whole and still is not run: the step as a whole was cut.
        with self.assertRaises(anthropic_messages.ReplyCut):
            list(anthropic_messages.parse(json.dumps(message([tool_use("a", WRITE, {"path": "a"}), tool_use("b", WRITE, {"path": "b"})],
                                                             "max_tokens")), names))
        # A call cut short with any other ending is still refused as a reply that makes no sense.
        with self.assertRaises(ValueError):
            list(anthropic_messages.parse(json.dumps(message([{"type": "tool_use", "id": "t", "name": WRITE, "cut": "{"}], "tool_use")), names))
        PARTS.add("reply")


class AnthropicSeat(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = anthropic_lab(Path(self.folder.name))

    def tearDown(self):
        self.folder.cleanup()

    def test_the_same_task_and_tool_calls_pass_against_a_stand_in(self):
        """Item 19's task, through the real CLI in its own process, with the Anthropic protocol."""
        lab = self.lab
        key, cert = certificate(lab.cert_dir, "provider.test")
        standin = StandIn(key, cert, secret=lab.secret, replies=[
            message([tool_use("toolu_a", WRITE, {"path": "hosted.txt", "text": "written through the hosted seat\n"}),
                     tool_use("toolu_b", SHELL, {"command": "env > env-seen.txt; echo the seat tool ran"})],
                    "tool_use", {"input_tokens": 100, "cache_read_input_tokens": 20, "output_tokens": 30}),
            message([{"type": "text", "text": "Wrote hosted.txt and ran the shell."}], "end_turn",
                    {"input_tokens": 200, "output_tokens": 12})])
        bindir = lab.root / "bin"
        bindir.mkdir()
        docker_log = lab.root / "docker.jsonl"
        (bindir / "docker").write_text(FAKE_DOCKER.format(python=sys.executable, log=str(docker_log)))
        (bindir / "docker").chmod(0o755)
        import socket
        daemon = socket.socket(socket.AF_UNIX)
        daemon.bind(str(lab.root / "docker.sock"))
        self.addCleanup(daemon.close)
        stop = standin.thread()
        self.addCleanup(stop)
        argv = ["--db", str(lab.root / "state.sqlite"), "--workspace", str(lab.work), "--seat-budget", "open",
                "--shell-image", IMAGE, "--hosted-profile", str(lab.profile), "--hosted-keys", str(lab.keys),
                "--hosted", "start", "--open-seat", "Write hosted.txt, then run env in the shell"]
        config = {"argv": argv, "addresses": [PUBLIC], "port": standin.port, "cafile": str(cert),
                  "socket": str(lab.root / "docker.sock")}
        source = str(Path(xenteck.__file__).resolve().parents[1])
        env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "PYTHONUNBUFFERED"}}
        env.update(PATH=f"{bindir}:{env.get('PATH', '/usr/bin:/bin')}", PYTHONPATH=source)
        done = subprocess.run([sys.executable, "-c", WRAPPER, json.dumps(config)], env=env, cwd=lab.root,
                              capture_output=True, timeout=120)
        out, err = done.stdout.decode(), done.stderr.decode()
        self.assertEqual(done.returncode, 0, err[-2000:])
        result = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(result["state"], "COMPLETE", out)
        self.assertEqual(result["profile"], hosted.PROFILE)
        seat = {key: value for key, value in result["seat"].items() if key != "caps"}
        self.assertEqual(seat, {"seat": "HOSTED", "provider": "standin", "model": MODEL, "protocol": "anthropic",
                                "host": "provider.test"})
        # The provider's own counts, cache reads included in the prompt side: 100 + 20 + 200 and 30 + 12.
        self.assertEqual((result["usage"]["prompt_tokens"], result["usage"]["output_tokens"]), (320, 42))

        # What reached the stand-in: the profile's path and host, the key in the protocol's own header and nowhere
        # else, the pinned API version, the brief as the system prompt, the tools with their input schemas.
        self.assertEqual(len(standin.requests), 2)
        for line, headers, body in standin.requests:
            self.assertEqual(line, "POST /v1/messages HTTP/1.1")
            self.assertEqual(headers["host"], "provider.test")
            self.assertEqual(headers["x-api-key"], lab.secret)
            self.assertNotIn("authorization", headers)
            self.assertEqual(headers["anthropic-version"], "2026-10-21")  # the documented value, 2026-12-17
            self.assertEqual(headers["content-type"], "application/json")
            self.assertEqual(body["model"], MODEL)
            self.assertIn("Model: hosted. You are stand-in-claude at the provider standin", body["system"])
            self.assertNotIn("system", [turn["role"] for turn in body["messages"]])
            self.assertTrue(body["tools"] and all(set(tool) <= {"name", "description", "input_schema"}
                                                  for tool in body["tools"]))
            self.assertIn("file_write", [tool["name"] for tool in body["tools"]])  # the plain name (plan v11 item 36)
        # The second request carries the calls and their results as Messages API blocks, results answering the
        # calls by id, in order, right after them.
        turns = standin.requests[1][2]["messages"]
        uses = [block for block in turns[-2]["content"] if block["type"] == "tool_use"]
        results = turns[-1]["content"]
        self.assertEqual([(u["name"], u["input"]) for u in uses], [
            (WRITE, {"path": "hosted.txt", "text": "written through the hosted seat\n"}),
            (SHELL, {"command": "env > env-seen.txt; echo the seat tool ran"})])
        self.assertEqual([r["type"] for r in results], ["tool_result", "tool_result"])
        self.assertEqual([r["tool_use_id"] for r in results], [u["id"] for u in uses])
        self.assertEqual(json.loads(results[0]["content"])["status"], "ok")
        self.assertIn("the seat tool ran", json.loads(results[1]["content"])["content"])
        self.assertEqual((lab.work / "hosted.txt").read_text(), "written through the hosted seat\n")

        # The record: the HOSTED mark before the first call, the tool results, no key anywhere.
        ledger, _ = build_runtime(lab.root / "state.sqlite", Workspace(lab.work), None)
        task = result["id"]
        events = ledger.events(task)
        kinds = [e["kind"] for e in events]
        self.assertLess(kinds.index(hosted.SEAT_EVENT), kinds.index("model_usage"))
        ran = [e["payload"] for e in events if e["kind"] == "tool_result"]
        self.assertEqual([(r["name"], r["status"]) for r in ran], [("file.write", "ok"), ("shell.run", "ok")])
        self.assertNotIn(lab.secret, json.dumps(events))
        self.assertNotIn(lab.secret, json.dumps(status(ledger, task)))
        seen = (lab.work / "env-seen.txt").read_text()
        self.assertIn("HOME=/tmp", seen)
        self.assertNotIn(lab.secret, seen)
        self.assertNotIn(lab.secret, docker_log.read_text())
        self.assertEqual(standin.hits, [])
        self.assertNotIn(lab.secret, out + err)
        self.assertNotIn(lab.secret, " ".join(argv) + json.dumps(config))
        self.assertEqual(lab.leaked(), [])
        print("A hosted-seat task on the Anthropic protocol ran the same tool calls through a stand-in HTTPS provider "
              "with a made-up key, sent only in x-api-key, and the key was found nowhere else")
        PARTS.add("ran")

    def test_refused_as_in_item_19(self):
        lab = self.lab
        key, cert = certificate(lab.cert_dir, "provider.test")
        other_key, other_cert = certificate(lab.cert_dir, "other.test")
        elsewhere_key, elsewhere_cert = certificate(lab.cert_dir, "elsewhere.test")
        refusals = {}

        async def main():
            good = StandIn(key, cert, replies=[message([{"type": "text", "text": "hi"}], "end_turn")])
            impostor = StandIn(other_key, other_cert, replies=[message([{"type": "text", "text": "hi"}], "end_turn")])
            redirecting = StandIn(key, cert, mode="redirect", location="https://elsewhere.test/v1/messages")
            elsewhere = StandIn(elsewhere_key, elsewhere_cert, replies=[message([], "end_turn")])
            unkeyed = AnthropicStandIn(key, cert, mode="status", code=401)
            cut = StandIn(key, cert, replies=[message([tool_use("t", WRITE, {"path": "cut.txt"})], "max_tokens",
                                                      {"input_tokens": 900, "output_tokens": 2000})])
            servers = (good, impostor, redirecting, elsewhere, unkeyed, cut)
            for server in servers:
                await server.start()
            try:
                cases = {"plain http": dict(hosted_profile=str(lab.write_profile(
                             "http.json", "http://provider.test/v1/messages", protocol="anthropic")), hosted=True),
                         "missing key": dict(hosted_profile=str(lab.write_profile(
                             "nokey.json", ENDPOINT, protocol="anthropic", key_name="absent")), hosted=True),
                         "no caps": dict(hosted_profile=str(lab.write_profile(
                             "nocaps.json", ENDPOINT, protocol="anthropic", caps={})), hosted=True),
                         "missing hosted flag": dict(hosted_profile=str(lab.profile))}
                for name, options in cases.items():
                    try:
                        build_runtime(lab.root / f"{name}.sqlite", Workspace(lab.work), None,
                                      hosted_keys=str(lab.keys), hosted_network=lab.network(good.port, cert), **options)
                        refusals[name] = None
                    except ValueError as exc:
                        refusals[name] = str(exc)
                dialed = []
                for name, network in (("private address", lab.network(good.port, cert, ["10.20.30.40"], dialed)),
                                      ("wrong host", lab.network(impostor.port, cert)),
                                      ("redirect", lab.network(redirecting.port, cert)),
                                      ("key refused", lab.network(unkeyed.port, cert)),
                                      ("cut short", lab.network(cut.port, cert))):
                    ledger, engine = lab.runtime(network, db=f"{name}.sqlite")
                    task = lab.task(ledger, engine)
                    row = await engine.run(task)
                    events = ledger.events(task)
                    usage = [e["payload"] for e in events if e["kind"] == "model_usage"]
                    why = failure(ledger, task) or next((e["payload"]["reason"] for e in events
                                                         if e["kind"] == hosted.STOP_EVENT), "")
                    refusals[name] = (row["state"], why, usage, lab.secret in json.dumps(events))
                return dialed, servers
            finally:
                for server in servers:
                    await server.stop()

        dialed, (good, impostor, redirecting, elsewhere, unkeyed, cut) = asyncio.run(main())
        self.assertIn("plain http is refused", refusals["plain http"] or "")
        self.assertIn("no key named absent", refusals["missing key"] or "")
        self.assertIn("needs caps", refusals["no caps"] or "")
        self.assertIn("pass --hosted", refusals["missing hosted flag"] or "")
        self.assertEqual(refusals["private address"][:3], (
            "FAILED", "provider failed: HostedRefused: the provider's host provider.test resolves to an address "
                      "that is not public; nothing was sent", []))
        self.assertEqual(dialed, [])
        self.assertEqual(good.connections, 0)
        self.assertEqual(refusals["wrong host"][:3], (
            "FAILED", "provider failed: HostedRefused: the server is not provider.test: its certificate is not valid "
                      "for that name; nothing was sent", []))
        self.assertEqual(impostor.requests, [])
        self.assertEqual(refusals["redirect"][:2], (
            "FAILED", "provider failed: HostedRefused: the provider at provider.test answered with a redirect, "
                      "which is never followed; nothing was sent anywhere else"))
        self.assertEqual(len(redirecting.requests), 1)
        self.assertEqual(elsewhere.connections, 0)
        # A key the provider refuses is named as that, and the provider's own words are not recorded; the task
        # waits in the named state for the operator's fix (plan v11 item 37; until then it ended FAILED).
        self.assertEqual(refusals["key refused"][:2], (
            hosted.STOPPED, "the provider at provider.test refused the key (HTTP 401)"))
        self.assertEqual(unkeyed.requests[0][1]["x-api-key"], lab.secret)
        # A reply cut at the output limit runs none of its tool calls, says why, and its counts are kept.
        state, code, usage, _ = refusals["cut short"]
        self.assertEqual((state, code), ("FAILED", "provider failed: StepCut: the model hit its length limit in the middle of a "
                                                   "step, so the step was not run; ask it to go on in smaller steps"))
        self.assertEqual([(u["outcome"], u["prompt_tokens"], u["output_tokens"]) for u in usage],
                         [("failed", 900, 2000)])
        self.assertFalse((lab.work / "cut.txt").exists())
        self.assertFalse([name for name, value in refusals.items() if type(value) is tuple and value[3]])
        self.assertFalse([text for text in refusals.values() if type(text) is str and lab.secret in text])
        self.assertEqual(lab.leaked(), [])
        print("On the Anthropic protocol: plain http, a server that is not the named host, a redirect to another "
              "host, a private address, a missing key, a profile without caps and a missing --hosted flag were each "
              "refused; a refused key and a reply cut at its output limit were named; none recorded the key")
        PARTS.add("refused")

    def test_caps_as_in_item_20(self):
        if not hasattr(hosted, "CAPPED"):
            self.skipTest("item 20's caps have not landed on this branch")
        root = Path(self.folder.name) / "caps"
        root.mkdir()
        lab = anthropic_lab(root, caps={"tokens_per_task": 150, "tokens_per_day": 300})
        key, cert = certificate(lab.cert_dir, "provider.test")

        async def main():
            standin = StandIn(key, cert, replies=[
                message([tool_use("toolu_a", WRITE, {"path": "capped.txt", "text": "first call\n"})], "tool_use",
                        {"input_tokens": 120, "output_tokens": 40}),
                message([{"type": "text", "text": "Wrote capped.txt."}], "end_turn",
                        {"input_tokens": 190, "output_tokens": 22})])
            await standin.start()
            try:
                ledger, engine = lab.runtime(lab.network(standin.port, cert))
                first = lab.task(ledger, engine, "write capped.txt")
                stopped = await engine.run(first)
                stop = status(ledger, first)
                again = await engine.run(first)  # resuming without a raise sends nothing
                hosted.raise_cap(ledger, first, 1000, "uid:test")
                finished = await engine.run(first)
                second = lab.task(ledger, engine, "say hello")
                day = await engine.run(second)
                return (ledger, standin, first, second, stopped, stop, again, finished, day)
            finally:
                await standin.stop()

        ledger, standin, first, second, stopped, stop, again, finished, day = asyncio.run(main())
        # The task stopped at its own cap, in the named state, before its second call, with the provider's counts.
        self.assertEqual(stopped["state"], hosted.CAPPED)
        self.assertEqual(again["state"], hosted.CAPPED)
        self.assertEqual(stop["seat"]["protocol"], "anthropic")
        self.assertEqual((stop["cap_reached"]["cap"], stop["cap_reached"]["used"], stop["cap_reached"]["limit"]),
                         ("task", 160, 150))
        self.assertEqual((stop["usage"]["prompt_tokens"], stop["usage"]["output_tokens"]), (120, 40))
        # It went on only after the operator raised its cap.
        self.assertEqual(finished["state"], "COMPLETE")
        self.assertEqual((lab.work / "capped.txt").read_text(), "first call\n")
        # The provider's day cap (160 + 212 of 300 tokens) stopped a second task before it sent anything.
        self.assertEqual(day["state"], hosted.CAPPED)
        self.assertEqual(status(ledger, second)["cap_reached"]["cap"], "day")
        self.assertEqual(len(standin.requests), 2)
        self.assertNotIn(lab.secret, json.dumps(ledger.events(first) + ledger.events(second)))
        print("On the Anthropic protocol a task stopped at its token cap in the named state, went on only after the "
              "operator raised it, and the provider's day cap stopped a second task before it sent anything")
        PARTS.add("capped")

    @unittest.skipIf(Ed25519PrivateKey is None, "the approval extra is not installed")
    def test_a_hold_closes_the_call(self):
        from xenteck.governance import ControlCommand, GovernanceHeld, HoldCoordinator
        lab = self.lab
        key, cert = certificate(lab.cert_dir, "provider.test")
        control = lab.root / "control"
        control.mkdir(mode=0o700)
        keys = [Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()]
        system = "c" * 32
        gate = HoldCoordinator.initialize(control / "hold.sqlite", system,
                                          *(k.public_key().public_bytes_raw() for k in keys))

        def signed(action, detail, signer):
            current = gate.open_generation()["generation"]
            command = ControlCommand(system, current, action, detail, uuid4().hex, int(time.time()) + 45)
            return command, keys[signer].sign(command.signable())

        async def main():
            standin = StandIn(key, cert, mode="hang")
            await standin.start()
            try:
                ledger, engine = lab.runtime(lab.network(standin.port, cert), governance=gate, model_seconds=20)
                task = lab.task(ledger, engine)
                runner = asyncio.create_task(engine.run(task))
                deadline = time.monotonic() + 20
                while not standin.holding.is_set() and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                self.assertTrue(standin.holding.is_set(), "the call never reached the stand-in")
                held_at = time.monotonic()
                gate.submit(*signed("trigger", "threshold_reached", 0))
                with self.assertRaises(GovernanceHeld):
                    await asyncio.wait_for(runner, 15)
                deadline = time.monotonic() + 5
                while not standin.closed and time.monotonic() < deadline:
                    await asyncio.sleep(0.02)
                with self.assertRaises(GovernanceHeld):
                    await engine.run(task)
                return ledger, task, standin, held_at
            finally:
                await standin.stop()

        async def late():
            standin = StandIn(key, cert, replies=[message([{"type": "text", "text": "too late"}], "end_turn")])
            await standin.start()
            try:
                base = lab.network(standin.port, cert)

                async def resolver(host):
                    gate.submit(*signed("trigger", "threshold_reached", 0))
                    return await base.resolver(host)
                network = hosted.Network(resolver=resolver, dial=base.dial, cafile=base.cafile)
                ledger, engine = lab.runtime(network, db="late.sqlite", governance=gate, model_seconds=20)
                task = lab.task(ledger, engine)
                with self.assertRaises(GovernanceHeld):
                    await engine.run(task)
                return standin
            finally:
                await standin.stop()

        ledger, task, standin, held_at = asyncio.run(main())
        self.assertEqual(len(standin.closed), 1, "the bench did not close the held call")
        self.assertLess(standin.closed[0] - held_at, 5)
        self.assertEqual((standin.connections, len(standin.requests)), (1, 1))
        self.assertEqual(standin.requests[0][0], "POST /v1/messages HTTP/1.1")
        self.assertNotIn(lab.secret, json.dumps(ledger.events(task)))
        for lease in gate.open_generation()["blocking"]:
            if lease["status"] == "unverified":
                gate.submit(*signed("reconcile", lease["id"] + ":" + "d" * 64, 1))
        gate.submit(*signed("clear", "human_clearance", 1))
        quiet = asyncio.run(late())
        self.assertEqual(quiet.requests, [])
        self.assertEqual(lab.leaked(), [])
        print("On the Anthropic protocol a hold closed a call the provider was holding open; a hold that landed just "
              "before a request was written stopped it unsent; a run while held sent nothing")
        PARTS.add("held")


if __name__ == "__main__":
    unittest.main()
