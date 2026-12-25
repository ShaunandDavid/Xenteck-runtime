"""Attached files and pictures in the chat window (Grandpa, 2026-12-25): what is saved, what a model is sent,
in each provider's form, and a page the model built, photographed by a real browser.

Pass line: a real browser photographed a page from the workspace; its own files loaded, a private address was
not reached, and its script error came back in words.
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory
import time
import unittest
from unittest import mock
import zlib

try:
    import httpx  # noqa: F401
    import test_chat_window as chat
    from test_chat_window import called, kinds, said
except ImportError:
    chat = None

from xenteck import anthropic_messages, conversation, hosted, openai_responses
from xenteck.context_window import compact
from xenteck.openai_compat import wire_messages, weight
from xenteck.pictures import BLIND, GONE, HELD_SECONDS, MAX_PICTURE, MAX_SHOWN, Pictures, kind_of
from xenteck.seat_browser import SeatBrowser
from xenteck.workspace import Workspace

CHROME = next((found for found in map(shutil.which, ("google-chrome", "chromium", "chromium-browser")) if found), None)


def png(red=200, side=2):
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + bytes([red, 30, 30]) * side for _ in range(side))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) +
            part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))


def images_of(body):
    """The pictures one chat-completions request carries: [(the words before it, its bytes)]."""
    return [(message["content"][0]["text"], base64.b64decode(part["image_url"]["url"].partition(",")[2]))
            for message in body["messages"] if type(message["content"]) is list
            for part in message["content"] if part["type"] == "image_url"]


def asked(window):
    """What the models were sent, without the looks at the maker's list of models."""
    return [body for _, _, body in window.provider.requests if body]


@unittest.skipUnless(chat is not None, "requires the api extra")
class InTheWindow(unittest.TestCase):
    if chat:
        setUp, tearDown, window = chat.ChatWindow.setUp, chat.ChatWindow.tearDown, chat.ChatWindow.window

    def seeing(self, *replies):
        """A window whose first model takes pictures and whose second does not."""
        window = self.window(*replies)
        rows = {"data": [dict(row, architecture={"input_modalities": ["text", "image"] if row.get("id") == "maker/one" else ["text"]})
                         for row in window.provider.catalog["data"] if type(row) is dict]}
        window.provider.catalog = rows
        return window

    def attach(self, window, name, data):
        return window.http.post("/chat/attach", params={"name": name}, content=data)

    def test_an_attached_file_is_saved_under_a_free_and_safe_name(self):
        window = self.window()
        work = window.root / "work"
        for name, path in (("print A.pdf", "attached/print_A.pdf"), ("print A.pdf", "attached/print_A-2.pdf"),
                           ("../../etc/passwd", "attached/passwd"), ("C:\\Users\\me\\.env", "attached/env"),
                           ("...", "attached/file"), ("a`b\nc.txt", "attached/a_b_c.txt"), ("Prüfung (1).xlsx", "attached/Prüfung_(1).xlsx"),
                           ("x" * 300 + ".step", "attached/" + "x" * 80 + ".step")):
            got = self.attach(window, name, b"data")
            self.assertEqual((got.status_code, got.json()["path"], got.json()["picture"]), (201, path, False), name)
            self.assertEqual((work / path).read_bytes(), b"data")
            self.assertEqual((work / path).stat().st_mode & 0o777, 0o600)
        self.assertEqual(httpx.post(window.url + "/chat/attach", params={"name": "a"}, content=b"x", trust_env=False).status_code, 401)
        with mock.patch("xenteck.chat_api.MAX_SHOWN_FILE", 10):
            self.assertEqual(self.attach(window, "big.bin", b"x" * 11).status_code, 413)
        self.assertFalse((work / "attached" / "big.bin").exists())
        shutil.rmtree(work / "attached")
        os.symlink(window.root, work / "attached")  # a link in the folder's place is never followed
        self.assertEqual(self.attach(window, "a.txt", b"x").status_code, 409)
        self.assertFalse((window.root / "a.txt").exists())

    def test_a_model_that_sees_gets_the_picture_and_one_that_does_not_is_told(self):
        window = self.seeing(said("A red part."), said("Still red."), said("I cannot see it."))
        first, second = png(200), png(90)
        one = self.attach(window, "part.png", first).json()
        self.assertEqual((one["picture"], one["shown"]), (True, True))
        note = self.attach(window, "sizes.txt", b"10 mm").json()["path"]
        key = window.post("/chats", text="What is this?", files=[one["path"], note], model="maker/one")["id"]
        view = window.rest(key)
        self.assertEqual(kinds(view, "you")[0]["text"], "What is this?\n\nAttached: `attached/part.png`, `attached/sizes.txt`")
        self.assertEqual([(item["path"], item["by"]) for item in kinds(view, "picture")], [("attached/part.png", "operator")])
        self.assertEqual(window.http.get("/chat/picture/" + kinds(view, "picture")[0]["picture"]).content, first)
        self.assertEqual(images_of(asked(window)[0]), [("[Picture from the operator, in front of you here: attached/part.png]", first)])
        # The file changes afterwards: what the model was shown does not.
        (window.root / "work" / "attached" / "part.png").write_bytes(second)
        two = self.attach(window, "other.png", second).json()["path"]
        window.post(f"/chats/{key}/messages", text="And now?", files=[two])
        window.rest(key)
        self.assertEqual([data for _, data in images_of(asked(window)[1])], [first, second])
        window.post(f"/chats/{key}/messages", text="Another model", model="maker/two")
        window.rest(key)
        body = asked(window)[2]
        self.assertEqual(images_of(body), [])
        self.assertEqual(sum(BLIND in str(message["content"]) for message in body["messages"]), 2)
        self.assertEqual(window.http.post("/chats", json={"text": "x", "files": ["../state.sqlite"]}).status_code, 404)
        self.assertEqual(window.http.get("/chat/picture/" + "0" * 64).status_code, 404)

    def test_the_window_sends_a_smaller_copy_of_a_big_picture_for_the_model(self):
        window = self.seeing(said("Seen."), said("Seen."))
        big = png(10) + b"\0" * MAX_PICTURE
        saved = self.attach(window, "photo.png", big).json()
        self.assertEqual((saved["picture"], saved["shown"]), (True, False))
        key = window.post("/chats", text="Look", files=[saved["path"]], model="maker/one")["id"]
        window.rest(key)
        self.assertEqual(images_of(asked(window)[0]), [])  # too big, and no copy was made
        copy = png(11)
        self.assertEqual(window.http.post("/chat/attach/view", params={"path": saved["path"]}, content=copy).status_code, 201)
        window.post(f"/chats/{key}/messages", text="Again", files=[saved["path"]])
        window.rest(key)
        self.assertEqual([data for _, data in images_of(asked(window)[1])], [copy])
        self.assertEqual((window.root / "work" / saved["path"]).read_bytes(), big)
        for path, data, status in (("work.txt", copy, 409), (saved["path"], b"not a picture", 422), ("attached/none.png", copy, 404)):
            self.assertEqual(window.http.post("/chat/attach/view", params={"path": path}, content=data).status_code, status)

    def test_a_model_looks_at_a_picture_in_the_middle_of_other_calls(self):
        window = self.seeing(called(("picture_look", {"path": "/workspace/chart.png"}), ("file_list", {"directory": "."})),
                             said("A red square."), called(("picture_look", {"path": "chart.png"})), said("No eyes."))
        (window.root / "work" / "chart.png").write_bytes(png())
        (window.root / "work" / "fake.png").write_bytes(b"text")
        key = window.post("/chats", text="Check the chart", model="maker/one")["id"]
        view = window.rest(key)
        self.assertEqual([item["status"] for item in kinds(view, "result")], ["ok", "ok"])
        sent = asked(window)[1]["messages"]
        self.assertEqual([m["role"] for m in sent], ["system", "user", "assistant", "tool", "tool", "user"])
        self.assertEqual(images_of(asked(window)[1]), [("[Picture that you asked to look at: chart.png]", png())])
        self.assertEqual([item["by"] for item in kinds(view, "picture")], ["model"])
        window.post(f"/chats/{key}/messages", text="And you?", model="maker/two")
        self.assertIn("cannot see pictures", kinds(window.rest(key), "result")[-1]["reason"])

    def test_a_turn_goes_on_when_the_provider_will_not_take_a_picture(self):
        # Grandpa's run of 2026-12-25, 09:27: the check of pictures at NVIDIA was down, and the turn ended there.
        self.enterContext(mock.patch.object(hosted, "BUSY_PAUSES", (0.01,) * 4))
        down = (503, {}, {"error": {"message": "content safety screening is temporarily unavailable"}})
        window = self.seeing(called(("picture_look", {"path": "chart.png"})), *[down] * 5, said("Built it; I could not see it."),
                             called(("picture_look", {"path": "chart.png"})), said("Still could not."), said("A red square."))
        (window.root / "work" / "chart.png").write_bytes(png())
        key = window.post("/chats", text="Check the chart", model="maker/one")["id"]
        view = window.rest(key)
        self.assertEqual([item["text"] for item in kinds(view, "model")], ["Built it; I could not see it."])
        self.assertEqual(kinds(view, "ended"), [])
        self.assertIn("content safety screening", kinds(view, "note")[0]["text"])
        bodies = asked(window)
        self.assertEqual([len(images_of(body)) for body in bodies], [0, 1, 1, 1, 1, 1, 0])
        self.assertIn("not taking pictures right now", bodies[-1]["messages"][-1]["content"])
        # For a while it is not tried again, and the tool says so.
        window.post(f"/chats/{key}/messages", text="Look again")
        view = window.rest(key)
        self.assertIn("not taking pictures", kinds(view, "result")[-1]["reason"])
        self.assertEqual([len(images_of(body)) for body in asked(window)[7:]], [0, 0])
        # Afterwards the picture goes out again.
        self.enterContext(mock.patch("xenteck.pictures.monotonic", lambda: time.monotonic() + HELD_SECONDS))
        window.post(f"/chats/{key}/messages", text="And now?")
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "A red square.")
        self.assertEqual(len(images_of(asked(window)[-1])), 1)
        # Trouble that has nothing to do with a picture ends the turn as before, after one try without.
        window.provider.replies[:] = [(503, {}, {"error": {"message": "all full"}})] * 10
        before = len(asked(window))
        window.post(f"/chats/{key}/messages", text="Once more")
        view = window.rest(key)
        self.assertIn("all full", kinds(view, "ended")[-1]["reason"])
        self.assertEqual([len(images_of(body)) for body in asked(window)[before:]], [1] * 5 + [0] * 5)
        self.assertFalse(Pictures("x", None).hold("x", hosted.HostedFailed("refused", http=401)))


class Forms(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        (self.root / "work").mkdir()
        self.pictures = Pictures(self.root / "pictures", Workspace(self.root / "work"))

    def test_what_is_kept_is_a_picture_under_its_own_hash(self):
        kept = self.pictures.keep(png())
        self.assertEqual(kept, {"sha256": hashlib.sha256(png()).hexdigest(), "kind": "image/png", "bytes": len(png())})
        self.assertEqual(self.pictures.keep(png()), kept)
        place = self.root / "pictures" / kept["sha256"]
        self.assertEqual((place.stat().st_mode & 0o777, len(list((self.root / "pictures").iterdir()))), (0o600, 1))
        place.write_bytes(b"changed")
        self.assertIsNone(self.pictures.load(kept["sha256"]))  # never shown under a hash that is not its own
        for bad in ("../" + kept["sha256"], "", None, "0" * 64):
            self.assertIsNone(self.pictures.load(bad))
        for data in (b"", b"<svg></svg>", b"GIF", png() + b"\0" * MAX_PICTURE):
            with self.assertRaises(ValueError):
                self.pictures.keep(data)
        self.assertEqual([kind_of(data) for data in (b"\xff\xd8\xff\xe0", b"GIF89a", b"RIFF0000WEBPVP8 ")],
                         ["image/jpeg", "image/gif", "image/webp"])

    def test_each_provider_gets_its_own_form_and_only_the_newest_pictures_go_out(self):
        kept = [self.pictures.keep(png(number)) for number in range(MAX_SHOWN + 2)]
        events = [{"kind": "assistant", "payload": {"content": "ok"}}] + [
            {"kind": conversation.PICTURE, "payload": {"path": f"{number}.png", "by": "model"} | one} for number, one in enumerate(kept)]
        history = compact({"role": "system", "content": "s"}, {"role": "user", "content": "u"}, events, 50_000)
        shown = self.pictures.shown(history, True)
        self.assertEqual(sum(bool(message.get("images")) for message in shown), MAX_SHOWN)
        self.assertEqual([GONE in message["content"] for message in shown[3:]], [True, True] + [False] * MAX_SHOWN)
        self.assertFalse(any("images" in message for message in self.pictures.shown(history, False)))
        data = base64.b64encode(png(MAX_SHOWN + 1)).decode()
        self.assertEqual(wire_messages(shown)[-1]["content"][1], {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}})
        _, turns = anthropic_messages.wire(shown)
        self.assertEqual(turns[-1]["content"][-2], {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}})
        body = openai_responses.request("m", shown, [], 10, str, openai_responses.Memory())
        self.assertEqual(body["input"][-1]["content"][1], {"type": "input_image", "image_url": "data:image/png;base64," + data})
        # A picture counts as a picture against the model's window, not as a megabyte of text.
        heavy = [{"role": "user", "content": "x", "images": [{"kind": "image/png", "data": "A" * 3_000_000}]}]
        self.assertLess(weight({"messages": wire_messages(heavy)}, heavy), 10_000)


@unittest.skipUnless(chat and CHROME and os.geteuid() != 0, "needs the api extra, Chrome or Chromium and an ordinary user")
class BuiltPage(unittest.TestCase):
    def test_a_page_from_the_workspace_is_photographed(self):
        with TemporaryDirectory() as folder:
            work = Path(folder).resolve() / "work"
            (work / "site").mkdir(parents=True)
            (work / "site" / "index.html").write_text(
                "<title>Bore calc</title><link rel=stylesheet href=look.css><h1 id=h>no script</h1><img src=gone.png>"
                "<script src=app.js></script><script src='https://localhost/x.js'></script><script>missing()</script>")
            (work / "site" / "look.css").write_text("body{background:rgb(0,128,0)}")
            (work / "site" / "app.js").write_text("document.getElementById('h').textContent = 'RPM 1200 ' + getComputedStyle(document.body).backgroundColor")
            (work / ".env").write_text("SECRET=1")
            pictures = Pictures(Path(folder) / "pictures", Workspace(work), SeatBrowser(CHROME))
            seen = asyncio.run(pictures.look("site/index.html"))
            self.assertEqual((seen["title"], seen["text"].strip()), ("Bore calc", "RPM 1200 rgb(0, 128, 0)"))
            self.assertEqual(seen["picture"]["kind"], "image/jpeg")
            self.assertEqual(kind_of(pictures.load(seen["picture"]["sha256"])), "image/jpeg")
            self.assertTrue(any("missing is not defined" in said for said in seen["errors"]), seen["errors"])
            self.assertEqual(seen["not found"], ["site/gone.png"])
            self.assertTrue(any(said.startswith("https://localhost/x.js") for said in seen["not reached"]), seen)
            self.assertNotIn(str(work), json.dumps(seen))
            for path in ("nothing.html", ".env.html", "../x.html"):
                with self.assertRaises(ValueError):
                    asyncio.run(pictures.look(path))
        print("A real browser photographed a page from the workspace: its own files loaded, a private address was "
              "not reached, and its script error came back in words")

    def test_a_picture_too_big_for_a_model_is_looked_at_smaller(self):
        # Grandpa's run of 2026-12-25, 15:25: a 5.4 MB picture was refused, and the model had to shrink it itself.
        with TemporaryDirectory() as folder:
            work = Path(folder).resolve() / "work"
            work.mkdir()
            big = png(200, 1400) + b"\0" * 5_400_000
            (work / "photo.jpg").write_bytes(big)  # a PNG by its bytes, as his was
            (work / "broken.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 5_400_000)
            pictures = Pictures(Path(folder) / "pictures", Workspace(work), SeatBrowser(CHROME))
            seen = asyncio.run(pictures.look("photo.jpg"))
            self.assertIn("The file is 5.4 MB, so this is a smaller view of it", seen["note"])
            self.assertEqual((seen["path"], seen["picture"]["kind"]), ("photo.jpg", "image/jpeg"))
            self.assertLess(seen["picture"]["bytes"], MAX_PICTURE)
            self.assertEqual((work / "photo.jpg").read_bytes(), big)
            with self.assertRaisesRegex(ValueError, "Make a smaller copy"):
                asyncio.run(pictures.look("broken.png"))


if __name__ == "__main__":
    unittest.main()
