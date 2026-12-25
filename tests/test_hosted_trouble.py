"""Provider trouble outside a conversation (run plan v11 item 37, item 26 of version 10): a hosted task whose
provider stays busy, breaks off or refuses stops in the named state PROVIDER_STOPPED, and the operator's resume
continues it. Until version 11 one HTTP 429 or 500 ended the task FAILED for good.

Everything runs against a stand-in HTTPS provider on loopback with a made-up key; no real provider is called.

Pass line: "Provider trouble: a task turned away twice went on and finished; one that stayed busy, one that lost
its connection and one refused outright each stopped resumable with the code recorded, went on after resume, and
no request that may have been billed was sent twice."

"Sent twice" is about the runtime: it never sends such a request again by itself. The operator's resume asks the
model again, because only the operator may decide to pay for that twice.
"""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest import mock

from xenteck import hosted, seat_agents, seat_review
from xenteck.cli import main as cli_main, status
from xenteck.hosted import plain_name
from xenteck.state import State
from xenteck.worker import once

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_chat_window import Provider, called, said  # noqa: E402
from test_hosted_seats import Lab, certificate, failure, reply  # noqa: E402

PASS_LINE = ("Provider trouble: a task turned away twice went on and finished; one that stayed busy, one that lost its "
             "connection and one refused outright each stopped resumable with the code recorded, went on after resume, "
             "and no request that may have been billed was sent twice.")
WRITE = plain_name("file.write")
TEXT = "PROVIDER-WORDS-THAT-MUST-NOT-BE-RECORDED"  # in every error body: never in the task's record


def busy(status=503, code="overloaded", **headers):
    return status, {"Retry-After": "0"} | headers, {"error": {"message": TEXT, "code": code}}


def dropped(body):
    raise ConnectionError  # the stand-in read the request and closes the connection without an answer


def write(path):
    return called((WRITE, {"path": path, "text": "written\n"}))


def of_kind(ledger, task, kind):
    return [e["payload"] for e in ledger.events(task) if e["kind"] == kind]


class Trouble(unittest.TestCase):
    parts = set()

    @classmethod
    def tearDownClass(cls):
        if cls.parts == {"turned away", "busy", "lost", "refused"}:
            print(PASS_LINE)

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.lab = Lab(Path(self.folder.name))
        self.key, self.cert = certificate(self.lab.cert_dir, "provider.test")
        self.provider = Provider(self.key, self.cert)
        self.addCleanup(self.provider.thread())
        quick = mock.patch.object(hosted, "BUSY_PAUSES", (0.01, 0.01, 0.01, 0.01))
        quick.start()
        self.addCleanup(quick.stop)

    def runtime(self, **options):
        """A fresh runtime on the same record, as each `xenteck` command makes one."""
        return self.lab.runtime(self.lab.network(self.provider.port, self.cert), **options)

    def go(self, task, **options):
        """The operator's `resume`."""
        ledger, engine = self.runtime(**options)
        return asyncio.run(engine.run(task))

    def task(self, *replies):
        self.provider.replies = list(replies)
        ledger, engine = self.runtime()
        return ledger, self.lab.task(ledger, engine)

    def stopped(self, ledger, task, row, sent, **expected):
        """The task stands in the named state with exactly this trouble recorded, and nothing leaked."""
        self.assertEqual(row["state"], hosted.STOPPED, failure(ledger, task))
        payload = of_kind(ledger, task, hosted.STOP_EVENT)[-1]
        self.assertEqual({k: payload[k] for k in expected}, expected)
        self.assertEqual((payload["provider"], payload["model"]), ("standin", "stand-in-model"))
        self.assertRegex(payload["code"], r"^[A-Za-z0-9]{1,48}$")
        self.assertEqual(status(ledger, task)["provider_stopped"], payload)
        self.assertEqual(len(self.provider.requests), sent)
        record = json.dumps(ledger.events(task))
        self.assertNotIn(TEXT, record)
        self.assertNotIn(self.lab.secret, record)
        self.assertEqual(self.lab.leaked(), [])

    def finished(self, ledger, task, row, file):
        self.assertEqual(row["state"], "COMPLETE", failure(ledger, task))
        self.assertEqual((self.lab.work / file).read_text(), "written\n")
        self.assertNotIn("provider_stopped", status(ledger, task))

    def test_a_task_turned_away_twice_goes_on_and_finishes(self):
        ledger, task = self.task(busy(429, "rate_limited"), busy(529), write("a.txt"), busy(503), said("done"))
        self.finished(ledger, task, self.go(task), "a.txt")
        self.assertEqual(len(self.provider.requests), 5)
        self.assertEqual(of_kind(ledger, task, hosted.STOP_EVENT), [])
        # The costs the provider reported are recorded call by call and summed (item 37's addition).
        self.assertEqual([c.get("cost") for c in of_kind(ledger, task, "model_usage")], [0.0125, 0.0125])
        self.assertEqual(status(ledger, task)["usage"]["cost"], 0.025)
        type(self).parts.add("turned away")

    def test_a_provider_that_stays_busy_stops_the_task_and_resume_goes_on(self):
        ledger, task = self.task(write("b.txt"), *[busy(529, "overloaded_error")] * 5)
        row = self.go(task)
        self.stopped(ledger, task, row, 6, kind="busy", http=529, code="overloadederror", may_be_billed=False)
        self.assertIn("stayed busy after 5 tries", of_kind(ledger, task, hosted.STOP_EVENT)[0]["reason"])
        # Still busy when the operator comes back: it stops again the same way, and loses nothing.
        self.provider.replies = [busy(429, 429)] * 5
        self.stopped(ledger, task, self.go(task), 11, kind="busy", http=429, code="429")
        self.provider.replies = [said("done")]
        self.finished(ledger, task, self.go(task), "b.txt")
        order = [e["kind"] for e in ledger.events(task) if e["kind"] in {hosted.STOP_EVENT, hosted.GO_EVENT}]
        self.assertEqual(order, [hosted.STOP_EVENT, hosted.GO_EVENT] * 2)
        type(self).parts.add("busy")

    def test_a_call_that_may_have_been_billed_is_never_sent_again_by_the_runtime(self):
        ledger, task = self.task(write("c.txt"), dropped)
        self.stopped(ledger, task, self.go(task), 2, kind="broke", http=None, code="connection", may_be_billed=True)
        self.provider.replies = [(500, {}, {"error": {"message": TEXT, "type": "server_error", "code": None}})]
        self.stopped(ledger, task, self.go(task), 3, kind="broke", http=500, code="servererror", may_be_billed=True)
        self.provider.replies = [(408, {}, {"error": {"message": TEXT, "code": 408}})]
        self.stopped(ledger, task, self.go(task), 4, kind="broke", http=408, code="408", may_be_billed=True)
        # An error inside a 200, a reply that is no chat answer, and no answer in time.
        self.provider.replies = [{"error": {"message": TEXT, "code": 502}}]
        self.stopped(ledger, task, self.go(task), 5, kind="broke", http=None, code="502", may_be_billed=True)
        self.provider.replies = [[TEXT]]
        self.stopped(ledger, task, self.go(task), 6, kind="broke", http=None, code="unreadable", may_be_billed=True)
        late = threading.Event()
        self.addCleanup(late.set)
        self.provider.replies = [lambda body: late.wait(30) and said("too late")]
        self.stopped(ledger, task, self.go(task, model_seconds=1), 7, kind="broke", http=None, code="timeout",
                     may_be_billed=True)
        late.set()
        # Each of those calls is in the record as a failed one, with no counts made up for it.
        self.assertEqual([(c["outcome"], c["output_tokens"]) for c in of_kind(ledger, task, "model_usage")],
                         [("answered", 30)] + [("failed", None)] * 6)
        self.provider.replies = [said("done")]
        self.finished(ledger, task, self.go(task), "c.txt")
        self.assertEqual(len(self.provider.requests), 8)
        type(self).parts.add("lost")

    def test_a_refusal_stops_the_task_until_the_operator_fixes_it(self):
        ledger, task = self.task(write("d.txt"), (401, {}, {"error": {
            "message": f"{TEXT}: {self.lab.secret}", "code": "invalid_api_key"}}))
        self.stopped(ledger, task, self.go(task), 2, kind="refused", http=401, code="invalidapikey",
                     may_be_billed=False)
        # Out of credit is a refusal, not a busy provider: it is not asked five times.
        self.provider.replies = [(429, {}, {"error": {"message": "You exceeded your current quota",
                                                      "code": "insufficient_quota"}})]
        self.stopped(ledger, task, self.go(task), 3, kind="refused", http=429, code="insufficientquota")
        # The operator puts a new key in the file and another model in the profile: the same task goes on.
        self.lab.secret = "made-up-second-key-0123456789"
        self.lab.keys.write_text(json.dumps({"standin": self.lab.secret}))
        self.lab.profile = self.lab.write_profile("other.json", "https://provider.test/v1/chat/completions",
                                                  model="second-model")
        self.provider.replies = [said("done")]
        self.finished(ledger, task, self.go(task), "d.txt")
        self.assertEqual(self.provider.requests[-1][1]["authorization"], "Bearer " + self.lab.secret)
        self.assertEqual(self.provider.requests[-1][2]["model"], "second-model")
        type(self).parts.add("refused")

    def test_an_unreachable_provider_stops_the_task_with_nothing_sent(self):
        ledger, task = self.task(said("never asked"))

        async def nowhere(host):
            raise OSError("no such host")
        ledger, engine = self.lab.runtime(hosted.Network(resolver=nowhere, cafile=str(self.cert)))
        self.stopped(ledger, task, asyncio.run(engine.run(task)), 0, kind="unreached", http=None, code="unresolved",
                     may_be_billed=False)
        self.assertEqual(of_kind(ledger, task, "model_usage"), [])

    def test_what_is_not_provider_trouble_still_ends_the_task(self):
        # The runtime's own refusal: a name that leads to a private address is no trouble to wait out.
        ledger, task = self.task()
        ledger, engine = self.lab.runtime(self.lab.network(self.provider.port, self.cert, addresses=("10.0.0.7",)))
        self.assertEqual(asyncio.run(engine.run(task))["state"], "FAILED")
        self.assertIn("HostedRefused", failure(ledger, task))
        # A reply the model did not finish is its answer to this request, on both protocols.
        cut = reply({"role": "assistant", "content": None, "tool_calls": write("x")["choices"][0]["message"]["tool_calls"]})
        cut["choices"][0]["finish_reason"] = "length"
        ledger, task = self.task(cut)
        self.assertEqual(self.go(task)["state"], "FAILED")
        self.assertIn("length limit", failure(ledger, task))
        self.assertFalse((self.lab.work / "x").exists())

    def test_the_codes_of_a_provider_are_short_and_hold_no_text_and_no_key(self):
        secret = "sk-made-up-4f9a7c1e2b"
        for error, code in (({"code": "model_not_found"}, "modelnotfound"), ({"code": 402}, "402"),
                            ({"type": "overloaded_error", "message": TEXT}, "overloadederror"),
                            ({"code": None, "type": "invalid_request_error"}, "invalidrequesterror"),
                            ({"code": "a sentence with spaces"}, None), ({"code": "x" * 49}, None),
                            ({"code": 502, "metadata": {"error_type": "provider_unavailable", "raw": TEXT}}, "providerunavailable"),
                            ({"code": True}, None), ({"code": {"a": 1}}, None), ({"code": "---"}, None),
                            ({"code": "key-4f9a7c1e2b"}, None), ({"code": secret}, None), ("words", None), (None, None)):
            self.assertEqual(hosted._code(json.dumps({"error": error}), secret), code, error)
        for raw in (b"<html>busy</html>", b"\xff", b"[]", b""):
            self.assertIsNone(hosted._code(raw, secret))

    def test_the_queue_leaves_a_stopped_task_to_the_operator(self):
        ledger, task = self.task(*[busy()] * 5)
        state = State(ledger)
        job = state.schedule(task, 0)
        _, engine = self.runtime()
        self.assertEqual(asyncio.run(once(state, engine)), {"job": job, "outcome": "WAITING_OPERATOR"})
        self.assertEqual(asyncio.run(once(state, engine)), {"job": None})  # never sent again by the queue
        self.assertEqual(len(self.provider.requests), 5)
        self.provider.replies = [write("q.txt"), said("done")]
        self.finished(ledger, task, self.go(task), "q.txt")
        self.assertEqual(asyncio.run(once(state, engine)), {"job": job, "outcome": "DONE"})

    def test_the_operator_can_cancel_it_and_the_command_line_shows_it(self):
        ledger, task = self.task(dropped)
        self.assertEqual(self.go(task)["state"], hosted.STOPPED)
        previous = os.umask(0o077)
        try:
            code = cli_main(["--db", str(self.lab.root / "state.sqlite"), "--workspace", str(self.lab.work), "cancel", task])
        finally:
            os.umask(previous)
        self.assertEqual((code, ledger.get(task)["state"]), (0, "CANCELLED"))
        self.assertEqual(len(self.provider.requests), 1)

    def test_a_subagent_the_provider_broke_off_is_not_asked_again_in_the_same_run(self):
        ledger, task = self.task(
            called((plain_name(seat_agents.NAME), {"prompt": "write e.txt"})), dropped,
            lambda body: called((plain_name(seat_agents.WAIT), {"task": self.child(body)})),
            said("The subagent did not finish."))
        row = self.go(task)
        self.assertEqual(row["state"], "COMPLETE", failure(ledger, task))
        results = [json.loads(p["content"]) for p in of_kind(ledger, task, "tool_result")]
        self.assertEqual([r["state"] for r in results], [hosted.STOPPED] * 2)
        # One request of the child's: waiting for it did not send its broken call again.
        self.assertEqual(sum("write e.txt" in json.dumps(r[2]["messages"][1]) for r in self.provider.requests), 1)

    @staticmethod
    def child(body):
        """The subagent's task id, from the tool result the parent model was just shown."""
        return json.loads(json.loads(body["messages"][-1]["content"])["content"])["task"]

    def test_trouble_during_a_review_is_not_the_reviewers_verdict(self):
        self.provider.replies = [write("r.txt"), said("I am finished"), dropped]
        ledger, engine = self.runtime(seat_review=True)
        task = self.lab.task(ledger, engine)
        self.stopped(ledger, task, asyncio.run(engine.run(task)), 3, kind="broke", code="connection", may_be_billed=True)
        self.assertEqual(seat_review.rejections(ledger.events(task)), 0)
        self.provider.replies = [said("VERDICT: PASS")]
        self.finished(ledger, task, self.go(task, seat_review=True), "r.txt")
        self.assertEqual(len(self.provider.requests), 4)


class OtherProtocols(unittest.TestCase):
    def test_the_anthropic_protocol_stops_and_goes_on_the_same_way(self):
        with TemporaryDirectory() as folder:
            lab = Lab(Path(folder))
            key, cert = certificate(lab.cert_dir, "provider.test")
            lab.profile = lab.write_profile("claude.json", "https://provider.test/v1/messages", protocol="anthropic")
            provider = Provider(key, cert, replies=[
                *[(529, {}, {"type": "error", "error": {"type": "overloaded_error", "message": TEXT}})] * 5,
                {"hello": TEXT},
                {"type": "message", "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}],
                 "usage": {"input_tokens": 5, "output_tokens": 2}}])
            stop = provider.thread()
            try:
                with mock.patch.object(hosted, "BUSY_PAUSES", (0.01,) * 4):
                    ledger, engine = lab.runtime(lab.network(provider.port, cert))
                    task = ledger.create("say ok", profile=hosted.PROFILE, scopes=("files:read",), workspace=engine.workspace)
                    states = [asyncio.run(engine.run(task))["state"] for _ in range(3)]
            finally:
                stop()
            self.assertEqual(states, [hosted.STOPPED, hosted.STOPPED, "COMPLETE"], failure(ledger, task))
            self.assertEqual([(p["kind"], p["code"], p["http"]) for p in of_kind(ledger, task, hosted.STOP_EVENT)],
                             [("busy", "overloadederror", 529), ("broke", "unreadable", None)])
            self.assertNotIn(TEXT, json.dumps(ledger.events(task)))
            self.assertEqual(len(provider.requests), 7)

    def test_the_responses_protocol_stops_and_goes_on_the_same_way(self):
        def answer(status, *output, **more):
            return {"status": status, "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}
                                                 for text in output], "usage": {"input_tokens": 5, "output_tokens": 2}} | more
        with TemporaryDirectory() as folder:
            lab = Lab(Path(folder))
            key, cert = certificate(lab.cert_dir, "provider.test")
            lab.profile = lab.write_profile("own.json", "https://provider.test/v1/responses", protocol="responses")
            provider = Provider(key, cert, replies=[
                answer("failed", error={"code": "server_error", "message": TEXT}), [TEXT], answer("completed", "ok"),
                answer("incomplete", incomplete_details={"reason": "max_output_tokens"})])
            stop = provider.thread()
            try:
                ledger, engine = lab.runtime(lab.network(provider.port, cert))
                task, cut = (ledger.create("say ok", profile=hosted.PROFILE, scopes=("files:read",),
                                           workspace=engine.workspace) for _ in range(2))
                states = [asyncio.run(engine.run(task))["state"] for _ in range(3)]
                states.append(asyncio.run(engine.run(cut))["state"])
            finally:
                stop()
            self.assertEqual(states, [hosted.STOPPED, hosted.STOPPED, "COMPLETE", "FAILED"], failure(ledger, task))
            self.assertEqual([(p["kind"], p["code"]) for p in of_kind(ledger, task, hosted.STOP_EVENT)],
                             [("broke", "servererror"), ("broke", "unreadable")])
            self.assertNotIn(TEXT, json.dumps(ledger.events(task)))


if __name__ == "__main__":
    unittest.main()
