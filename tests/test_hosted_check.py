"""Grandpa's hosted check: `xenteck hosted check PROFILE`, against stand-ins only (run plan v9, item 22; v11, item 36).

The real check is run by Grandpa's own hand against his own provider; no Opie runs it against a real one. Here a
stand-in HTTPS provider on loopback with its own test certificate answers, and every key is made up.

Pass line (item 22): "Hosted check: against a stand-in it reported the answer and the usage and printed no key; with a
wrong key it said so plainly."

Pass line (item 36): "Any model, one key: two different models named in one profile each finished the same tool job; the
key was saved unseen and appeared nowhere; the check proved a tool call and said so plainly when a model could not make
one; every tool arrived under its plain name." It is printed once, after the tests that prove its parts have all passed
in the same run.
"""
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

import xenteck
from xenteck import hosted
from xenteck.ledger import OPEN_SEAT_TURNS
from xenteck.models import Settings

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_chat_window as chat  # noqa: E402
from test_hosted_seats import WRITE, Lab, StandIn, certificate, proc_hits, reply  # noqa: E402

PASS_LINE = ("Hosted check: against a stand-in it reported the answer and the usage and printed no key; with a wrong "
             "key it said so plainly.")
ONE_KEY = ("Any model, one key: two different models named in one profile each finished the same tool job; the key was "
           "saved unseen and appeared nowhere; the check proved a tool call and said so plainly when a model could not "
           "make one; every tool arrived under its plain name.")
PARTS = set()
ALL_PARTS = {"proved", "said so", "one key"}
LOOKUP = "check_lookup"
WORKS = "A tool call works: the model called the check's own harmless tool and used what it gave back."

# `xenteck hosted key` in a process of its own whose controlling terminal is the test's: the password prompt
# talks to that terminal, as it does in Grandpa's.
AT_A_TERMINAL = ("import fcntl, sys, termios; fcntl.ioctl(0, termios.TIOCSCTTY, 0); from xenteck.cli import main; "
                 "sys.exit(main(sys.argv[1:]))")


def tearDownModule():
    if PARTS == ALL_PARTS:
        print(ONE_KEY)


def asks(item="lamp", name=LOOKUP):
    """The model's call of the check's tool."""
    return chat.called((name, {"item": item}))


def given(body):
    """The code word the check's tool gave back, read from the request that carries it."""
    return json.loads(body["messages"][-1]["content"])["content"]


def uses(body):
    return chat.said(f"The code word for the lamp is **{given(body).upper()}**.")


class HostedCheck(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = Lab(Path(self.folder.name))
        self.key, self.cert = certificate(self.lab.cert_dir, "provider.test")

    def tearDown(self):
        self.folder.cleanup()

    def standin(self, *replies, **options):
        """A stand-in whose replies may be (status, headers, body) or a function of the request's body."""
        standin = chat.Provider(self.key, self.cert, replies=replies, **options)
        standin.keys = {self.lab.secret}
        self.addCleanup(standin.thread())
        return standin

    def run_check(self, standin, *extra):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = hosted.main(["check", str(self.lab.profile), "--hosted-keys", str(self.lab.keys), *extra],
                                   network=self.lab.network(standin.port, self.cert))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    def test_the_check_reports_the_answer_a_tool_call_and_usage_and_a_wrong_key_plainly(self):
        lab = self.lab
        standin = self.standin(asks("the lamp"), uses)
        code, text = self.run_check(standin)
        self.assertEqual(code, 0, text)
        word = given(standin.requests[1][2])
        self.assertEqual(text.splitlines(), [
            "Sending two small requests to provider.test (standin, model stand-in-model). The provider bills them as a "
            "few tokens; nothing from any workspace is sent.",
            f"The model answered: The code word for the lamp is **{word.upper()}**.",
            WORKS,
            "Usage the provider reported: 240 prompt tokens, 60 output tokens"])
        self.assertNotIn(lab.secret, text)

        # What the provider got: the check's one tool under its plain name both times, and the second time the
        # model's own call answered, with nothing of the runtime's said after it.
        self.assertEqual(len(standin.requests), 2)
        for line, headers, body in standin.requests:
            self.assertEqual((line, headers["authorization"]),
                             ("POST /v1/chat/completions HTTP/1.1", "Bearer " + lab.secret))
            [tool] = body["tools"]
            self.assertEqual((tool["function"]["name"], tool["function"]["parameters"]["required"]), (LOOKUP, ["item"]))
            self.assertEqual(body["max_tokens"], 4_096)  # room for a model that thinks before it writes
        first, second = (body["messages"] for _, _, body in standin.requests)
        self.assertEqual([m["role"] for m in first], ["system", "user"])
        self.assertNotIn(word, json.dumps(first))
        self.assertEqual(second[:2], first)
        self.assertEqual([m["role"] for m in second[2:]], ["assistant", "tool"])
        self.assertEqual(second[2]["tool_calls"][0]["function"], {"name": LOOKUP, "arguments": '{"item": "the lamp"}'})
        self.assertEqual(second[3]["tool_call_id"], second[2]["tool_calls"][0]["id"])

        # A wrong key: the provider answers 401 and echoes the key; the check says so plainly, shows neither key
        # nor the provider's text, and asks nothing more.
        wrong = "made-up-wrong-key-" + "0" * 20
        lab.keys.write_text(json.dumps({"standin": wrong}))
        code, text = self.run_check(standin)
        self.assertEqual(code, 1, text)
        self.assertEqual(text.splitlines()[1], "The provider refused the key named standin: the provider at "
                                               "provider.test refused the key (HTTP 401). Check that key in your key "
                                               "file; it was not printed.")
        self.assertNotIn(wrong, text)
        self.assertNotIn(wrong[-12:], text)
        self.assertNotIn("Incorrect API key", text)
        self.assertEqual(len(standin.requests), 3)

        # A key file the check cannot use stops it before anything is sent.
        lab.keys.chmod(0o644)
        code, text = self.run_check(standin)
        self.assertEqual(code, 2)
        self.assertIn("The check did not start, nothing was sent: the hosted key file must not be readable by others",
                      text)
        self.assertEqual(len(standin.requests), 3)
        print(PASS_LINE)
        PARTS.add("proved")

    def test_a_model_that_cannot_use_a_tool_is_said_so_plainly(self):
        no_tools = (404, {}, {"error": {"message": "No endpoints found that support tool use", "code": 404}})
        ignores = chat.said("I looked and found nothing.")
        # what the stand-in does, how many requests that took, what the check says
        cases = {
            "answers in words": ([chat.said("Hello, I am a model.")], 1, [
                "The model answered: Hello, I am a model.",
                "No tool call: the model answered in words instead of calling the check's tool. It can talk, but this "
                "check does not show that it can do a job. Run the check once more, and if it says the same, pick "
                "another model for work."]),
            "tools refused": ([no_tools, chat.said("Hello without tools.")], 2, [
                "The model answered: Hello without tools.",
                "No tool call: the provider refused the same request with a tool in it (HTTP 404). It can talk, but it "
                "cannot do a job here. Pick another model for work."]),
            "another tool": ([asks(name="shell_run")], 1, [
                "No tool call: the model called something other than the check's tool, or left out what the tool asks "
                "for. Run the check once more, and if it says the same, pick another model for work."]),
            "no argument": ([chat.called((LOOKUP, {}))], 1, [
                "No tool call: the model called something other than the check's tool, or left out what the tool asks "
                "for. Run the check once more, and if it says the same, pick another model for work."]),
            "result not used": ([asks(), ignores], 2, [
                "The model answered: I looked and found nothing.",
                "Half a tool call: the model called the check's tool, but its answer does not use what the tool gave "
                "back. Run the check once more, and if it says the same, pick another model for work."]),
            "calls again": ([asks(), asks()], 2, [
                "Half a tool call: the model called the check's tool, but its answer does not use what the tool gave "
                "back. Run the check once more, and if it says the same, pick another model for work."]),
        }
        for name, (replies, sent, words) in cases.items():
            with self.subTest(name):
                standin = self.standin(*replies)
                code, text = self.run_check(standin)
                self.assertEqual((code, text.splitlines()[1:-1]), (1, words))
                self.assertRegex(text.splitlines()[-1], r"^Usage the provider reported: (120|240) prompt tokens")
                self.assertEqual(len(standin.requests), sent)
                self.assertNotIn(WORKS, text)
        PARTS.add("said so")

    def test_trouble_is_named_and_what_may_be_billed_is_never_sent_again(self):
        broken = (500, {}, {"error": {"message": "stand-in provider text"}})
        gone = (404, {}, {"error": {"message": "stand-in provider text"}})
        cases = {
            "breaks at once": ([broken], 1, "The check failed: the provider at provider.test answered HTTP 500"),
            "breaks at the tool's answer": ([asks(), broken], 2, "The check failed when it gave the tool's answer back: "
                                            "the provider at provider.test answered HTTP 500"),
            "no such model": ([gone, gone], 2, "The check failed: the provider at provider.test does not have that model "
                              "or address (HTTP 404)"),
        }
        for name, (replies, sent, words) in cases.items():
            with self.subTest(name):
                standin = self.standin(*replies)
                code, text = self.run_check(standin)
                self.assertEqual((code, text.splitlines()[1:]), (1, [words]))
                self.assertEqual(len(standin.requests), sent)
        with self.subTest("no answer in time"):
            standin = StandIn(self.key, self.cert, mode="hang")
            self.addCleanup(standin.thread())
            code, text = self.run_check(standin, "--seconds", "1")
            self.assertEqual(code, 1, text)
            self.assertRegex(text.splitlines()[1], r"^The check failed: .*(did not answer in time|timeout)")
            self.assertEqual(len(standin.requests), 1)

    def test_a_reply_without_usage_is_reported_as_such(self):
        quiet = reply({"role": "assistant", "content": "Reached."})
        code, text = self.run_check(self.standin(quiet))
        self.assertEqual(code, 1, text)
        self.assertIn("The model answered: Reached.", text)
        self.assertIn("Usage the provider reported: none (a hosted task on this provider would stop at once", text)

    def test_the_check_prints_nothing_a_terminal_would_obey(self):
        code, text = self.run_check(self.standin(asks(), lambda body: chat.said(
            f"\x1b]0;mine\x07\x1b[2J{given(body)}\nThe check failed: made up")))
        self.assertEqual(code, 0, text)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("\x07", text)
        self.assertEqual(len(text.splitlines()), 4)

    def test_the_check_speaks_the_anthropic_protocol_too(self):
        from test_hosted_anthropic import AnthropicStandIn, anthropic_lab, message, tool_use
        root = Path(self.folder.name) / "anthropic"
        root.mkdir()
        self.lab = anthropic_lab(root)
        counts = {"input_tokens": 15, "output_tokens": 4}

        def uses(body):
            [result] = body["messages"][-1]["content"]
            return message([{"type": "text", "text": "It is " + json.loads(result["content"])["content"]}], "end_turn",
                           counts)
        standin = self.standin(message([tool_use("toolu_1", LOOKUP, {"item": "lamp"})], "tool_use", counts), uses)
        code, text = self.run_check(standin)
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[2:], [WORKS, "Usage the provider reported: 30 prompt tokens, 8 output tokens"])
        for _, headers, body in standin.requests:
            self.assertEqual(headers["x-api-key"], self.lab.secret)
            self.assertEqual([tool["name"] for tool in body["tools"]], [LOOKUP])
        refusing = AnthropicStandIn(self.key, self.cert, mode="status", code=401)
        self.addCleanup(refusing.thread())
        code, text = self.run_check(refusing)
        self.assertEqual(code, 1, text)
        self.assertIn("The provider refused the key named standin", text)
        self.assertNotIn("stand-in provider text", text)
        self.assertNotIn(self.lab.secret, text)

    def test_the_check_speaks_the_responses_protocol_too(self):
        from test_connections import THOUGHT, answered, message, wanted
        self.lab.profile = self.lab.write_profile("responses.json", "https://provider.test/v1/responses",
                                                  protocol="responses")
        standin = self.standin(answered(THOUGHT, wanted("c1", LOOKUP, {"item": "lamp"})), lambda body: answered(
            message("It is " + json.loads(body["input"][-1]["output"])["content"])))
        code, text = self.run_check(standin)
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[2:], [WORKS, "Usage the provider reported: 100 prompt tokens, 14 output tokens"])
        # The model's own reasoning goes back with the call it led to, as this protocol wants.
        self.assertEqual([item.get("type") for item in standin.requests[1][2]["input"]],
                         [None, "reasoning", "function_call", "function_call_output"])

    def test_xenteck_hosted_check_is_the_command(self):
        from xenteck.cli import main
        out = io.StringIO()
        previous = os.umask(0o077)  # cli.main sets 077 for itself; give this test process its own back
        try:
            with redirect_stdout(out):
                with self.assertRaises(SystemExit) as caught:
                    main(["hosted", "check", "--help"])
        finally:
            os.umask(previous)
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("usage: xenteck hosted check", out.getvalue())
        self.assertIn("--hosted-keys", out.getvalue())


class AnyModelOneKey(unittest.TestCase):
    """Item 36 from Grandpa's side: his key typed once at a terminal, then two models of one provider at the same job."""

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = Lab(Path(self.folder.name))
        self.key, self.cert = certificate(self.lab.cert_dir, "provider.test")

    def tearDown(self):
        self.folder.cleanup()

    def type_the_key(self):
        """Everything `xenteck hosted key` showed on the terminal while the key was typed into it."""
        ours, theirs = pty.openpty()
        source = str(Path(xenteck.__file__).resolve().parents[1])
        env = {key: value for key, value in os.environ.items() if key != "PYTHONUNBUFFERED"} | {"PYTHONPATH": source}
        command = subprocess.Popen([sys.executable, "-c", AT_A_TERMINAL, "hosted", "key", "standin", "--hosted-keys",
                                    str(self.lab.keys)], stdin=theirs, stdout=theirs, stderr=theirs, env=env,
                                   start_new_session=True)
        os.close(theirs)
        shown, typed, end = b"", False, time.monotonic() + 30
        try:
            while time.monotonic() < end:
                if select.select([ours], [], [], 0.1)[0]:
                    try:
                        piece = os.read(ours, 4096)
                    except OSError:  # the command has gone and taken its terminal with it
                        break
                    if not piece:
                        break
                    shown += piece
                if not typed and b"nothing will show): " in shown:
                    self.hits = proc_hits(self.lab.secret)
                    os.write(ours, self.lab.secret.encode() + b"\n")
                    typed = True
            self.assertEqual(command.wait(10), 0, shown)
        finally:
            command.kill()
            command.wait()
            os.close(ours)
        return shown.decode()

    def test_two_models_do_the_same_job_on_a_key_typed_once(self):
        lab = self.lab
        lab.keys.unlink()
        shown = self.type_the_key()
        self.assertIn("Saved the key for standin.", shown)
        self.assertNotIn(lab.secret, shown)
        self.assertEqual(lab.keys.stat().st_mode & 0o777, 0o600)

        def job(name):
            return [chat.called((WRITE, {"path": f"{name}.txt", "text": f"made by {name}\n"})), chat.said(f"Wrote {name}.txt.")]
        standin = chat.Provider(self.key, self.cert, replies=[*job("first"), *job("second")])
        standin.keys = {lab.secret}
        self.addCleanup(standin.thread())
        ledger, engine = lab.runtime(lab.network(standin.port, self.cert))
        for name, model in (("first", None), ("second", "maker/other-model:free")):
            profile = hosted.PROFILE if model is None else f"{hosted.PROFILE}:{model}"
            task = ledger.create(f"Write {name}.txt", profile=profile, max_turns=OPEN_SEAT_TURNS, scopes=(
                "files:read", *lab_scopes(engine)), workspace=engine.workspace)
            self.assertEqual(asyncio.run(engine.run(task))["state"], "COMPLETE", ledger.events(task))
            self.assertEqual((lab.work / f"{name}.txt").read_text(), f"made by {name}\n")
            self.assertNotIn(lab.secret, json.dumps(ledger.events(task)))
        self.assertEqual([body["model"] for _, _, body in standin.requests],
                         ["stand-in-model"] * 2 + ["maker/other-model:free"] * 2)
        for _, headers, body in standin.requests:
            self.assertEqual(headers["authorization"], "Bearer " + lab.secret)
            names = [tool["function"]["name"] for tool in body["tools"]]
            self.assertEqual(sorted(names), sorted(hosted.plain_name(name) for name in engine.broker.specs))
            self.assertTrue(all(len(name) <= hosted.MAX_WIRE_NAME and "." not in name for name in names))
        self.assertEqual(self.hits + proc_hits(lab.secret), [])
        self.assertEqual(lab.leaked(), [])
        PARTS.add("one key")

    def test_two_tools_under_one_name_are_refused_at_the_start_and_before_any_call(self):
        lab = self.lab
        peer = {"command": "/bin/true", "tools": {}}

        def tool():
            return {"description": "Look something up", "arguments": {}, "pin": "0" * 64}
        clash = lab.private / "peers.json"
        clash.write_text(json.dumps({"version": 1, "peers": {"lab": peer | {"tools": {"old_notes": tool()}},
                                                             "lab_old": peer | {"tools": {"notes": tool()}}}}))
        clash.chmod(0o600)
        standin = chat.Provider(self.key, self.cert)
        self.addCleanup(standin.thread())
        network = lab.network(standin.port, self.cert)
        with self.assertRaisesRegex(ValueError, r"the tools mcp\.lab\.old_notes and mcp\.lab_old\.notes would reach the "
                                                r"model under one name"):
            lab.runtime(network, seat_mcp=str(clash))
        seat = hosted.provider(lab.profile, lab.keys, network=network)

        async def ask():
            tools = [{"name": name, "description": "", "parameters": {"type": "object"}} for name in ("a.b_c", "a.b.c")]
            async for _ in seat.generate([{"role": "system", "content": "x"}, {"role": "user", "content": "y"}], tools,
                                         Settings()):
                pass
        with self.assertRaisesRegex(hosted.HostedRefused, "the tools a.b_c and a.b.c would reach the model under one name"):
            asyncio.run(ask())
        self.assertEqual(standin.connections, 0)


def lab_scopes(engine):
    from xenteck.cli import open_seat_scopes
    return open_seat_scopes(engine)


if __name__ == "__main__":
    unittest.main()
