import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck import host_preflight, policy_checks, release_evidence as evidence, runtime_checks

ROOT = Path(__file__).resolve().parents[1]


class ReleaseEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            host = host_preflight.inspect(directory, directory)
        cls.native = {"runtime": asyncio.run(runtime_checks.evaluate()),
                      "policy": asyncio.run(policy_checks.evaluate()), "host": host}

    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name)
        self.docs = deepcopy(self.native)
        self.pins = {}
        for name in self.docs:
            self.save(name)

    def save(self, role):
        path = self.root / evidence._FILES[role]
        raw = json.dumps(self.docs[role]).encode()
        path.write_bytes(raw)
        path.chmod(0o600)
        self.pins[role] = sha256(raw).hexdigest()
        return path

    def ready(self):
        self.docs["host"]["host"] = "linux"
        self.docs["host"]["ready_to_attempt"] = True
        for check in self.docs["host"]["checks"]:
            check["result"] = "pass"
            check.pop("next", None)
        self.save("host")

    def test_native_fixtures_and_host_blocker_are_separate_from_release(self):
        r = evidence.review(self.root, self.pins)
        self.assertEqual(r["status"], "host_prerequisites_blocked")
        self.assertIn("checkout", r["reports"]["host"]["blocked"])
        self.assertEqual(r["reports"]["runtime"]["groups"]["tool_calls"]["cases"], 20)
        self.assertEqual(r["reports"]["policy"]["groups"]["defensive_policy"]["controls_rejected"], 20)
        self.assertEqual(r["same_run"], "not_established")
        self.assertFalse(r["release_authorized"])
        self.ready()
        r = evidence.review(self.root, self.pins)
        self.assertEqual(r["status"], "reviewed_fixture_evidence")
        self.assertIn("independent_production_vault", r["unverified_release_gates"])
        self.assertFalse(r["release_authorized"])

    def test_consistent_failed_counterfactual_is_reported_but_forged_totals_refused(self):
        self.ready()
        policy = self.docs["policy"]
        wrong = next(row for row in policy["trials"] if not row["expected_oracle_result"])
        wrong["checks"] = dict.fromkeys(wrong["checks"], True)
        wrong["passed_oracle"] = True
        self.save("policy")
        with self.assertRaises(ValueError):
            evidence.review(self.root, self.pins)
        policy["controls_rejected"] -= 1
        policy["all_expected_outcomes"] = False
        self.save("policy")
        r = evidence.review(self.root,self.pins)
        self.assertEqual(r["status"], "fixture_oracle_mismatch")
        self.assertEqual(r["reports"]["policy"]["groups"]["defensive_policy"]["controls_rejected"], 19)

    def test_private_missing_wrong_identity_and_known_case_matrix_are_enforced(self):
        from xenteck.document_capture import StaleCapture
        with self.assertRaises(StaleCapture):
            evidence.review(self.root, self.pins | {"runtime": "0" * 64})
        runtime = self.docs["runtime"]
        old = runtime["trials"][0]
        for altered in (dict(old, case="unknown"), runtime["trials"][1], dict(old, checks={"secret": "RAW OUTPUT"})):
            runtime["trials"][0] = altered
            self.save("runtime")
            with self.assertRaisesRegex(ValueError, "runtime report refused"):
                evidence.review(self.root, self.pins)
        runtime["trials"][0] = old
        path = self.save("runtime")
        link = self.root / "other.json"
        os.link(path, link)
        with self.assertRaises(ValueError):
            evidence.review(self.root, self.pins)
        link.unlink()
        path.unlink()
        with self.assertRaises(ValueError):
            evidence.review(self.root, self.pins)

    def test_actual_cli_read_only_no_network_processes_or_raw_report_fields(self):
        host = self.docs["host"]
        row = next(c for c in host["checks"] if c["result"] == "blocked")
        row["next"] = "PRIVATE_RAW_REMEDIATION"
        self.save("host")
        guard = """
import os, sys
def offline(event,args):
    if event.startswith(('socket.', 'subprocess.', 'os.exec')) or event in {'os.rename','os.mkdir','os.unlink'}:
        raise RuntimeError(event)
    if event == 'open' and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        raise RuntimeError(event)
sys.addaudithook(offline)
from xenteck.cli import main
raise SystemExit(main(sys.argv[1:]))
"""
        cmd = [sys.executable, "-B", "-c", guard, "release-evidence", "--directory", str(self.root)]
        for key, value in self.pins.items():
            cmd.extend((f"--{key}-sha256", value))
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        result = subprocess.run(cmd, text=True, capture_output=True, timeout=8, cwd=ROOT, env=env)
        self.assertEqual((result.returncode, result.stderr), (4, ""))
        self.assertEqual(json.loads(result.stdout)["status"], "host_prerequisites_blocked")
        self.assertNotIn("PRIVATE_RAW_REMEDIATION", result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        print("Real offline release evidence CLI reviewed native reports without launching checks or authorizing release")
