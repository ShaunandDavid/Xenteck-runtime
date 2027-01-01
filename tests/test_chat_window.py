"""The tryout version's core (run plan v11, items 36 to 41): conversations, any model, free inside.

Everything runs against a stand-in HTTPS provider on loopback with a made-up key; no real provider is
called. The chat window's routes are driven over HTTP exactly as the page drives them.
"""
import asyncio
from datetime import date
import json
import os
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest import mock

try:
    import httpx
    import uvicorn
    from xenteck import chat_api
    from xenteck.api import create_app
except ImportError:
    httpx = None

from test_hosted_seats import PUBLIC, StandIn, certificate, files_with, reply
from xenteck import conversation, hosted, tryout
from xenteck.gateway import ANY, GatewaySettings, list_entry
from xenteck.models import ToolCall
from xenteck.policy import FIRST, OPEN_SEAT, SPARE, Broker, ToolSpec, asked_for, more_spec
from xenteck.seat_agents import CALLER
from xenteck.shell_tool import ShellTool
from xenteck.workspace import Workspace

HOST = "provider.test"
USAGE = {"prompt_tokens": 120, "completion_tokens": 30, "cost": 0.0125}


def said(text):
    return reply({"role": "assistant", "content": text}, USAGE)


def called(*calls, text=None):
    return reply({"role": "assistant", "content": text, "tool_calls": [
        {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
        for n, (name, arguments) in enumerate(calls)]}, USAGE)


class Pieces:
    """An answer sent as it is written (server-sent events): each item is an event's JSON, raw bytes, a pause
    (seconds, or an Event to wait for), or an exception, which closes the connection there."""

    def __init__(self, *items):
        self.items = items


class Provider(StandIn):
    """StandIn whose reply list may hold a (status, headers, body), Pieces, or a function of the request body
    that returns any of them. `hung_up` counts the calls the bench closed in the middle of an answer."""
    hung_up = 0

    async def write_pieces(self, answer, reader, writer):
        gone = asyncio.create_task(reader.read())  # returns when the bench closes its side
        try:
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
                         b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n")
            for item in answer.items:
                if isinstance(item, Exception):
                    writer.transport.abort()
                    return
                if isinstance(item, (threading.Event, float)):
                    end = time.monotonic() + (item if type(item) is float else 60)
                    while not gone.done() and time.monotonic() < end and not (type(item) is not float and item.is_set()):
                        await asyncio.sleep(0.01)
                    if gone.done():
                        self.hung_up += 1
                        return
                    continue
                data = item if type(item) is bytes else b"data: " + json.dumps(item).encode() + b"\n\n"
                writer.write(b"%x\r\n" % len(data) + data + b"\r\n")
                await writer.drain()
            writer.write(b"0\r\n\r\n")
            await writer.drain()
        finally:
            gone.cancel()

    async def serve(self, reader, writer):
        self.connections += 1
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
            headers = dict((n.strip().lower(), v.strip()) for n, _, v in (line.partition(":") for line in head[1:] if line))
            raw = await reader.readexactly(int(headers.get("content-length", "0")))
            body = json.loads(raw) if raw else None
            self.requests.append((head[0], headers, body))
            status, extra, answer = 200, {}, None
            sent = headers.get("authorization", "").removeprefix("Bearer ") or headers.get("x-api-key", "")
            if self.keys is not None and sent not in self.keys:
                status, answer = 401, {"error": {"message": f"Incorrect API key provided: {sent}"}}
            elif head[0].startswith("GET "):
                scripted = self.pages.get(head[0].split()[1])
                if scripted:  # a page with answers of its own, in turn; the last one stays
                    answer = scripted.pop(0) if len(scripted) > 1 else scripted[0]
                    if type(answer) is tuple:
                        status, extra, answer = answer
                else:
                    answer = (self.painters if "/images/models" in head[0] else self.filmers if "/videos/models" in head[0]
                              else self.catalog if "/models" in head[0] else {"data": {"limit": 10, "limit_remaining": 9.5, "usage": 0.5}})
            else:
                answer = self.replies.pop(0) if self.replies else said("Nothing more to say.")
                if callable(answer):
                    answer = await asyncio.to_thread(answer, body)
                if type(answer) is Pieces:
                    return await self.write_pieces(answer, reader, writer)
                if type(answer) is tuple:
                    status, extra, answer = answer
            data = answer if type(answer) is bytes else json.dumps(answer).encode()
            lines = [f"HTTP/1.1 {status} X", "Content-Type: " + ("video/mp4" if type(answer) is bytes else "application/json"), f"Content-Length: {len(data)}",
                     "Connection: close", *(f"{k}: {v}" for k, v in extra.items())]
            writer.write("\r\n".join(lines).encode() + b"\r\n\r\n" + data)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    keys = None  # the keys it takes; None: any
    painters = {"data": []}
    filmers = {"data": []}
    pages = {}  # a GET address -> its answers in turn (the stand-in for a job that is looked at until it is done)
    catalog = {"data": [
        {"id": "maker/one", "name": "Maker: One", "context_length": 200000, "supported_parameters": ["tools"],
         "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
        {"id": "maker/two", "name": "Maker: Two", "context_length": 100000, "supported_parameters": ["tools"],
         "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "maker/mute", "name": "No tools", "supported_parameters": ["temperature"]}, {"id": "bad id"}, 7]}


class Window:
    """The operator's server with the chat window on, a stand-in provider behind it, and a client."""

    def __init__(self, root, replies=(), **seat):
        self.root = Path(root)
        self.secret = "made-up-" + secrets.token_hex(16)
        key, cert = certificate(self.root / "cert", HOST)
        self.provider = Provider(key, cert, replies=replies)
        self.stop_provider = self.provider.thread()
        (self.root / "work").mkdir()
        config = self.root / "config"
        config.mkdir(mode=0o700)
        self.keys, profile = config / "keys.json", config / "profile.json"
        profile.write_text(json.dumps(tryout.OPENROUTER | {
            "endpoint": f"https://{HOST}/api/v1/chat/completions", "model": "maker/one"} | seat.pop("profile", {})))
        profile.chmod(0o600)
        tryout.save_key("openrouter", path=self.keys, ask=lambda prompt: self.secret, out=lambda text: None)

        async def resolver(host):
            return [PUBLIC]
        network = hosted.Network(resolver=resolver, dial=lambda a, p: ("127.0.0.1", self.provider.port), cafile=str(cert))
        self.token = secrets.token_urlsafe(48)
        window = {"can": ["files"]} | {name: seat.pop(name) for name in ("hearing", "projects") if name in seat}
        app = create_app(str(self.root / "state.sqlite"), str(self.root / "work"), self.token, chat=window,
                         seat={"seat_budget": "open", "tryout": True, "hosted": True, "hosted_profile": str(profile),
                               "hosted_keys": str(self.keys), "hosted_network": network} | seat)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", access_log=False))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.http = httpx.Client(base_url=self.url, headers={"authorization": "Bearer " + self.token}, trust_env=False,
                                 timeout=20)

    def close(self):
        self.http.close()
        self.server.should_exit = True
        self.thread.join(15)
        self.stop_provider()

    def post(self, path, **body):
        answer = self.http.post(path, json=body)
        if answer.status_code >= 400:
            raise AssertionError((answer.status_code, answer.text))
        return answer.json()

    def until(self, key, ready, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            view = self.http.get(f"/chats/{key}").json()
            if ready(view):
                return view
            time.sleep(0.03)
        raise AssertionError(view)

    def rest(self, key):
        return self.until(key, lambda view: not view["working"])


def kinds(view, kind):
    return [item for item in view["items"] if item["type"] == kind]


@unittest.skipIf(httpx is None, "the api and test-api extras are not installed")
class ChatWindow(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.windows = []

    def tearDown(self):
        for window in self.windows:
            window.close()
        self.folder.cleanup()

    def window(self, *replies, **seat):
        root = Path(self.folder.name) / str(len(self.windows))
        root.mkdir()
        self.windows.append(Window(root, replies, **seat))
        return self.windows[-1]

    def test_a_conversation_goes_on_with_its_history_files_and_costs(self):
        window = self.window(called(("file_write", {"path": "one.txt", "text": "first"}), text="On it."), said("Made it."),
                             called(("file_read", {"path": "one.txt"})), said("It says first."))
        view = window.post("/chats", text="Make one.txt that says first")
        key = view["id"]
        view = window.rest(key)
        self.assertEqual(view["state"], conversation.WAITING)
        self.assertEqual([item["text"] for item in kinds(view, "model")], ["On it.", "Made it."])
        # The first message is item 0: a page that already has it does not get it again on its next look.
        self.assertEqual([len(kinds(window.http.get(f"/chats/{key}?after={n}").json(), "you")) for n in (-1, 0)], [1, 0])
        self.assertEqual((window.root / "work" / "one.txt").read_text(), "first")
        window.post(f"/chats/{key}/messages", text="What does it say?")
        view = window.rest(key)
        self.assertEqual(kinds(view, "model")[-1]["text"], "It says first.")
        self.assertEqual([item["text"] for item in kinds(view, "you")], ["Make one.txt that says first", "What does it say?"])
        # A poll while the first answer is still coming asks from 0: the first message is not sent again.
        self.assertEqual(kinds(window.http.get(f"/chats/{key}", params={"after": 0}).json(), "you")[0]["text"], "What does it say?")
        self.assertAlmostEqual(view["usage"]["cost"], 0.05)
        last = window.provider.requests[-1][2]["messages"]
        self.assertEqual([m["role"] for m in last],
                         ["system", "user", "assistant", "tool", "assistant", "user", "assistant", "tool"])
        self.assertIn("conversation with the operator", last[0]["content"])
        self.assertIn(f"Today is {date.today():%A, %B}", last[0]["content"])
        first = window.provider.requests[0][2]["messages"][0]["content"]
        self.assertRegex(first, r"This conversation began \d{4}-\d\d-\d\d at \d\d:\d\d on the operator's clock \([^)]+, UTC[+-]\d{4}\)")
        self.assertEqual(last[0]["content"], first)  # the same from turn to turn, so what was read can be reused
        self.assertEqual(window.http.get("/chats").json()[0]["title"], "Make one.txt that says first")

    def test_a_message_sent_while_it_works_is_read_at_the_next_step(self):
        gate, seen = threading.Event(), []

        def slow(body):
            gate.wait(10)
            return called(("file_write", {"path": "a.txt", "text": "a"}))

        def after(body):
            seen.append([m["content"] for m in body["messages"] if m["role"] == "user"])
            return said("Both done.")
        window = self.window(slow, after)
        key = window.post("/chats", text="First thing")["id"]
        window.until(key, lambda view: view["working"])
        window.post(f"/chats/{key}/messages", text="Also this")
        self.assertEqual(window.http.get(f"/chats/{key}").json()["waiting"], 1)
        gate.set()
        view = window.rest(key)
        self.assertEqual(seen, [["First thing", "Also this"]])
        self.assertEqual(view["waiting"], 0)
        # One that lands during the final answer starts the next turn by itself.
        gate.clear()
        window.provider.replies = [lambda body: (gate.wait(10), said("Answer one."))[1], said("Answer two.")]
        window.post(f"/chats/{key}/messages", text="Third")
        window.until(key, lambda view: view["working"])
        time.sleep(0.2)
        window.post(f"/chats/{key}/messages", text="Fourth")
        gate.set()
        view = window.until(key, lambda view: not view["working"] and kinds(view, "model")[-1]["text"] == "Answer two.")
        self.assertEqual(window.provider.requests[-1][2]["messages"][-1], {"role": "user", "content": "Fourth"})

    def test_a_long_turn_is_reminded_of_the_job_and_a_new_message_starts_the_count_again(self):
        seen = []

        def last(body):
            seen.append([m["content"] for m in body["messages"] if m["role"] == "user"])
            return said("Done.")
        step = called(("file_list", {"directory": "/workspace"}))
        window = self.window(*[step] * (2 * conversation.EVERY_STEPS), last)
        key = window.post("/chats", text="Find it, then build the page")["id"]
        view = window.rest(key)
        asked, first, second = seen[0]
        self.assertEqual(asked, "Find it, then build the page")
        for text, steps in ((first, 15), (second, 30)):
            self.assertTrue(text.startswith(f'[Runtime reminder, not the operator: {steps} steps so far on this '
                                            'request: "Find it, then build the page"'))
        self.assertIn("If the work is moving, carry on.", first)
        self.assertIn("your very next step must start it", second)  # one that did not help is followed by a firmer one
        self.assertEqual([item["steps"] for item in kinds(view, "reminded")], [15, 30])
        self.assertEqual({item["status"] for item in kinds(view, "result")}, {"ok"})  # /workspace is the folder itself
        self.assertEqual(kinds(view, "refused"), [])
        window.provider.replies = [step] * 14 + [last]
        window.post(f"/chats/{key}/messages", text="Now something else")
        view = window.rest(key)
        self.assertEqual(len(kinds(view, "reminded")), 2)
        self.assertIsNone(conversation.step_back([], "x"))
        long = [{"kind": "assistant", "payload": {}}] * 15
        self.assertLess(len(conversation.step_back(long, "y" * 30_000)[1]["text"]), 1800)

    def test_a_step_cut_at_the_length_limit_is_kept_and_the_model_goes_on_in_smaller_pieces(self):
        """Grandpa, 2026-12-31, after a report written in one step was thrown away unseen: "I at least wanted to
        see the response." What arrived is kept for him; the model is told and goes on without him; a third cut
        on one message ends the turn and asks him."""
        half = '{"path": "report.md", "text": "# Report\\nLine one.\\nHalf of line tw'
        arrived = "# Report\nLine one.\nHalf of line tw"

        def cut(text=None):
            body = reply({"role": "assistant", "content": text, "tool_calls": [
                {"id": "c0", "type": "function", "function": {"name": "file_write", "arguments": half}}]}, USAGE)
            body["choices"][0]["finish_reason"] = "length"
            return body
        window = self.window(cut("Writing it."), called(("file_write", {"path": "report-1.md", "text": "part one"})),
                             said("Done in parts."))
        key = window.post("/chats", text="Write the report")["id"]
        view = window.rest(key)
        self.assertEqual(view["state"], conversation.WAITING)
        (item,) = kinds(view, "cut")
        self.assertEqual((item["tool"], item["arrived"], item["chars"], item["said"]),
                         ("file.write", arrived, len(arrived), "Writing it."))
        self.assertEqual(kinds(view, "model")[-1]["text"], "Done in parts.")
        self.assertEqual((window.root / "work" / "report-1.md").read_text(), "part one")
        self.assertFalse((window.root / "work" / "report.md").exists())  # the cut-off call was never run
        self.assertEqual(len(window.provider.requests), 3)               # and nothing was asked of him in between
        first, second = (window.provider.requests[n][2]["messages"] for n in (0, 1))
        self.assertIn("One step of yours has a length limit", first[0]["content"])  # it was told its limits up front
        self.assertEqual(second[-1]["role"], "user")
        self.assertIn("your last step was cut off at the length limit for one step in the middle of a call to file.write, so that "
                      "call was not run and nothing from it was saved. Do it again in smaller pieces", second[-1]["content"])
        self.assertNotIn("Half of line", json.dumps(second))  # the cut-off call is no part of its history
        self.assertAlmostEqual(view["usage"]["cost"], 0.0375)  # the cut step is paid for and counted
        # Three in a row on one message: sent on twice, then the turn ends, he is told why, and all three are kept.
        window = self.window(cut(), cut(), cut(), said("never asked for"))
        view = window.rest(window.post("/chats", text="Write the report")["id"])
        self.assertEqual((len(kinds(view, "cut")), len(window.provider.requests)), (3, 3))
        self.assertIn("length limit in the middle of a step", kinds(view, "ended")[-1]["reason"])
        self.assertEqual({item["arrived"] for item in kinds(view, "cut")}, {arrived})
        # A cut that cannot be closed into text is shown as it came; plain words cut at the limit stay an answer.
        self.assertEqual(conversation.readable('[1, 2'), '[1, 2')
        self.assertEqual(conversation.readable('{"text": "caf\\u00e'), "caf")
        self.assertEqual(conversation.readable(None), "")
        print("A step cut at the length limit was kept for the operator to read, the model went on in smaller pieces without him, "
              "and a third cut on one message ended the turn and asked him")

    def test_stopping_a_turn_keeps_the_conversation(self):
        gate = threading.Event()
        window = self.window(lambda body: (gate.wait(10), said("Too late."))[1], said("Fresh start."))
        key = window.post("/chats", text="Think long")["id"]
        window.until(key, lambda view: view["working"])
        time.sleep(0.2)
        began = time.monotonic()
        window.post(f"/chats/{key}/stop")
        view = window.rest(key)
        self.assertLess(time.monotonic() - began, 3)
        gate.set()
        self.assertEqual(kinds(view, "ended")[-1]["reason"], conversation.STOPPED)
        window.post(f"/chats/{key}/messages", text="Go on")
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "Fresh start.")

    def test_any_model_one_key(self):
        window = self.window(called(("file_write", {"path": "one.txt", "text": "1"})), said("One done."),
                             called(("file_write", {"path": "two.txt", "text": "2"})), said("Two done."))
        self.assertEqual([m["id"] for m in window.http.get("/chat/models").json()], ["maker/one", "maker/two"])
        self.assertEqual(window.provider.requests[-1][0].split()[:2], ["GET", "/api/v1/models"])
        key = window.post("/chats", text="Write one.txt")["id"]
        window.rest(key)
        window.post(f"/chats/{key}/messages", text="Now two.txt", model="maker/two")
        view = window.rest(key)
        self.assertEqual([kinds(view, "switched")[0]["model"], view["model"]], ["maker/two"] * 2)
        chats = [body for line, _, body in window.provider.requests if line.startswith("POST")]
        self.assertEqual([body["model"] for body in chats], ["maker/one"] * 2 + ["maker/two"] * 2)
        names = [tool["function"]["name"] for tool in chats[0]["tools"]]
        self.assertIn("file_write", names)
        self.assertTrue(all(len(name) <= hosted.MAX_WIRE_NAME and not name.startswith("xt_") for name in names))
        for name in ("one.txt", "two.txt"):
            self.assertTrue((window.root / "work" / name).exists())
        # The key is in the private file and the provider's header, nowhere else.
        self.assertTrue(all(headers["authorization"] == "Bearer " + window.secret
                            for _, headers, _ in window.provider.requests))
        self.assertEqual(files_with(window.root, window.secret), [str(window.keys)])
        self.assertEqual(window.keys.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(window.secret, json.dumps(view) + window.http.get("/chat/setup").text)
        refused = window.http.post("/chats", json={"text": "x", "model": "not a model"})
        self.assertEqual(refused.status_code, 422)

    def test_a_busy_provider_is_asked_again_and_trouble_never_ends_the_conversation(self):
        quick = mock.patch.object(hosted, "BUSY_PAUSES", (0.05, 0.05, 0.05, 0.05))
        quick.start()
        self.addCleanup(quick.stop)
        window = self.window((429, {"Retry-After": "0"}, {"error": {"code": 429, "message": "slow down"}}),
                             (503, {"Retry-After": "0"}, {}), said("Got through."))
        key = window.post("/chats", text="Hello")["id"]
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "Got through.")
        self.assertEqual(len(window.provider.requests), 3)
        window.provider.replies = [(500, {}, {"error": {"message": "broke"}}), said("Back.")]
        window.post(f"/chats/{key}/messages", text="Again")
        view = window.rest(key)
        self.assertIn("HTTP 500", kinds(view, "ended")[-1]["reason"])
        self.assertEqual(len(window.provider.requests), 4)  # it may have been billed: not sent twice
        leak = f"no such model for {window.secret}"
        window.provider.replies = [(404, {}, {"error": {"message": leak}}), (402, {}, {"error": {"message": "add credits"}}),
                                   (429, {"Retry-After": "0"}, {"error": {"message": "You exceeded your current quota"}})]
        for words in ("does not have that model", "no credit left", "used up"):
            window.post(f"/chats/{key}/messages", text="Try")
            view = window.rest(key)
            self.assertIn(words, kinds(view, "ended")[-1]["reason"])
            self.assertNotIn(window.secret, json.dumps(view))
        self.assertEqual(len(window.provider.requests), 7)
        self.assertEqual(view["state"], conversation.WAITING)
        # A full free model, as Grandpa's first call met it: five tries, then a sentence he can act on.
        full = (429, {}, {"error": {"code": 429, "message": "Provider returned error", "metadata": {
            "provider_name": "Maker", "raw": "maker/tiny:free is temporarily rate-limited upstream. Please retry shortly."}}})
        window.provider.replies = [full] * 5
        window.post(f"/chats/{key}/messages", text="Hi", model="maker/tiny:free")
        view = window.rest(key)
        self.assertEqual(len(window.provider.requests), 12)
        self.assertEqual(kinds(view, "ended")[-1]["reason"],
                         "the provider at provider.test is busy (HTTP 429), and stayed busy after 5 tries; free models "
                         "are often full, so pick another model or try again in a minute (it said: this model is "
                         "temporarily rate-limited upstream. Please retry shortly.)")

    def test_a_busy_providers_short_pause_never_shortens_the_runtimes_own(self):
        slept, said = [], []

        async def nap(seconds):
            slept.append(seconds)
            said.append(seat.busy)

        async def busy(body, path=None):
            exc = hosted.HostedBusy("busy")
            exc.wait = waits.pop(0)
            raise exc
        waits = [1, 0, None, 30, 5]
        seat = hosted.HostedOpenAIProvider.__new__(hosted.HostedOpenAIProvider)
        seat.pauses, seat.model, seat._send = hosted.BUSY_PAUSES, "maker/one", busy
        with mock.patch.object(hosted.asyncio, "sleep", nap), self.assertRaisesRegex(hosted.HostedBusy, "after 5 tries$"):
            asyncio.run(seat._local_chat({}))
        self.assertEqual(slept, [2, 5, 10, 30])
        self.assertEqual((said[0], said[-1]), ("maker/one is full right now. Trying again in 2s (try 2 of 5)",
                                               "maker/one is full right now. Trying again in 30s (try 5 of 5)"))
        self.assertIsNone(seat.busy)

    def test_the_window_says_when_a_model_is_full_instead_of_only_working(self):
        with mock.patch.object(hosted, "BUSY_PAUSES", (1.5,)):
            window = self.window((429, {}, {"error": {"message": "slow down"}}), said("Here."))
            key = window.post("/chats", text="Hi")["id"]
            view = window.until(key, lambda view: view.get("busy"))
            self.assertEqual(view["busy"], "maker/one is full right now. Trying again in 1.5s (try 2 of 2)")
            view = window.rest(key)
        self.assertEqual((kinds(view, "model")[-1]["text"], view.get("busy")), ("Here.", None))

    def test_a_tool_that_refuses_says_why_without_this_machines_paths(self):
        window = self.window(called(("file_read", {"path": "../outside"})), said("Right."))
        key = window.post("/chats", text="Read it")["id"]
        view = window.rest(key)
        self.assertEqual(kinds(view, "result")[0]["reason"], "invalid workspace path")
        self.assertIn("invalid workspace path", window.provider.requests[-1][2]["messages"][-1]["content"])
        self.assertEqual(conversation.tool_reason(ValueError("no such file /home/someone/x/y.txt here")),
                         "no such file [path] here")

    def test_a_call_filled_in_wrong_is_put_right_or_explained(self):
        """What Grandpa's first real job showed: refused calls with no reason, tried again and again."""
        (window := self.window(
            called(("agent_inbox", {"wait": "1"})),
            called(("file_read", {"file": "a.txt", "mode": "r"})),
            called(("file_read", {"filename": "a.txt"})),
            called(("no_such_tool", {"x": 1})),
            called(("file_write", {"path": ".env", "text": 5, "why": "a setting"})),
            said("Done.")))
        (window.root / "work" / "a.txt").write_text("one\ntwo\n")
        key = window.post("/chats", text="Read a.txt")["id"]
        view = window.rest(key)
        self.assertEqual(kinds(view, "model")[-1]["text"], "Done.")
        steps = {item["operation"]: item for item in kinds(view, "step")}
        self.assertEqual(len(steps), 5)
        self.assertEqual([(i["status"], steps[i["operation"]]["arguments"], i.get("note")) for i in kinds(view, "result")], [
            ("ok", {"wait": 1}, None), ("ok", {"path": "a.txt"}, "filename was taken as path"),
            ("ok", {"path": ".env", "text": "5"}, "ignored, since this tool does not have them: why")])
        self.assertEqual((window.root / "work" / ".env").read_text(), "5")  # the folder is the model's own
        reasons = [item["reason"] for item in kinds(view, "refused")]
        self.assertEqual(reasons[0], "there is no argument called 'file'; there is no argument called 'mode'; path is "
                                     "missing. file.read takes: path")
        self.assertRegex(reasons[1], r"^there is no tool by that name; the tools are agent\.inbox, .*file\.read, ")
        self.assertTrue(all(item["operation"] in steps for item in kinds(view, "refused")))
        # The model saw its own call and the reason, as a tool's answer.
        shown = window.provider.requests[2][2]["messages"][-2:]
        self.assertEqual(shown[0]["tool_calls"][0]["function"], {"name": "file_read", "arguments": '{"file": "a.txt", "mode": "r"}'})
        self.assertIn("path is missing", shown[1]["content"])

    def test_the_page_and_its_files_need_the_right_door(self):
        window = self.window()
        bare = httpx.Client(base_url=window.url, trust_env=False)
        page = bare.get("/window/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("script-src 'self'", page.headers["content-security-policy"])
        self.assertEqual(bare.get("/window/chat.js").status_code, 200)
        self.assertEqual(bare.get("/window/..%2Fcli.py").status_code, 404)
        for path in ("/chats", "/chat/setup", "/chat/models", "/chat/files"):
            self.assertEqual(bare.get(path).status_code, 401)
        self.assertEqual(bare.get("/window/", headers={"host": "evil.example"}).status_code, 400)
        (window.root / "work" / "made.txt").write_text("hello")
        (window.root / "work" / ".env").write_text("X=1")
        os.symlink("/etc/hostname", window.root / "work" / "sneaky")
        self.assertEqual([f["path"] for f in window.http.get("/chat/files").json()], ["made.txt"])
        got = window.http.get("/chat/file", params={"path": "made.txt"})
        self.assertEqual((got.content, got.headers["content-disposition"]), (b"hello", "attachment"))
        for path in ("sneaky", ".env", "../state.sqlite", "nothing"):
            self.assertEqual(window.http.get("/chat/file", params={"path": path}).status_code, 404)
        bare.close()


    def test_a_model_asks_for_another_tool_and_has_it_from_its_next_step(self):
        async def run(command):
            return {"exit_code": 0, "output": command}
        real = Broker.__init__

        def with_terminal(broker, specs, free=()):
            real(broker, [*specs, ToolSpec("shell.run", "Run", {"command": 99}, "files:read", "allow", run)], free=free)
        with mock.patch.object(Broker, "__init__", with_terminal):
            window = self.window(called(("tools_more", {"need": "find files by name"})),
                                 called(("file_find", {"pattern": "*.txt"})), said("Found it."), said("Still here."))
        (window.root / "work" / "a.txt").write_text("hi")
        key = window.post("/chats", text="Which text files are there?")["id"]
        view = window.rest(key)
        window.post(f"/chats/{key}/messages", text="Thanks")
        window.rest(key)
        lists = [[tool["function"]["name"] for tool in body["tools"]] for _, _, body in window.provider.requests]
        self.assertEqual([("file_find" in names, "tools_more" in names, "file_grep" in names) for names in lists],
                         [(False, True, False)] + [(True, True, False)] * 3)
        self.assertEqual([item["status"] for item in kinds(view, "result")], ["ok", "ok"])
        self.assertIn("a.txt", kinds(view, "result")[1]["text"])

    def test_a_turn_that_ends_during_a_look_never_shows_half_of_it_as_finished(self):
        ended = []
        row = {"state": "RUNNING", "profile": "hosted:m", "created": 1.0, "prompt": "Hi", "turns": 0}
        chats = chat_api.Chats.__new__(chat_api.Chats)
        chats.engine = mock.Mock(writing={"k": mock.Mock(turn=1, text="Half a")})
        chats.ledger = mock.Mock(events=lambda key: [])
        chats.problems = {}
        chats.model_of = lambda row: "m"
        chats.working = lambda key: not ended
        chats.row = lambda key: ended.append(key) or row  # the turn ends just after the record was read
        view = chats.view("k", -1)
        self.assertEqual((view["state"], view["writing"], view["working"]), ("RUNNING", "Half a", True))

    def test_a_built_page_opens_under_an_address_that_is_not_the_windows(self):
        window = self.window()
        work = window.root / "work"
        (work / "site").mkdir()
        (work / "site" / "index.html").write_text("<script src=app.js></script>")
        (work / "site" / "app.js").write_text("1")
        (work / "blob.bin").write_bytes(b"x")
        (work / ".env").write_text("X=1")
        (work / ".git").mkdir()
        (work / ".git" / "a.html").write_text("no")
        os.symlink("/etc/hostname", work / "sneaky.html")
        setup = window.http.get("/chat/setup").json()
        self.assertEqual(setup["show"], "//localhost")
        there = httpx.Client(base_url=window.url.replace("127.0.0.1", "localhost"), trust_env=False,
                             transport=httpx.HTTPTransport(local_address="127.0.0.1"))
        base = "/show/" + setup["show_key"] + "/"
        for path, kind in (("site/index.html", "text/html"), ("site/", "text/html"), ("site/app.js", "text/javascript"),
                           ("blob.bin", "application/octet-stream")):
            got = there.get(base + path)
            self.assertEqual((got.status_code, got.headers["content-type"].split(";")[0]), (200, kind), path)
            self.assertEqual((got.headers["x-content-type-options"], got.headers["referrer-policy"]), ("nosniff", "no-referrer"))
            self.assertNotIn("access-control-allow-origin", got.headers)
            # The page runs in his own browser, outside the wall: it gets its own files and scripts, and no other address.
            policy = dict(part.strip().split(" ", 1) for part in got.headers["content-security-policy"].split(";"))
            self.assertEqual(got.headers["content-security-policy"], chat_api.SHOWN_CSP)
            self.assertEqual(policy["default-src"], "'self' data: blob:")
            self.assertEqual(policy["connect-src"], "'self' data: blob:")
            self.assertEqual((policy["form-action"], policy["base-uri"], policy["object-src"]), ("'self'", "'self'", "'none'"))
            self.assertIn("'unsafe-inline'", policy["script-src"])  # a page in one file still runs
            for name, sources in policy.items():
                self.assertNotRegex(sources, r"\*|https?:|wss?:", name)  # no source is an outside address or any address
        for path in ("sneaky.html", ".env", ".git/a.html", "nothing.html", "%2e%2e/state.sqlite", "site/..%2f..%2fstate.sqlite"):
            self.assertEqual(there.get(base + path).status_code, 404, path)
        self.assertEqual(there.get("/show/wrong/site/index.html").status_code, 404)
        self.assertEqual(there.get("/show/wrong/site/index.html").headers["content-security-policy"], chat_api.SHOWN_CSP)
        self.assertEqual(window.http.get("/window/").headers["content-security-policy"], chat_api.CSP)  # the window keeps its own
        # That address answers nothing of the window's, not even with the code; the window's shows no page.
        code = {"authorization": window.http.headers["authorization"]}
        for path in ("/window/", "/chats", "/chat/setup", "/chat/file?path=blob.bin", "/tasks"):
            self.assertEqual(there.get(path, headers=code).status_code, 404, path)
        self.assertEqual(window.http.get(base + "site/index.html").status_code, 404)
        there.close()


class FreeInside(unittest.TestCase):
    def test_tryout_mode_frees_only_its_own_scopes_and_only_when_on(self):
        async def nothing(**_):
            return None
        specs = [ToolSpec("t." + scope.replace(":", "_").replace("-", "_"), "d", {}, scope, "ask", nothing)
                 for scope in [*sorted(tryout.FREE), "mcp:peer", "forge:publish", "github:gate"]]
        scopes = {OPEN_SEAT, *(spec.scope for spec in specs)}

        def outcomes(broker, scopes):
            return {spec.scope: broker.evaluate(ToolCall(spec.name, {}), scopes)[0].outcome for spec in specs}
        on, off = Broker(specs, free=tryout.FREE), Broker(specs)
        self.assertEqual(outcomes(on, scopes), {scope: "allow" if scope in tryout.FREE else "ask"
                                                for scope in scopes - {OPEN_SEAT}})
        self.assertEqual(set(outcomes(off, scopes).values()), {"ask"})
        self.assertEqual(set(outcomes(on, scopes - {OPEN_SEAT}).values()), {"ask"})  # an open seat only

    def test_a_model_is_not_told_to_wait_for_an_approval_it_does_not_need(self):
        from xenteck.cli import tryout_words
        from xenteck.seat_browser import SeatBrowser
        from xenteck.seat_search import SeatSearch
        from xenteck.seat_web import WebFetch
        specs = [SeatSearch("http://127.0.0.1:8888").spec(), WebFetch().spec(),
                 SeatBrowser(__file__).spec()]
        self.assertTrue(all("the operator approves each" in spec.description for spec in specs))
        for spec in tryout_words(specs):
            self.assertIn("no approval needed, every", spec.description)
            self.assertNotIn("approves", spec.description)

    def test_the_terminals_tmp_lasts_only_where_no_command_can_replace_it(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name in ("work", "home", "home/tmp", "work/tmp", "tmp"):
                (root / name).mkdir(mode=0o700)
            workspace = Workspace(root / "work")

            def shell(**more):
                return ShellTool(workspace, "sha256:" + "b" * 64, docker="/usr/bin/docker", uid=1234, gid=2345,
                                 home=root / "home", whole=True, **more)
            argv = shell(tmp=root / "tmp").argv("x", root, "true")
            self.assertIn(f"type=bind,src={root}/tmp,dst=/tmp,bind-propagation=rprivate", argv)
            self.assertIn("--env=PYTHONPYCACHEPREFIX=/pycache", argv)  # the cache still goes with the container
            # The kept home's programs are found, and last: none there can stand in for the image's own git or python.
            (path,) = [item for item in argv if item.startswith("--env=PATH=")]
            self.assertEqual(path.split("=", 2)[2].split(":")[-1], "/home/seat/.local/bin")
            self.assertEqual(path.split("=", 2)[2].split(":")[0], "/usr/local/sbin")
            self.assertFalse(any(item.startswith("--tmpfs=/tmp") for item in argv))
            self.assertIn("/workspace, /tmp and your home folder last", shell(tmp=root / "tmp").spec().description)
            self.assertTrue(any(item.startswith("--tmpfs=/tmp") for item in shell().argv("x", root, "true")))
            self.assertIn("/tmp does not last", shell().spec().description)
            for place in ("home/tmp", "home", "work/tmp", "work"):
                with self.assertRaises(ValueError):
                    shell(tmp=root / place)
            (root / "link").symlink_to(root / "home")
            with self.assertRaises(ValueError):
                shell(tmp=root / "link")
            # Reading a job without naming one: the newest, and plain words when there is none.
            room, whose = shell(tmp=root / "tmp"), CALLER.set(("task-a", "operation"))
            try:
                with self.assertRaisesRegex(ValueError, "no background job was started. shell.run runs a command"):
                    asyncio.run(room.output())
                for name, owner in (("job-1", "task-a"), ("job-2", "task-a"), ("job-3", "task-b")):
                    room.jobs[name] = mock.Mock(owner=owner, report=lambda name=name: {"output": name})
                self.assertEqual(asyncio.run(room.output()), {"job": "job-2", "output": "job-2"})
                with self.assertRaisesRegex(ValueError, "its jobs: job-1, job-2$"):
                    asyncio.run(room.output("job-3"))  # another task's stays another task's
            finally:
                CALLER.reset(whose)
            # A start empties it; what a link in it points at stays.
            (root / "tmp" / "deep" / "er").mkdir(parents=True)
            (root / "tmp" / "a").write_text("a")
            (root / "home" / "keep").write_text("k")
            (root / "tmp" / "out").symlink_to(root / "home")
            tryout.empty(root / "tmp")
            self.assertEqual(list((root / "tmp").iterdir()), [])
            tryout.empty(root / "link")
            self.assertEqual((root / "home" / "keep").read_text(), "k")

    def test_a_tryout_model_gets_a_short_shelf_and_the_rest_still_works(self):
        async def nothing(**_):
            return None
        names = sorted({*FIRST, *SPARE, "notes.search"})
        specs = [ToolSpec(name, "d", {"path": 9}, "shell:gateway" if name.startswith("shell.") else "files:read", "ask", nothing)
                 for name in names]
        scopes = {OPEN_SEAT, "files:read", "shell:gateway"}
        broker = Broker(specs, free=tryout.FREE)
        shelf = broker.catalog(scopes)
        self.assertEqual([tool["name"] for tool in shelf], [*FIRST, "notes.search"])  # a connected tool is always shown
        # 25 with video.make, which is only there once the operator picked a video model (picture_maker.py).
        self.assertEqual((len(shelf), len(SPARE)), (25, 16))
        self.assertEqual(set(shelf.also), set(SPARE))
        self.assertEqual([tool["name"] for tool in broker.catalog(scopes, {"file.grep"})], [*FIRST, "file.grep", "notes.search"])
        call = hosted.HostedOpenAIProvider.names_of(mock.Mock(wire_name=hosted.plain_name), shelf)
        self.assertEqual((call["file_grep"], call["shell_run"]), ("file.grep", "shell.run"))
        for name in SPARE:
            self.assertEqual(broker.evaluate(ToolCall(name, {"path": "a"}), scopes)[0].outcome, "allow", name)
        # Without the terminal nothing is a double, and outside tryout mode nothing changes.
        for plain, room in ((broker, scopes - {"shell:gateway"}), (Broker(specs), scopes), (broker, scopes - {OPEN_SEAT})):
            self.assertEqual([tool["name"] for tool in plain.catalog(room)],
                             [name for name in names if "shell:gateway" in room or not name.startswith("shell.")])

    def test_what_a_model_asks_for_fits_what_it_gets(self):
        async def nothing(**_):
            return None
        broker = Broker([ToolSpec(name, "about " + name, {"path": 9}, "files:read", "allow", nothing) for name in [*FIRST, *SPARE]])
        more = more_spec(broker).handler
        for need, names in (("rename a file", ["file.move"]), ("I need to delete a note", ["memory.forget"]),
                            ("type into a running program", ["shell.input"]), ("file_grep", ["file.grep"]),
                            ("find files by name", ["file.find"]), ("python.symbols please", ["python.symbols"]),
                            ("remove", []), ("", []), (None, [])):
            got = asyncio.run(more(need))
            self.assertEqual([item["name"] for item in got["added"]], names, need)
            self.assertEqual(set(got.get("there are", SPARE)), set(SPARE))
        self.assertEqual(asyncio.run(more("file.find"))["added"], [{"name": "file.find", "does": "about file.find",
                                                                    "takes": {"path": {"type": "string"}}}])
        for content in ("not json", "[]", '{"added": 3}', '{"added": [{"name": "shell.rm"}]}', None):
            self.assertEqual(asked_for([{"kind": "tool_result", "payload": {"name": "tools.more", "status": "ok", "content": content}}]), set())

    def test_file_tools_take_the_folder_name_the_terminal_shows(self):
        async def nothing(**_):
            return None
        broker = Broker([ToolSpec("file.move", "d", {"source": 99, "destination": 99}, "files:write", "ask", nothing),
                         ToolSpec("file.write", "d", {"path": 99, "text": 99}, "files:write", "ask", nothing),
                         ToolSpec("shell.start", "d", {"path": 99}, "shell:run", "ask", nothing)], free=tryout.FREE)
        scopes = {OPEN_SEAT, "files:write", "shell:run"}

        def path(value, tool="file.write"):
            return broker.tidied(ToolCall(tool, {"path": value} | ({"text": "/workspace/x"} if tool == "file.write" else {})),
                                 scopes)[0].arguments["path"]
        for given, taken in (("/workspace", "."), ("/workspace/", "."), ("/workspace/a/b.txt", "a/b.txt"), ("./a.txt", "a.txt"),
                             ("a/", "a"), ("a.txt", "a.txt"), (".", "."), ("/workspaces/a", "/workspaces/a"),
                             ("/etc/passwd", "/etc/passwd"), ("../a", "../a"), ("/workspace/../a", "../a"),
                             (".hidden", ".hidden"), ("/workspace//etc", "etc")):
            self.assertEqual(path(given), taken, given)
        self.assertEqual(path("/workspace/a", "shell.start"), "/workspace/a")  # only the file tools
        call, notes = broker.tidied(ToolCall("file.write", {"path": "a.txt", "text": "/workspace/x"}), scopes)
        self.assertEqual((call.arguments["text"], notes), ("/workspace/x", []))  # what is written is never touched

    def test_slips_are_put_right_and_the_rest_is_explained(self):
        async def nothing(**_):
            return None
        spec = ToolSpec("shell.output", "d", {"job": 64, "wait": 20, "all": 1}, "shell:run", "ask", nothing,
                        types={"wait": "integer", "all": "boolean"}, optional=frozenset({"wait", "all"}))
        for given, tidy, note in (
                ({"job": "j", "wait": " 15 "}, {"job": "j", "wait": 15}, ""), ({"job": "j", "wait": 15.0}, {"job": "j", "wait": 15}, ""),
                ({"job": "j", "wait": None, "all": "True"}, {"job": "j", "all": True}, ""), ({"job": 5}, {"job": "5"}, ""),
                ({"job": "j", "wait": 60}, {"job": "j", "wait": 20}, "wait was set to 20, the most it takes"),
                ({"job": "j", "wait": "-3"}, {"job": "j", "wait": 0}, "wait was set to 0, the least it takes"),
                ({"job": "j", "wait": "soon"}, {"job": "j"}, "wait was left out: it must be a whole number"),
                ({"job_id": "j"}, {"job": "j"}, "job_id was taken as job"),
                ({"job": "j", "lines": 9}, {"job": "j"}, "ignored, since this tool does not have them: lines")):
            self.assertEqual(spec.tidied(given), (tidy, [note] if note else []))
            self.assertTrue(spec.accepts(tidy))
            self.assertIsNone(spec.problem(tidy))
        for given, words in (({}, "job is missing"), ({"a": "j", "b": "k"}, "there is no argument called 'a'"),
                             ({"job": None}, "job must be text"), (["j"], "one JSON object")):
            arguments, _ = spec.tidied(given)
            self.assertFalse(spec.accepts(arguments))
            self.assertIn(words, spec.problem(arguments))
        self.assertIn("shell.output takes: job, wait (optional), all (optional)", spec.problem({}))

    def test_a_command_given_to_the_wrong_shell_tool_runs_as_a_command(self):
        async def nothing(**_):
            return None
        broker = Broker([
            ToolSpec("shell.run", "d", {"command": 99, "timeout": 60}, "shell:gateway", "ask", nothing,
                     types={"timeout": "integer"}, optional=frozenset({"timeout"})),
            ToolSpec("shell.output", "d", {"job": 64, "wait": 20}, "shell:run", "ask", nothing,
                     types={"wait": "integer"}, optional=frozenset({"wait"})),
            ToolSpec("file.delete", "d", {"path": 99}, "files:write", "ask", nothing)], free=tryout.FREE)
        scopes = {OPEN_SEAT, "shell:gateway", "shell:run", "files:write"}
        for name in ("shell.output", "unknown"):
            call, notes = broker.tidied(ToolCall(name, {"command": "ls", "wait": 15, "timeout": "90"}), scopes)
            self.assertEqual((call.name, call.arguments), ("shell.run", {"command": "ls", "timeout": 60}))
            self.assertEqual(notes[0], f"{name} does not take a command, so it was run with shell.run")
        # Never another tool than that one, never without its scope, and other calls keep their own.
        for given in (ToolCall("unknown", {"path": "a"}), ToolCall("file.delete", {"path": "a", "command": "ls"}),
                      ToolCall("shell.output", {"job": "j"})):
            self.assertEqual(broker.tidied(given, scopes)[0].name, given.name)
        self.assertEqual(broker.tidied(ToolCall("shell.output", {"command": "ls"}), scopes - {"shell:gateway"})[0].name,
                         "shell.output")

    def test_open_internet_lifts_the_list_and_nothing_else(self):
        settings = GatewaySettings("127.0.0.1", 0, [ANY])
        self.assertTrue(settings.allows("anything.example"))
        self.assertEqual(GatewaySettings("127.0.0.1").allow, ())
        with self.assertRaises(ValueError):
            list_entry("*")
        # Port, name and address rules run before and after the list in Gateway._serve; test_gateway.py
        # and test_light_gateway.py prove them, and none of them reads the list.

    def test_the_key_prompt(self):
        with TemporaryDirectory() as folder:
            path, out = Path(folder) / "private" / "keys.json", []
            secret = "made-up-" + secrets.token_hex(8)
            self.assertTrue(tryout.save_key("openrouter", path=path, ask=lambda _: f" {secret}\n", out=out.append))
            self.assertTrue(tryout.save_key("github", path=path, ask=lambda _: "another-made-up", out=out.append))
            self.assertFalse(tryout.save_key("openrouter", path=path, ask=lambda _: "short", out=out.append))
            self.assertEqual(json.loads(path.read_text()), {"openrouter": secret, "github": "another-made-up"})
            self.assertEqual((path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777), (0o600, 0o700))
            self.assertNotIn(secret, " ".join(out))
            self.assertEqual(hosted.read_key(path, "openrouter"), secret)


class LongTurns(unittest.TestCase):
    def test_the_newest_message_stays_in_view_and_wire_names_are_short_and_clear(self):
        from xenteck.context_window import compact
        events = [{"seq": 1, "kind": "assistant", "payload": {"content": "hi"}},
                  {"seq": 2, "kind": conversation.MESSAGE, "payload": {"text": "the real job", "inbox": 1}}]
        for n in range(30):
            events.append({"seq": 3 + n, "kind": "assistant", "payload": {"content": "x" * 400}})
        shown = compact({"role": "system", "content": "s"}, {"role": "user", "content": "first"}, events, 3_000)
        self.assertEqual([m["content"] for m in shown if m["role"] == "user"], ["first", "the real job"])
        self.assertEqual(hosted.plain_name("shell.run"), "shell_run")
        long = hosted.plain_name("mcp." + "a" * 58)
        self.assertLessEqual(len(long), 64)
        self.assertNotEqual(long, hosted.plain_name("mcp." + "a" * 57 + "b"))

    def test_the_replies_real_providers_send_are_read_or_named(self):
        seat = hosted.HostedOpenAIProvider.__new__(hosted.HostedOpenAIProvider)
        seat.profile, seat._secret, seat.model = mock.Mock(host=HOST), "made-up-secret-000000", "maker/one"
        names = {"shell_run": "shell.run"}

        def read(stop, pad=b"", more=None, **message):
            body = reply({"role": "assistant", "content": None, "refusal": None, "reasoning": "hm",
                          "reasoning_details": [{"type": "reasoning.encrypted", "data": "x", "index": 0}]} | message, USAGE)
            body["choices"][0] |= {"finish_reason": stop, "native_finish_reason": "x"}
            return list(seat.read(pad + json.dumps(body | (more or {})).encode(), names))

        def call(arguments, name="shell_run"):
            return [{"type": "function", "index": 0, "id": "t", "function": {"name": name, "arguments": arguments}}]
        self.assertEqual(read("stop", pad=b"\n      \n", content="hi")[0].text, "hi")
        self.assertEqual(read("tool_calls", tool_calls=call('{"command": "ls"}'))[0].call, ToolCall("shell.run", {"command": "ls"}))
        self.assertEqual(read("tool_calls", tool_calls=call('{"command": "ls"}', "shell.run"))[0].call.name, "shell.run")
        self.assertEqual(read("tool_calls", tool_calls=call('{"command": "ls'))[0].call, ToolCall("shell.run", {}))
        self.assertIn("Cut off here", read("length", content="half")[0].text)
        for words, arguments in (("in the middle of a step", {"stop": "length", "tool_calls": call('{"comm')}),
                                 ("content filter", {"stop": "content_filter"}),
                                 ("broke off", {"stop": "error", "content": ""}),
                                 ("broke off", {"stop": None, "more": {"error": {"message": "Upstream broke"}}})):
            with self.assertRaisesRegex(hosted.HostedFailed, words) as caught:
                read(**arguments)
            self.assertEqual(caught.exception.usage.output_tokens, 30)
        self.assertEqual(caught.exception.detail, "Upstream broke")
        for raw in (b"<html>", b"[]", b'{"choices": 3}', b'{"choices": []}'):
            with self.assertRaisesRegex(hosted.HostedFailed, "cannot read"):
                list(seat.read(raw, names))
        history = seat.wire_history([{"role": "user", "content": "x"}, {"role": "assistant", "content": "", "tool_calls": [
            {"name": "shell.run", "arguments": {}}]}, {"role": "tool", "content": "ok"}, {"role": "assistant", "content": " "}])
        self.assertEqual([m["content"] for m in history], ["x", None, "ok", "(empty answer)"])

    def test_an_older_conversations_bare_refusals_are_not_shown_as_the_models_words(self):
        from xenteck.context_window import turns
        denied = [{"seq": 1, "kind": "assistant", "payload": {"content": "I'll check."}},
                  {"seq": 2, "kind": "tool_denied", "payload": {"reason": "invalid input"}}]
        self.assertIn("refused without execution", turns(denied)[0][0]["content"])
        chat = [{"seq": 0, "kind": conversation.MESSAGE, "payload": {"text": "go", "inbox": 1}}, *denied]
        self.assertEqual(turns(chat)[0][0]["content"], "I'll check.")

    def test_a_free_model_is_never_stopped_on_tokens_and_does_not_use_up_a_paid_ones(self):
        caps = {"tokens_per_task": 100, "tokens_per_day": 1000}

        def mark(model, host="openrouter.ai"):
            return {"kind": hosted.SEAT_EVENT, "payload": {"provider": "openrouter", "model": model, "host": host, "caps": caps}}

        def spent(tokens):
            return {"kind": hosted.USAGE_KIND, "payload": {"prompt_tokens": tokens, "output_tokens": 0, "outcome": "answered"}}
        events = [mark("maker/tiny:free"), spent(5_000), mark("maker/big"), spent(60)]
        self.assertEqual(hosted.task_usage(events), (60, False))
        self.assertEqual(hosted.task_usage([mark("maker/tiny:free", "elsewhere.example"), spent(5_000)]), (5_000, False))

        def reached(model):
            profile = hosted.HostedProfile("openrouter", "openrouter.ai", "/v1", "openai", model, "k", 100, 1000)
            with mock.patch.object(hosted, "day_tokens", return_value=0):
                return hosted.cap_reached(profile, [mark(model), spent(5_000)], None, 0)
        self.assertIsNone(reached("maker/tiny:free"))
        self.assertEqual(reached("maker/big")["cap"], "task")

    def test_only_claude_models_at_openrouter_are_asked_to_reuse_what_they_read(self):
        def extras(host, model):
            seat = hosted.HostedOpenAIProvider.__new__(hosted.HostedOpenAIProvider)
            seat.profile, seat.model = mock.Mock(host=host), model
            return seat.wire_extras()
        self.assertEqual(extras("openrouter.ai", "anthropic/claude-opus-5.6"), {"cache_control": {"type": "ephemeral"}})
        self.assertEqual(extras("openrouter.ai", "openai/gpt-6.3-astra"), {})
        self.assertEqual(extras("provider.test", "anthropic/claude-opus-5.6"), {})


if __name__ == "__main__":
    unittest.main()
