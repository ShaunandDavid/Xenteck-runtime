"""Verify simultaneous overlap, exact routes, and independent terminal outcomes."""
import asyncio
import json
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

from test_pty_rehearsal import IMAGE, IMAGE_ID, LIVE, inspection_doc
from xenteck.pty_rehearsal import _Pair, _SOCKET, _exchange, _qualify_pair, qualify
from xenteck.sandbox import SandboxUnavailable

_OBSERVED = {
    "status": "isolated_bash_pty_pair_fixture", "operator_shell_enabled": False, "overlap_verified": True,
    "cases": {
        "two_turns": {"outcome": "state_preserved", "input_records": 2, "container_removed": True},
        "invalid": {"outcome": "invalid_refused", "input_records": 2, "container_removed": True},
    }
}


class PairedPTY(unittest.IsolatedAsyncioTestCase):
    async def rehearsal(self, *, crossed=False, remaining=False):
        containers = {}
        names = {}
        firsts = set()
        seconds = set()
        removals = set()
        absent = set()

        async def docker(args, limit):
            op, *rest = args
            if op == "create":
                identity = str(len(names) + 1) * 64
                names[identity] = rest[rest.index("--name") + 1]
                containers[identity] = ("created", None)
                return 0, identity.encode()
            if op == "inspect":
                identity = rest[-1]
                state, exit_code = containers[identity]
                doc = inspection_doc() | {"Id": identity, "Name": "/" + names[identity]}
                doc["State"] = {"Status": state, "Running": state == "running", "ExitCode": exit_code}
                return 0, json.dumps([doc]).encode()
            if op == "rm":
                identity = rest[-1]
                removals.add(identity)
                if not (remaining and identity == "2" * 64):
                    del containers[identity]
                return 0, b""
            if op == "ps":
                subject = rest[-1]
                self.assertTrue(subject.startswith(("id=", "name=^/xenteck-pty-")))
                match = next((i for i, n in names.items() if subject in {f"id={i}", f"name=^/{n}$"}), None)
                self.assertIsNotNone(match)
                if match in containers:
                    return 0, match.encode()
                absent.add(subject)
                return 0, b""
            self.fail(f"unexpected Docker operation: {op}")

        async def attached(base, identity, scenario, callback, *, prefix, fence=None):
            self.assertIn(prefix, {"A", "B"})
            self.assertEqual(scenario, {"A": "two_turns", "B": "invalid"}[prefix])
            containers[identity] = ("running", None)
            # Give both fake Bash processes the same namespace-local PID.
            # Correct attribution must come from each transport and its tokens.
            first = prefix + "1"
            second = prefix + "2"
            check = self

            class Pipe:
                turn = 0

                async def line(self):
                    self.turn += 1
                    if self.turn == 1:
                        return "READY 7"
                    if self.turn == 2:
                        return f"FIRST 7 {first}"
                    if prefix == "B":
                        return "DONE 7 A1 A2" if crossed else "REFUSED"
                    return f"DONE 7 {first} {second}"

                async def send(self, data):
                    if self.turn == 1:
                        check.assertEqual(data, first.encode() + b"\n")
                        firsts.add(prefix)
                        check.assertEqual(seconds, set())
                    else:
                        check.assertEqual(firsts, {"A", "B"})
                        check.assertEqual(data, b"?\n" if prefix == "B" else b"A2\n")
                        seconds.add(prefix)

                async def finish(self):
                    containers[identity] = ("exited", 21 if prefix == "B" else 0)

            return await _exchange(Pipe(), scenario, first, second, callback)

        with (patch("xenteck.pty_rehearsal.socket_identity", return_value="owned"),
              patch("xenteck.pty_rehearsal._attached", side_effect=attached),
              patch("xenteck.pty_rehearsal.ProjectTests.docker", side_effect=docker)):
            if crossed or remaining:
                with self.assertRaisesRegex(SandboxUnavailable, "overlap, outcomes or cleanup"):
                    await asyncio.wait_for(_qualify_pair([], _SOCKET, "owned", IMAGE, IMAGE_ID), 3)
            else:
                self.assertEqual(await asyncio.wait_for(_qualify_pair([], _SOCKET, "owned", IMAGE, IMAGE_ID), 3),
                                 _OBSERVED)
        self.assertEqual(seconds, {"A", "B"})
        self.assertEqual(removals, set(names))
        self.assertEqual(len(absent), 2 if remaining else 4)

    async def test_two_members_must_overlap_and_keep_refusal_separate(self):
        await self.rehearsal()

    async def test_crossed_output_and_incomplete_cleanup_never_claim_success(self):
        await self.rehearsal(crossed=True)
        await self.rehearsal(remaining=True)

    async def test_duplicate_identity_and_incompatible_modes_fail_closed(self):
        pair = _Pair()
        pair.claim("A", "4" * 64)
        with self.assertRaisesRegex(SandboxUnavailable, "not independent"):
            pair.claim("B", "4" * 64)
        with patch("xenteck.pty_rehearsal.socket_identity") as peek:
            for args in ({"observe_lifecycle": True}, {"background_jobs": True},
                         {"evidence_directory": "/unused"}, {"socket": "/unselected"}):
                with self.assertRaises(ValueError):
                    await qualify(IMAGE, "/usr/bin/docker", paired_sessions=True, **args)
            peek.assert_not_called()


@unittest.skipUnless(LIVE, "requires pinned Docker/Bash fixture")
class DockerPairedPTY(unittest.TestCase):
    def test_real_pinned_pair_overlaps_with_independent_completion_refusal_and_cleanup(self):
        self.assertTrue(shutil.which("docker"))
        result = subprocess.run([sys.executable, "-m", "xenteck.pty_rehearsal", "--image", LIVE,
                                 "--paired-sessions"], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), _OBSERVED)
        print("Real isolated Bash PTY pair overlapped and independently verified completion refusal and cleanup")
