"""Native loopback witnesses for the separate reminder and review channels."""
import asyncio
from hashlib import sha256
import json
import os
import subprocess
import sys
from time import time
import unittest

try:
    import cryptography
    import httpx
    from scripts import telegram_review_rehearsal as rehearsal
except ImportError:
    rehearsal = None


def run(*args):
    return subprocess.run([sys.executable, "-m", "scripts.telegram_review_rehearsal", *args],
                          capture_output=True, text=True, timeout=24)


@unittest.skipUnless(rehearsal, "requires optional approval and search extras")
class TelegramReviewRehearsal(unittest.TestCase):
    def test_refuses_external_input_and_unknown_scenario(self):
        for args in (("--origin", "https://untrusted.invalid"), ("--workspace", "/use-my-workspace"),
                     ("--scenario", "arbitrary")):
            with self.subTest(args=args):
                result = run(*args)
                self.assertEqual((result.returncode, result.stdout), (2, ""))

    def test_separate_signer_refuses_an_unreviewed_digest_or_decision(self):
        async def check():
            doc = {"protocol": "xenteck-human-review-v1", "channel": "telegram", "subject": rehearsal._SUBJECT,
                   "task": "1" * 32, "operation": "2" * 64, "nonce": "3" * 64,
                   "proposal_sha256": sha256(json.dumps(rehearsal._PROPOSAL, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                   "expires_at": int(time()) + 20, "decision": "allow"}
            for mutation in ({"proposal_sha256": "4" * 64}, {"decision": "deny"}, {"channel": "mcp-brain"}):
                async with rehearsal._signing_process("allow") as (child, key):
                    self.assertEqual(len(key), 32)
                    payload = json.dumps(doc | mutation, sort_keys=True, separators=(",", ":")).encode()
                    with self.assertRaisesRegex(rehearsal.WitnessFailed, "unexpected record"):
                        await rehearsal._sign(child, payload)
                    self.assertEqual(await asyncio.wait_for(child.wait(), 5), 2)
        asyncio.run(check())

    def result(self, scenario, status, decision, effects):
        process = run("--scenario", scenario)
        self.assertEqual((process.returncode, process.stderr), (0, ""))
        self.assertEqual(json.loads(process.stdout), {
            "scenario": scenario, "simulated": True, "live_delivery": False,
            "reminder": status, "reminder_authorized": False, "signed_decision": decision,
            "verified_effect_count": effects, "replay_refused": True, "invalid_signature_refused": True,
        })
        for private in ("fixture-local-user", "outcome.txt", "synthetic approval evidence",
                        "127.0.0.1", "fixture_instance", "task", "nonce", "key"):
            self.assertNotIn(private, process.stdout)

    @unittest.skipUnless(os.getenv("XENTECK_TELEGRAM_SOCKET_TEST") == "1", "requires actual loopback sockets")
    def test_real_ack_does_not_grant_and_independently_signed_allow_is_used_once(self):
        self.result("allow", "fixture_acknowledged", "allow", 1)
        print("Real loopback reminder granted nothing; a separate Ed25519 signer authorized exactly one disposable file effect")

    @unittest.skipUnless(os.getenv("XENTECK_TELEGRAM_SOCKET_TEST") == "1", "requires actual loopback sockets")
    def test_real_ack_and_independently_signed_deny_do_not_write(self):
        self.result("deny", "fixture_acknowledged", "deny", 0)

    @unittest.skipUnless(os.getenv("XENTECK_TELEGRAM_SOCKET_TEST") == "1", "requires actual loopback sockets")
    def test_real_lost_ack_stays_unconfirmed_and_signed_review_is_independent(self):
        self.result("lost-ack", "unconfirmed_no_retry", "allow", 1)
