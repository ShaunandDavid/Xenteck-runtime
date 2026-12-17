"""Grandpa's hosted check (run plan v9, item 22, D4): `xenteck hosted check PROFILE`, against stand-ins only.

The real check is run by Grandpa's own hand against his own provider; no Opie runs it against a real one. Here a
stand-in HTTPS provider on loopback with its own test certificate answers, and every key is made up.

Pass line: "Hosted check: against a stand-in it reported the answer and the usage and printed no key; with a
wrong key it said so plainly."
"""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from xenteck import hosted

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_hosted_seats import Lab, StandIn, certificate, reply  # noqa: E402

PASS_LINE = ("Hosted check: against a stand-in it reported the answer and the usage and printed no key; with a wrong "
             "key it said so plainly.")


class HostedCheck(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.lab = Lab(Path(self.folder.name))
        self.key, self.cert = certificate(self.lab.cert_dir, "provider.test")

    def tearDown(self):
        self.folder.cleanup()

    def run_check(self, standin, *extra):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = hosted.main(["check", str(self.lab.profile), "--hosted-keys", str(self.lab.keys), *extra],
                                   network=self.lab.network(standin.port, self.cert))
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue() + err.getvalue()

    def test_the_check_reports_the_answer_and_usage_and_a_wrong_key_plainly(self):
        lab = self.lab
        standin = StandIn(self.key, self.cert, expect=lab.secret, replies=[
            reply({"role": "assistant", "content": "The XenTeck hosted check reached me."},
                  {"prompt_tokens": 21, "completion_tokens": 9, "total_tokens": 30})])
        stop = standin.thread()
        self.addCleanup(stop)
        code, text = self.run_check(standin)
        self.assertEqual(code, 0, text)
        lines = text.splitlines()
        self.assertEqual(lines[0], "Sending one small request to provider.test (standin, model stand-in-model). The "
                                   "provider bills it as a few tokens; nothing from any workspace is sent.")
        self.assertEqual(lines[1], "The model answered: The XenTeck hosted check reached me.")
        self.assertEqual(lines[2], "Usage the provider reported: 21 prompt tokens, 9 output tokens")
        line, headers, body = standin.requests[0]
        self.assertEqual((line, headers["authorization"]), ("POST /v1/chat/completions HTTP/1.1", "Bearer " + lab.secret))
        self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
        self.assertNotIn("tools", body)
        self.assertLessEqual(body["max_tokens"], 1024)
        self.assertNotIn(lab.secret, text)

        # A wrong key: the provider answers 401 and echoes the key's tail; the check says so plainly and
        # shows neither key nor the provider's text.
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

        # A key file the check cannot use stops it before anything is sent.
        lab.keys.chmod(0o644)
        before = len(standin.requests)
        code, text = self.run_check(standin)
        self.assertEqual(code, 2)
        self.assertIn("The check did not start, nothing was sent: the hosted key file must not be readable by others",
                      text)
        self.assertEqual(len(standin.requests), before)
        print(PASS_LINE)

    def test_the_check_speaks_the_anthropic_protocol_too(self):
        from test_hosted_anthropic import AnthropicStandIn, anthropic_lab, message
        root = Path(self.folder.name) / "anthropic"
        root.mkdir()
        self.lab = anthropic_lab(root)
        standin = AnthropicStandIn(self.key, self.cert, replies=[
            message([{"type": "text", "text": "Reached you."}], "end_turn", {"input_tokens": 15, "output_tokens": 4})])
        stop = standin.thread()
        self.addCleanup(stop)
        code, text = self.run_check(standin)
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[1:], ["The model answered: Reached you.",
                                                 "Usage the provider reported: 15 prompt tokens, 4 output tokens"])
        self.assertEqual(standin.requests[0][1]["x-api-key"], self.lab.secret)
        refusing = AnthropicStandIn(self.key, self.cert, mode="status", code=401)
        stop = refusing.thread()
        self.addCleanup(stop)
        code, text = self.run_check(refusing)
        self.assertEqual(code, 1, text)
        self.assertIn("The provider refused the key named standin", text)
        self.assertNotIn("stand-in provider text", text)
        self.assertNotIn(self.lab.secret, text)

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

    def test_a_reply_without_usage_is_reported_as_such(self):
        standin = StandIn(self.key, self.cert, replies=[reply({"role": "assistant", "content": "Reached."})])
        stop = standin.thread()
        self.addCleanup(stop)
        code, text = self.run_check(standin)
        self.assertEqual(code, 0, text)
        self.assertIn("Usage the provider reported: none (a hosted task on this provider would stop at once: its caps "
                      "need the provider's counts)", text)


if __name__ == "__main__":
    unittest.main()
