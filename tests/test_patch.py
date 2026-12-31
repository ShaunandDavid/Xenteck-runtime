from pathlib import Path
import tempfile
import unittest

from xenteck.workspace import Workspace


class StructuredPatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_preview_patch_and_reverse_patch(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Workspace(temp)
            path = Path(temp) / "part.txt"
            path.write_text("size = 10\nfinish = 62\n")
            search = await ws.search("part.txt", "finish")
            self.assertEqual(search["matches"], [{"line": 2, "text": "finish = 62"}])
            preview = await ws.diff("part.txt", "size = 11\nfinish = 62\n")
            self.assertEqual(preview["sha256"], search["sha256"])
            self.assertIn("+size = 11", preview["diff"])
            applied = await ws.patch("part.txt", preview["sha256"], "size = 10", "size = 11")
            with self.assertRaisesRegex(ValueError, "is not what expected_sha256 says it is, so nothing was changed"):
                await ws.patch("part.txt", preview["sha256"], "size = 11", "size = 12")
            await ws.patch("part.txt", applied["after"], "size = 11", "size = 10")
            self.assertEqual(path.read_text(), "size = 10\nfinish = 62\n")

    async def test_overlapping_match_is_ambiguous(self):
        with tempfile.TemporaryDirectory() as temp:
            ws = Workspace(temp)
            path = Path(temp) / "sample.txt"
            path.write_text("aaa")
            result = await ws.search("sample.txt", "aa")
            with self.assertRaisesRegex(ValueError, "unambiguous"):
                await ws.patch("sample.txt", result["sha256"], "aa", "b")
            self.assertEqual(path.read_text(), "aaa")
