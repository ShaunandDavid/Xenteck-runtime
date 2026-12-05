"""Independent byte and audit witnesses for digest-pinned source navigation."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.engine import Engine
from xenteck.ledger import Ledger
from xenteck.models import ModelEvent, ProviderRegistry, ScriptedProvider, ToolCall
from xenteck.policy import Broker
from xenteck.workspace import Workspace


class SourceLine(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "workspace"
        self.root.mkdir()
        self.source = self.root / "panel.ts"
        self.original = ("// head\r\n\tconst loadInvoice = '🌱'; // " + "suffix " * 24 + "\r\n").encode()
        self.source.write_bytes(self.original)
        self.digest = sha256(self.original).hexdigest()
        self.workspace = Workspace(self.root)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace",
                               str(self.root), *args], capture_output=True, text=True, timeout=8)

    def test_cli_jumps_from_rank_to_exact_line_and_rejects_a_same_length_edit(self):
        rank = self.cli("rank", "load invoice", "--language", "typescript")
        self.assertEqual(rank.returncode, 0, rank.stderr)
        hit = json.loads(rank.stdout)["matches"][0]
        self.assertEqual((hit["path"], hit["line"], hit["sha256"]), ("panel.ts", 2, self.digest))
        args = ("line", hit["path"], str(hit["line"]), "--sha256", hit["sha256"])
        result = self.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        line = json.loads(result.stdout)
        self.assertEqual(line["text"], self.original.decode().splitlines()[1])
        self.assertGreater(len(line["text"]), len(hit["text"]))
        self.assertEqual(self.source.read_bytes(), self.original)
        self.source.write_bytes(self.original.replace(b"suffix", b"update"))
        stale = self.cli(*args)
        self.assertEqual(stale.returncode, 2)
        self.assertIn("source changed", stale.stderr)
        self.assertEqual(stale.stdout, "")

    async def test_rejects_invalid_unbounded_binary_and_unconfined_reads(self):
        read = self.workspace.source_line
        for number, digest, pattern in [("0", self.digest, "one-based"), ("01", self.digest, "one-based"),
                                        ("3", self.digest, "not present"), ("2", "wrong", "SHA-256")]:
            with self.assertRaisesRegex(ValueError, pattern):
                await read("panel.ts", number, digest)
        for data, pattern in [(b"bad\x00", "binary"), (b"\xff", "utf-8"),
                              (("🌱" * 400).encode(), "output limit")]:
            self.source.write_bytes(data)
            with self.assertRaisesRegex(ValueError, pattern):
                await read("panel.ts", "1", sha256(data).hexdigest())
        (self.root / "link.ts").symlink_to(self.source)
        (self.root / "hard.ts").hardlink_to(self.source)
        for path in ("link.ts", "hard.ts", ".env.local", "../panel.ts"):
            with self.assertRaises((ValueError, OSError)):
                await read(path, "1", self.digest)

    async def test_broker_reads_with_read_scope_but_cannot_with_write_scope(self):
        workspace = self.workspace
        identity = workspace.identity()
        ledger = Ledger(self.base / "state.sqlite")
        args = {"path": "panel.ts", "line": "2", "expected_sha256": self.digest}
        fixture = ScriptedProvider({
            0: (ModelEvent("tool", call=ToolCall("file.line", args)), ModelEvent("done")),
            1: (ModelEvent("text", "Verified."), ModelEvent("done")),
        })
        engine = Engine(ledger, ProviderRegistry({"fixture": fixture}), Broker(workspace.specs()), workspace=identity)
        ok = ledger.create("Read precise line", workspace=identity, scopes=("files:read",))
        deny = ledger.create("Read precise line", workspace=identity, scopes=("files:write",))
        await engine.run(ok)
        await engine.run(deny)
        result = next(e["payload"] for e in ledger.events(ok) if e["kind"] == "tool_result")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(json.loads(result["content"]), await workspace.source_line(**args))
        self.assertTrue(any(e["kind"] == "tool_denied" for e in ledger.events(deny)))
        self.assertFalse(any(e["kind"] == "tool_result" for e in ledger.events(deny)))
