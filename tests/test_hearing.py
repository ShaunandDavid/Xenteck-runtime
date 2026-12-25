"""Talking to the chat window (Grandpa, 2026-12-25): the engine's own program, the one download, and the routes.

A stand-in engine speaks hearing.py's protocol here. XENTECK_VOICE_MODEL=/path/to/the/model runs the real one
on a clip in XENTECK_VOICE_CLIP (16-bit, 16,000 a second, raw) and prints what it heard.
"""
from array import array
import asyncio
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

try:
    import httpx  # noqa: F401
    import test_chat_window as chat
except ImportError:
    chat = None

from xenteck import hearing
from xenteck.hearing import Hearing, fetched, heard, tidy

ENGINE = """
import json, os, sys, time
while len(head := sys.stdin.buffer.read(4)) == 4:
    sound = sys.stdin.buffer.read(int.from_bytes(head, "little"))
    if sound[:4] == b"DIE!": sys.exit(3)
    if sound[:4] == b"HANG": time.sleep(60)
    if sound[:4] == b"ODD!": print(json.dumps({"error": "BackendError"}), flush=True); continue
    print(json.dumps({"text": f"{len(sound)} bytes, program {os.getpid()}, " + ",".join(sorted(os.environ))}), flush=True)
"""
BYTES = b"a voice model" * 1000
MODEL = {"name": "voice.gguf", "url": "https://models.test/voice.gguf", "size": len(BYTES), "sha256": sha256(BYTES).hexdigest()}


def tone(seconds, loud):
    return array("h", (int(loud * 32767 * math.sin(n / 9)) for n in range(int(seconds * hearing.RATE))))


def brings(data):
    def fetch(url, part, most, count):
        Path(part).write_bytes(data)
        count(len(data))
        return sha256(data).hexdigest()
    return fetch


class Engine(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def ears(self, *, there=True, fetch=None):
        ears = Hearing(Path(self.folder.name) / "voice", MODEL, command=[sys.executable, "-c", ENGINE], fetch=fetch)
        if there:
            ears.folder.mkdir(exist_ok=True)
            ears.path.write_bytes(BYTES)
        return ears

    def test_one_program_answers_clip_after_clip_and_holds_no_key(self):
        async def go():
            ears = self.ears()
            with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "made-up"}):
                said = [await ears.words(b"\1\0" * size) for size in (100, 9_000)]
            program = ears._program
            await ears.close()
            return said, program
        (first, second), program = asyncio.run(go())
        self.assertTrue(first.startswith("200 bytes") and second.startswith("18000 bytes"))
        self.assertEqual(first.split(", ")[1], second.split(", ")[1])
        self.assertNotIn("OPENROUTER", first)
        self.assertIsNotNone(program.returncode)

    def test_an_engine_that_falls_over_or_hangs_is_started_again(self):
        async def go():
            ears = self.ears()
            for wrong in (b"DIE!", b"ODD!"):
                with self.assertRaisesRegex(ValueError, "once more"):
                    await ears.words(wrong)
                self.assertIn("8 bytes", await ears.words(b"12345678"))
            with mock.patch("xenteck.hearing.PATIENCE", 0.3), self.assertRaisesRegex(ValueError, "once more"):
                await ears.words(b"HANG")
            self.assertIn("6 bytes", await ears.words(b"123456"))
            for wrong in (b"123", b"\0" * (hearing.MAX_SOUND + 2)):
                with self.assertRaisesRegex(ValueError, "10 minutes"):
                    await ears.words(wrong)
            await ears.close()
        asyncio.run(go())

    def test_it_gives_its_memory_back_after_a_while(self):
        async def go():
            ears = self.ears()
            with mock.patch("xenteck.hearing.IDLE", 0.05):
                await ears.words(b"1234")
                for _ in range(100):
                    if ears._program is None:
                        break
                    await asyncio.sleep(0.02)
            gone = ears._program is None
            self.assertIn("2 bytes", await ears.words(b"12"))
            await ears.close()
            return gone
        self.assertTrue(asyncio.run(go()))

    def test_only_the_right_file_is_ever_used(self):
        async def go():
            for fetch, trouble in ((brings(b"x" * len(BYTES)), "not the file"), (mock.Mock(side_effect=OSError("reset")), "broke off")):
                ears = self.ears(there=False, fetch=fetch)
                with self.assertRaisesRegex(ValueError, "not on this machine"):
                    await ears.words(b"12")
                ears.get()
                await ears.fetching
                self.assertIn(trouble, ears.state()["trouble"])
                self.assertEqual((ears.state()["ready"], list(ears.folder.iterdir())), (False, []))
            ears = self.ears(there=False, fetch=brings(BYTES))
            ears.get()
            self.assertTrue(ears.state()["fetching"])
            await ears.fetching
            self.assertEqual((ears.state()["ready"], ears.state()["trouble"]), (True, ""))
            self.assertEqual(ears.folder.stat().st_mode & 0o777, 0o700)
        asyncio.run(go())

    def test_the_download_stays_on_https_and_within_its_size(self):
        from io import BytesIO
        part = Path(self.folder.name) / "part"
        seen = []
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=lambda url, timeout: BytesIO(BYTES)):
            self.assertEqual(fetched(MODEL["url"], part, len(BYTES), seen.append), MODEL["sha256"])
            self.assertEqual((part.stat().st_size, seen[-1], part.stat().st_mode & 0o777), (len(BYTES), len(BYTES), 0o600))
            with self.assertRaisesRegex(ValueError, "not the file"):
                fetched(MODEL["url"], part, 100, seen.append)
        self.assertTrue(hearing.MODEL["url"].startswith("https://huggingface.co/") and len(hearing.MODEL["sha256"]) == 64)


class Words(unittest.TestCase):
    def test_ums_go_and_the_sentence_closes_up(self):
        for said, kept in (("Yeah, so, uh, I was thinking.", "Yeah, so I was thinking."), ("Uh, set the bore.", "Set the bore."),
                           ("So. Um, go on, uh.", "So. go on."), ("The umbrella, uh-huh, is dumb.", "The umbrella, uh-huh, is dumb."), ("um", "")):
            self.assertEqual(tidy(said), kept)

    def test_a_muted_microphone_is_told_from_a_quiet_room(self):
        self.assertFalse(heard(array("h", bytes(hearing.RATE * 4))))
        self.assertTrue(heard(array("h", bytes(hearing.RATE * 4)) + tone(0.2, 0.002)))

    @unittest.skipUnless(os.environ.get("XENTECK_VOICE_MODEL") and os.environ.get("XENTECK_VOICE_CLIP"), "needs the voice model")
    def test_the_real_engine(self):
        path = Path(os.environ["XENTECK_VOICE_MODEL"])
        ears = Hearing(path.parent)

        async def go():
            said = await ears.words(Path(os.environ["XENTECK_VOICE_CLIP"]).read_bytes()), await ears.words(bytes(64_000)), await ears.words(b"\1\0")
            await ears.close()
            return said
        said = asyncio.run(go())
        self.assertEqual(said[1:], ("", ""))
        self.assertGreater(len(said[0].split()), 3)
        print("The real voice model heard:", json.dumps(said[0]))


@unittest.skipUnless(chat is not None, "requires the api extra")
class InTheWindow(unittest.TestCase):
    if chat:
        setUp, tearDown, window = chat.ChatWindow.setUp, chat.ChatWindow.tearDown, chat.ChatWindow.window

    def test_he_gets_the_model_once_and_talks(self):
        ears = Hearing(Path(self.folder.name) / "voice", MODEL, command=[sys.executable, "-c", ENGINE], fetch=brings(BYTES))
        window = self.window(hearing=ears)
        state = window.http.get("/chat/voice").json()
        self.assertEqual((state["offered"], state["ready"], state["size"]), (True, False, len(BYTES)))
        self.assertEqual(window.http.post("/chat/voice/words", content=b"1234").status_code, 422)
        window.post("/chat/voice/get")
        for _ in range(200):
            if window.http.get("/chat/voice").json()["ready"]:
                break
        self.assertTrue(window.http.post("/chat/voice/words", content=b"1234").json()["text"].startswith("4 bytes"))
        self.assertNotIn("hearing", window.http.get("/chat/setup").json())
        for method, path in (("GET", "/chat/voice"), ("POST", "/chat/voice/get"), ("POST", "/chat/voice/words")):
            self.assertEqual(httpx.request(method, window.url + path, trust_env=False).status_code, 401)

    def test_a_window_that_cannot_listen_says_so(self):
        window = self.window()
        self.assertEqual(window.http.get("/chat/voice").json(), {"offered": False})
        self.assertEqual([window.http.post(path, content=b"12").status_code for path in ("/chat/voice/get", "/chat/voice/words")], [409, 409])


if __name__ == "__main__":
    unittest.main()
