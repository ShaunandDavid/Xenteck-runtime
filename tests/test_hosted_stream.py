"""Replies as they are written (run plan v11 item 39): a conversation's reply shows while the model writes it, and
the record gets the same reply it always got.

Everything runs against a stand-in HTTPS provider on loopback with a made-up key; no real provider is called.

Pass line: "Word by word: a reply was on the page before it was finished and was recorded once, whole, with its counts;
a stop in the middle closed the provider's connection and kept what was seen; a reply that broke off was named and not
asked for again; every other task still asked for its replies whole."
"""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

try:
    import httpx
except ImportError:
    httpx = None

from xenteck import conversation, hosted, hosted_stream
from xenteck.hosted import plain_name

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_chat_window import USAGE, Pieces, Provider, Window, called, kinds, said  # noqa: E402
from test_hosted_seats import Lab, certificate  # noqa: E402

PASS_LINE = ("Word by word: a reply was on the page before it was finished and was recorded once, whole, with its counts; "
             "a stop in the middle closed the provider's connection and kept what was seen; a reply that broke off was "
             "named and not asked for again; every other task still asked for its replies whole.")
WRITE = plain_name("file.write")


def chunk(text=None, *, stop=None, **more):
    delta = {} if text is None else {"content": text}
    return {"object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta | more, "finish_reason": stop}]}


def counted(usage=USAGE):
    return {"object": "chat.completion.chunk", "choices": [], "usage": usage}


END = b"data: [DONE]\n\n"


@unittest.skipIf(httpx is None, "the api and test-api extras are not installed")
class WordByWord(unittest.TestCase):
    parts = set()

    @classmethod
    def tearDownClass(cls):
        if cls.parts == {"shown", "stopped", "broke", "others"}:
            print(PASS_LINE)

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def window(self, *replies, **seat):
        window = Window(self.root, replies, **seat)
        self.addCleanup(window.close)
        return window

    def usage(self, view):
        return {key: view["usage"][key] for key in ("model_calls", "prompt_tokens", "output_tokens", "cost")}

    def test_a_reply_is_on_the_page_before_it_is_finished_and_recorded_once(self):
        first, second = threading.Event(), threading.Event()
        call = [{"index": 0, "id": "c1", "type": "function", "function": {"name": WRITE, "arguments": ""}}]
        window = self.window(
            Pieces(b": OPENROUTER PROCESSING\n\n", chunk("", role="assistant"), chunk("I will "), chunk("make it."), first,
                   chunk(tool_calls=call), *[chunk(tool_calls=[{"index": 0, "function": {"arguments": part}}])
                                             for part in ('{"path": "a.t', 'xt", "text"', ': "made"}')],
                   chunk(stop="tool_calls"), counted(), END),
            Pieces(chunk("Made **a.txt**"), second, chunk(" for you \u2713."), chunk(stop="stop"), counted(), END))
        self.addCleanup(first.set)
        self.addCleanup(second.set)
        key = window.post("/chats", text="Make a.txt")["id"]
        view = window.until(key, lambda view: view.get("writing") == "I will make it.")
        self.assertEqual((view["working"], kinds(view, "model"), kinds(view, "step")), (True, [], []))
        self.assertFalse((window.root / "work" / "a.txt").exists())  # nothing is done from a piece
        first.set()
        view = window.until(key, lambda view: view.get("writing") == "Made **a.txt**")
        self.assertEqual([item["text"] for item in kinds(view, "model")], ["I will make it."])
        self.assertEqual((window.root / "work" / "a.txt").read_text(), "made")
        second.set()
        view = window.rest(key)
        self.assertNotIn("writing", view)
        self.assertEqual([item["text"] for item in kinds(view, "model")], ["I will make it.", "Made **a.txt** for you \u2713."])
        self.assertEqual(self.usage(view), {"model_calls": 2, "prompt_tokens": 240, "output_tokens": 60, "cost": 0.025})
        for _, _, body in window.provider.requests:
            self.assertEqual((body["stream"], body["stream_options"]), (True, {"include_usage": True}))
        # A provider that answers whole anyway is read as before.
        window.provider.replies = [said("All at once.")]
        window.post(f"/chats/{key}/messages", text="Again")
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "All at once.")
        type(self).parts.add("shown")

    def test_a_stop_closes_the_connection_and_keeps_what_was_seen(self):
        never = threading.Event()
        window = self.window(Pieces(chunk("One, two, "), chunk("three"), never), said("Going on."))
        self.addCleanup(never.set)
        key = window.post("/chats", text="Count")["id"]
        window.until(key, lambda view: view.get("writing") == "One, two, three")
        began = time.monotonic()
        window.post(f"/chats/{key}/stop")
        view = window.rest(key)
        while not window.provider.hung_up and time.monotonic() - began < 5:
            time.sleep(0.02)
        self.assertEqual(window.provider.hung_up, 1)
        self.assertLess(time.monotonic() - began, 5)
        self.assertNotIn("writing", view)
        self.assertEqual([(item["reason"], item["partial"]) for item in kinds(view, "ended")],
                         [(conversation.STOPPED, "One, two, three")])
        self.assertEqual(kinds(view, "model"), [])  # an unfinished reply is never recorded as an answer
        window.post(f"/chats/{key}/messages", text="Go on")
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "Going on.")
        self.assertEqual(len(window.provider.requests), 2)
        type(self).parts.add("stopped")

    def test_a_reply_that_breaks_off_is_named_and_not_asked_for_again(self):
        window = self.window(Pieces(chunk("Half a "), ConnectionError()))
        key = window.post("/chats", text="Talk")["id"]
        broken = {"error": {"code": 502, "message": "Provider disconnected unexpectedly"},
                  "choices": [{"index": 0, "delta": {"content": ""}, "finish_reason": "error"}]}
        for number, (pieces, words, partial) in enumerate((
                (None, "broke off while answering", "Half a "),
                ((chunk("Some "), broken, END), "it said: Provider disconnected unexpectedly", "Some "),
                ((chunk("No end"),), "broke off while answering", "No end"),
                ((chunk("Odd "), b"data: {not json}\n\n"), "malformed", "Odd "),
                ((chunk("My key is " + window.secret[:20]), chunk(window.secret[20:] + "!"), END), "contained the key",
                 "My key is ")), start=1):  # not even its first letters were shown
            if pieces is not None:
                window.provider.replies = [Pieces(*pieces)]
                window.post(f"/chats/{key}/messages", text="Again")
            view = window.rest(key)
            ended = kinds(view, "ended")
            self.assertEqual(len(ended), number)
            self.assertIn(words, ended[-1]["reason"])
            self.assertEqual(ended[-1]["partial"], partial)
            self.assertEqual(len(window.provider.requests), number)  # it may have been billed: not sent twice
            self.assertNotIn(window.secret, json.dumps(view))
        self.assertEqual(kinds(view, "model"), [])
        type(self).parts.add("broke")

    def test_every_other_task_still_asks_for_its_replies_whole(self):
        lab = Lab(self.root)
        key, cert = certificate(lab.cert_dir, "provider.test")
        provider = Provider(key, cert, replies=[called((WRITE, {"path": "b.txt", "text": "made"})), said("done")])
        self.addCleanup(provider.thread())
        ledger, engine = lab.runtime(lab.network(provider.port, cert))
        task = lab.task(ledger, engine)
        self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE")
        self.assertEqual([(body["stream"], "stream_options" in body) for _, _, body in provider.requests], [(False, False)] * 2)
        self.assertEqual(engine.writing, {})
        type(self).parts.add("others")

    def test_the_other_two_protocols_show_and_record_the_same_way(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        started = {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "content": [],
                                                        "stop_reason": None, "usage": {"input_tokens": 25, "output_tokens": 1}}}
        anthropic = Pieces(
            started, {"type": "ping"}, {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hm"}},
            {"type": "content_block_stop", "index": 0}, {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Well"}}, hold,
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": ", hello."}},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 15}}, {"type": "message_stop"})
        window = self.window(anthropic, profile={"protocol": "anthropic", "endpoint": "https://provider.test/v1/messages"})
        key = window.post("/chats", text="Hello")["id"]
        window.until(key, lambda view: view.get("writing") == "Well")
        hold.set()
        view = window.rest(key)
        self.assertEqual([item["text"] for item in kinds(view, "model")], ["Well, hello."])
        self.assertEqual((view["usage"]["prompt_tokens"], view["usage"]["output_tokens"]), (25, 15))
        self.assertIs(window.provider.requests[0][2]["stream"], True)
        window.provider.replies = [Pieces(started, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}})]
        window.post(f"/chats/{key}/messages", text="Again")
        self.assertIn("broke off while answering (it said: Overloaded)", kinds(window.rest(key), "ended")[-1]["reason"])

    def test_the_responses_protocol_shows_and_records_the_same_way(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        item = {"type": "function_call", "call_id": "c1", "name": WRITE, "arguments": '{"path": "r.txt", "text": "made"}'}
        words = {"type": "message", "content": [{"type": "output_text", "text": "On it."}]}
        reply = {"status": "completed", "output": [words, item], "usage": {"input_tokens": 9, "output_tokens": 4}}
        window = self.window(
            Pieces({"type": "response.created", "response": {}}, {"type": "response.output_text.delta", "delta": "On "}, hold,
                   {"type": "response.output_text.delta", "delta": "it."}, {"type": "response.completed", "response": reply}),
            Pieces({"type": "response.output_text.delta", "delta": "Half"}, {"type": "response.failed", "response": {
                "status": "failed", "output": [], "error": {"code": "server_error", "message": "Provider disconnected"}}}),
            profile={"protocol": "responses", "endpoint": "https://provider.test/v1/responses"})
        key = window.post("/chats", text="Make r.txt")["id"]
        window.until(key, lambda view: view.get("writing") == "On ")
        hold.set()
        view = window.rest(key)
        self.assertEqual((window.root / "work" / "r.txt").read_text(), "made")
        self.assertEqual([i["text"] for i in kinds(view, "model")], ["On it."])
        ended = kinds(view, "ended")[-1]
        self.assertEqual(ended["partial"], "Half")
        self.assertIn("(it said: Provider disconnected)", ended["reason"])


class Reader(unittest.TestCase):
    """hosted_stream alone: pieces in, the whole reply out."""

    def read(self, protocol, *events, secret="made-up-secret"):
        shown = []
        lines = iter([line + b"\n" for event in events for line in (
            event if type(event) is bytes else b"data: " + json.dumps(event).encode() + b"\n").split(b"\n")])
        raw = hosted_stream.read(protocol, lambda limit: next(lines, b""), shown.append, secret)
        return raw and json.loads(raw), shown

    def test_tool_calls_in_pieces_and_side_by_side(self):
        def piece(index, **function):
            return chunk(tool_calls=[{"index": index, "function": function} | ({"id": f"c{index}"} if "name" in function else {})])
        reply, shown = self.read("openai", piece(1, name="b", arguments="{"), piece(0, name="a", arguments=""), piece(1, arguments="}"),
                                 piece(0, arguments='{"x": 1}'), chunk(stop="tool_calls"), counted(), b"data: [DONE]\n")
        self.assertEqual([(c["id"], c["function"]) for c in reply["choices"][0]["message"]["tool_calls"]],
                         [("c0", {"name": "a", "arguments": '{"x": 1}'}), ("c1", {"name": "b", "arguments": "}".join(["{", ""])})])
        self.assertEqual((shown, reply["usage"], reply["choices"][0]["finish_reason"]), ([], USAGE, "tool_calls"))

    def test_the_counts_may_come_with_a_choice_and_the_end_mark_may_be_missing(self):
        reply, shown = self.read("openai", chunk("a"), chunk("b", stop="stop"), chunk("", stop="stop") | {"usage": USAGE})
        self.assertEqual((reply["choices"][0]["message"]["content"], reply["usage"], shown), ("ab", USAGE, ["a", "ab"]))

    def test_anthropic_tool_input_is_put_together_and_an_empty_one_stays_empty(self):
        def block(index, name, *parts):
            return [{"type": "content_block_start", "index": index, "content_block": {"type": "tool_use", "id": f"t{index}", "name": name,
                                                                                      "input": {}}},
                    *({"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": part}}
                      for part in parts)]
        reply, _ = self.read("anthropic", {"type": "message_start", "message": {"type": "message", "role": "assistant", "usage": {
            "input_tokens": 3, "cache_read_input_tokens": 7}}}, *block(0, "a", "", '{"x"', ": 1}"), *block(1, "b", ""), {"type": "new_kind"},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 5}}, {"type": "message_stop"})
        self.assertEqual([b["input"] for b in reply["content"]], [{"x": 1}, {}])
        self.assertEqual((reply["usage"], reply["stop_reason"]),
                         ({"input_tokens": 3, "cache_read_input_tokens": 7, "output_tokens": 5}, "tool_use"))

    def test_an_anthropic_call_cut_at_the_limit_is_kept_as_it_came(self):
        """Grandpa's run of 2026-12-31: a report written in one step ran into the length limit inside its
        file.write, and the reader called the whole reply malformed and threw three minutes of writing away."""
        def cut(stop):
            return ({"type": "message_start", "message": {"type": "message", "role": "assistant", "usage": {"input_tokens": 9}}},
                    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Writing it now."}},
                    {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "file_write",
                                                                                  "input": {}}},
                    {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta",
                                                                          "partial_json": '{"path": "report.md", "text": "# Report\\nHalf of the fir'}},
                    {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 16384}}, {"type": "message_stop"})
        reply, shown = self.read("anthropic", *cut("max_tokens"))
        self.assertEqual(reply["content"], [{"type": "text", "text": "Writing it now."}, {
            "type": "tool_use", "id": "t1", "name": "file_write", "cut": '{"path": "report.md", "text": "# Report\\nHalf of the fir'}])
        self.assertEqual((reply["stop_reason"], reply["usage"], shown),
                         ("max_tokens", {"input_tokens": 9, "output_tokens": 16384}, ["Writing it now."]))
        # A broken input with any other ending is still a reply that makes no sense.
        with self.assertRaisesRegex(ValueError, "Unterminated|Expecting|Invalid"):
            self.read("anthropic", *cut("tool_use"))

    def test_a_responses_reply_cut_short_keeps_its_text(self):
        reply, _ = self.read("responses", {"type": "response.output_text.delta", "delta": "Half"}, {
            "type": "response.incomplete", "response": {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
                                                        "output": []}})
        self.assertEqual(reply["output"][0]["content"][0]["text"], "Half")

    def test_what_ends_early_or_makes_no_sense_is_refused(self):
        for protocol, event in (("openai", chunk("a")), ("anthropic", {"type": "message_start", "message": {}}),
                                ("responses", {"type": "response.created"})):
            with self.assertRaises(hosted_stream.Broken):
                self.read(protocol, event)
        for protocol, event in (("openai", b"data: nonsense\n"), ("openai", b"data: 7\n"), ("openai", {"choices": [{"delta": 3}]}),
                                ("openai", {"choices": [{"delta": {"tool_calls": [3]}}]}), ("responses", {"type": "response.completed"}),
                                ("anthropic", {"type": "content_block_delta", "index": 4, "delta": {"type": "text_delta", "text": "x"}})):
            with self.assertRaises(ValueError, msg=event):
                self.read(protocol, event)
        self.assertEqual(self.read("openai", chunk("the made-up-"), chunk("secret"), chunk(stop="stop"))[0], None)


if __name__ == "__main__":
    unittest.main()
