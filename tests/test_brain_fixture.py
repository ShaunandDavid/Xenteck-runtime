"""Strict selected synthetic project/room/revision over real SDK stdio."""
from hashlib import sha256
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, patch

from xenteck import brain_fixture as fixture

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.shared.exceptions import McpError
    from pydantic import AnyUrl
except ImportError:
    ClientSession = None

_PROJECT = "fixture-lantern"
_ROOM = "fixture-handoff"
_URI = "xenteck-reference://workspace/brain-handoff"
_MARKER = "Real MCP stdio reopened two exact synthetic brain handoffs without tools or review authority"


class BrainFixture(unittest.IsolatedAsyncioTestCase):
    def cli(self, action, revision=1, *, project=_PROJECT, room=_ROOM, expect=None):
        args = [sys.executable, "-m", "xenteck.cli", "brain-fixture", action,
                "--project", project, "--room", room, "--revision", str(revision)]
        if expect is not None:
            args += ["--expect", expect]
        result = subprocess.run(args, capture_output=True, text=True, timeout=18)
        self.assertNotIn("PRIVATE_SENTINEL", result.stderr + result.stdout)
        return result

    def test_offline_review_binds_closed_scope_transport_revision_and_exact_snapshot(self):
        first, second = (fixture.review(_PROJECT, _ROOM, revision) for revision in (1, 2))
        self.assertNotEqual(first["request_sha256"], second["request_sha256"])
        self.assertNotEqual(first["selection"]["expected_snapshot_sha256"], second["selection"]["expected_snapshot_sha256"])
        for result in (first, second):
            self.assertEqual(result["status"], "preview_offline")
            self.assertFalse(result["contacted"] or result["authorizes_review"])
            self.assertEqual(result["selection"]["operation"], "resources/read")
            self.assertEqual(result["selection"]["transport"], "stdio")
            self.assertEqual(result["selection"]["resource"], _URI)
            self.assertNotIn("counts", result["selection"])
        p = self.cli("preview")
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(json.loads(p.stdout), first)
        with patch.dict(sys.modules, {"mcp": None}):
            self.assertEqual(fixture.review(_PROJECT, _ROOM, 1), first)

    async def test_invalid_selection_or_stale_pin_never_starts_peer(self):
        pin = fixture.review(_PROJECT, _ROOM, 1)["request_sha256"]
        with patch.object(fixture, "_read_resource", new_callable=AsyncMock) as peer:
            for project, room, revision, expected in (
                ("live-project", _ROOM, 1, pin), (_PROJECT, "other-room", 1, pin),
                (_PROJECT, _ROOM, 3, pin), (_PROJECT, _ROOM, True, pin),
                (_PROJECT, _ROOM, 2, pin), (_PROJECT, _ROOM, 1, "invalid"),
            ):
                with self.subTest(revision=revision), self.assertRaises(ValueError):
                    await fixture.observe(project, room, revision, expected)
            peer.assert_not_awaited()

    async def test_projection_requires_exact_snapshot_and_never_echoes_untrusted_errors(self):
        plan = fixture.review(_PROJECT, _ROOM, 1)
        good = fixture.snapshot(_PROJECT, _ROOM, 1)
        wire = {"source": _URI, "untrusted": True, "text": json.dumps(good, indent=2)}
        projected = fixture._result(plan, wire)
        self.assertEqual(projected["snapshot"], good)
        self.assertFalse(projected["authorizes_review"] or projected["live_brain_connected"])
        self.assertTrue(projected["untrusted"])
        mutated = (
            fixture.snapshot(_PROJECT, _ROOM, 2), good | {"room": "other-room"},
            good | {"version": True}, good | {"total": 8},
            good | {"counts": {"ready": 1, "awaiting_review": 1, "completed": 1, "blocked": 1}},
            good | {"counts": good["counts"] | {"awaiting_review": True}},
            good | {"proposal": "PRIVATE_SENTINEL"}, "PRIVATE_SENTINEL",
        )
        with patch.object(fixture, "_read_resource", new_callable=AsyncMock) as peer:
            for result in (wire | {"source": "xenteck-reference://workspace/other"}, wire | {"untrusted": False},
                           wire | {"text": wire["text"][:-1] + ', "total": 4}'},
                           wire | {"text": " " * 1025}, *(wire | {"text": json.dumps(row)} for row in mutated)):
                peer.return_value = result
                with self.assertRaises(fixture.HandoffUnavailable) as failed:
                    await fixture.observe(_PROJECT, _ROOM, 1, plan["request_sha256"])
                self.assertNotIn("PRIVATE_SENTINEL", str(failed.exception))

    @unittest.skipUnless(ClientSession is not None, "requires optional MCP SDK")
    async def test_real_peer_lists_only_one_resource_and_has_no_tools_or_prompts(self):
        params = StdioServerParameters(command=sys.executable, args=["-I", "-m", "xenteck.brain_fixture_peer", "1"])
        with open(os.devnull, "w", encoding="utf-8") as discard:
            async with stdio_client(params, errlog=discard) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    listed = await session.list_resources()
                    self.assertEqual([str(row.uri) for row in listed.resources], [_URI])
                    self.assertEqual((await session.list_tools()).tools, [])
                    self.assertEqual((await session.list_prompts()).prompts, [])
                    with self.assertRaises(McpError):
                        await session.read_resource(AnyUrl("xenteck-reference://workspace/other"))

    @unittest.skipUnless(ClientSession is not None, "requires optional MCP SDK")
    def test_cli_reads_two_fresh_exact_synthetic_snapshots_and_refuses_stale_revision(self):
        observed = []
        pins = []
        counts = ({"ready": 2, "awaiting_review": 1, "completed": 0, "blocked": 1},
                  {"ready": 1, "awaiting_review": 1, "completed": 2, "blocked": 0})
        for revision, expected in enumerate(counts, 1):
            p = self.cli("preview", revision)
            self.assertEqual((p.returncode, p.stderr), (0, ""))
            pin = json.loads(p.stdout)["request_sha256"]
            pins.append(pin)
            result = self.cli("read", revision, expect=pin)
            self.assertEqual((result.returncode, result.stderr), (0, ""))
            parsed = json.loads(result.stdout)
            self.assertEqual(parsed["status"], "fixture_snapshot_observed")
            self.assertEqual(parsed["source"], _URI)
            self.assertTrue(parsed["untrusted"])
            self.assertFalse(parsed["authorizes_review"] or parsed["live_brain_connected"])
            self.assertEqual(parsed["snapshot"]["counts"], expected)
            encoded = json.dumps(parsed["snapshot"], sort_keys=True, separators=(",", ":")).encode("ascii")
            self.assertEqual(sha256(encoded).hexdigest(), parsed["snapshot_sha256"])
            observed.append(parsed["snapshot_sha256"])
        self.assertNotEqual(*observed)
        stale = self.cli("read", 2, expect=pins[0])
        self.assertEqual((stale.returncode, stale.stdout), (2, ""))
        self.assertIn("review differs", stale.stderr)
        print(_MARKER, flush=True)
