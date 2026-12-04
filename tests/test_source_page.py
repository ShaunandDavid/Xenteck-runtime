"""Exercise workspace paging, change detection and the actual operator CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from xenteck.models import ToolCall
from xenteck.policy import Broker
from xenteck.workspace import Workspace


class SourcePages(unittest.IsolatedAsyncioTestCase):
    async def test_reconstructs_large_unicode_file_without_loss_or_audit_truncation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = ("abc" * 483 + "🙂 café\r\n") * 52
            (root / "long.txt").write_bytes(data.encode())
            ws = Workspace(root)
            with self.assertRaisesRegex(ValueError, "exceeds"):
                await ws.read("long.txt")
            cursor, end, pages = "", 0, []
            while cursor is not None:
                page = await ws.text_page("long.txt", cursor)
                self.assertLessEqual(len(json.dumps(page)), 1800)
                self.assertEqual(page["offset"], end)
                self.assertGreater(page["end"], end)
                end = page["end"]
                cursor = page["next_cursor"]
                pages.append(page["text"])
                self.assertLess(len(pages), 250)
            self.assertEqual("".join(pages), data)
            self.assertEqual(end, len(data.encode()))
            (root / "empty.txt").touch()
            self.assertEqual(await ws.text_page("empty.txt", ""),
                             {"offset": 0, "end": 0, "size": 0, "text": "", "next_cursor": None})

    async def test_rejects_wrong_stale_and_unsafe_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "data.txt"
            src.write_text("a" * 4500)
            (root / "other.txt").write_text(src.read_text())
            ws = Workspace(root)
            cursor = (await ws.text_page("data.txt", ""))["next_cursor"]
            for path, token in (("other.txt", cursor), ("../data.txt", ""), ("data.txt", "123")):
                with self.assertRaises((OSError, ValueError)):
                    await ws.text_page(path, token)
            src.write_text("b" * 4500)
            with self.assertRaisesRegex(ValueError, "stale"):
                await ws.text_page("data.txt", cursor)
            (root / "linked.txt").symlink_to(src)
            with self.assertRaises(OSError):
                await ws.text_page("linked.txt", "")
            (root / "hard.txt").hardlink_to(src)
            with self.assertRaisesRegex(ValueError, "regular"):
                await ws.text_page("hard.txt", "")
            for data in (b"\xff", b"\x00", b"\xc3"):
                (root / "invalid.txt").write_bytes(data)
                with self.assertRaises(ValueError):
                    await ws.text_page("invalid.txt", "")
            with (root / "big.txt").open("wb") as f:
                f.truncate(16 * 1024 * 1024 + 1)
            with self.assertRaisesRegex(ValueError, "paging size limit"):
                await ws.text_page("big.txt", "")

    def test_operator_cli_and_tool_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "note.txt").write_text("abc\n")
            result = subprocess.run([sys.executable, "-m", "xenteck.cli", "source", "--workspace", tmp,
                                     "page", "note.txt"], capture_output=True, text=True, timeout=8)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["text"], "abc\n")
            broker = Broker(Workspace(root).specs())
            call = ToolCall("file.page", {"path": "note.txt", "cursor": ""})
            self.assertEqual(broker.evaluate(call, ("files:write",))[0].outcome, "deny")
            self.assertEqual(broker.evaluate(call, ("files:read",))[0].outcome, "allow")
