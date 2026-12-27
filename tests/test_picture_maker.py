"""Making pictures in the chat window (picture_maker.py; Grandpa's list of 2026-12-25). OpenRouter is a stand-in over
https on loopback with a made-up key; no real picture is made and no money is spent.

Pass line: with OpenRouter connected a picture model was picked for him, and a model's picture was saved, shown and
counted in the conversation's cost; Off took the tool away and stayed off; his key went only to the picture model's host.
"""
import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

try:
    import httpx  # noqa: F401
    from test_connections import KEYS, ApisWindow
    from test_chat_window import called, kinds, said
except ImportError:
    ApisWindow = None

from xenteck import tryout
from xenteck.picture_maker import MAX_AT_ONCE, SEEN, PictureMaker, listed

PASS_LINE = ("With OpenRouter connected a picture model was picked for him, and a model's picture was saved, shown and counted "
             "in the conversation's cost; Off took the tool away and stayed off; his key went only to the picture model's host")
JPEG = b"\xff\xd8\xff\xe0" + b"made up"
PNG = b"\x89PNG\r\n\x1a\n" + b"made up"
PAINTERS = {"data": [
    {"id": "maker/plain", "name": "Plain", "supported_parameters": {"resolution": {"type": "enum", "values": ["2K"]}}},
    {"id": "meta/muse-image-2", "name": "Muse Image 2", "supported_parameters": {
        "aspect_ratio": {"type": "enum", "values": ["1:1", "16:9", "auto", 7]}, "input_references": {"type": "range", "min": 0, "max": 4},
        "resolution": {"type": "enum", "values": ["1K", "2K"]}}}, {"id": "bad id"}, 7]}


def made(data, cost=0.01, **more):
    return {"created": 1, "data": [{"b64_json": base64.b64encode(data).decode()}], "usage": {
        "prompt_tokens": 0, "completion_tokens": 1120, "total_tokens": 1120, "cost": cost}} | more


class PaintWindow(ApisWindow or object):
    def beside(self, apis):
        self.maker = PictureMaker(self.config / "picture-model.json", apis, tryout.private_write)
        return {"picture_maker": self.maker}


@unittest.skipIf(ApisWindow is None, "the api and test-api extras are not installed")
class MakingPictures(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def window(self, picked="meta/muse-image-2"):
        window = PaintWindow(self.root)
        self.addCleanup(window.close)
        window.provider.painters = PAINTERS
        if picked is not None:
            window.post("/chat/apis", api="openrouter", key=KEYS["openrouter"])
        if picked:
            window.post("/chat/picture-model", model=picked)
        return window

    def ask(self, window, *replies, text="Draw me a gear"):
        window.provider.replies = list(replies)
        key = window.post("/chats", text=text)["id"]
        return key, window.rest(key)

    def tools(self, window):
        body = next(body for line, _, body in reversed(window.provider.requests) if "/chat/completions" in line)
        return {tool["function"]["name"]: tool["function"] for tool in body["tools"]}

    def test_from_no_picture_model_to_a_picture_in_the_conversation(self):
        window = self.window(picked=None)
        self.assertEqual(window.http.get("/chat/picture-model").json(), {"offered": True, "ready": False, "off": False, "model": None})
        self.assertIn("OpenRouter, and it is not connected", window.http.get("/chat/picture-models").text)
        self.assertNotIn("picture.make", window.maker.engine.broker.specs)  # no key that makes pictures, no picture tool
        self.assertFalse(any("/images" in line for line, _, _ in window.provider.requests))
        # Connecting OpenRouter picks the picture model for him: its most used one. That asked for a list and made nothing.
        window.post("/chat/apis", api="openrouter", key=KEYS["openrouter"])
        self.assertEqual(window.http.get("/chat/picture-model").json(), {"offered": True, "ready": True, "off": False, "model": {
            "id": "meta/muse-image-2", "name": "Muse Image 2", "price": SEEN["meta/muse-image-2"], "last": None, "auto": True}})
        self.assertEqual([line.split()[:2] for line, _, _ in window.provider.requests if "/images" in line], [["GET", "/api/v1/images/models"]])
        rows = window.http.get("/chat/picture-models").json()
        self.assertEqual([(row["id"], row["price"], row["changes"]) for row in rows],
                         [("meta/muse-image-2", SEEN["meta/muse-image-2"], True), ("maker/plain", "", False)])
        self.ask(window, said("I can draw."))
        self.assertIn("Make a picture from words with Muse Image 2, this window's picture model.", self.tools(window)["picture_make"]["description"])
        self.assertEqual(set(self.tools(window)["picture_make"]["parameters"]["properties"]), {"prompt", "path", "shape", "change"})
        # A model he picks himself is his pick; one OpenRouter does not list is refused.
        picked = window.post("/chat/picture-model", model="meta/muse-image-2")["model"]
        self.assertEqual((picked["name"], picked["auto"]), ("Muse Image 2", False))
        self.assertEqual(window.http.post("/chat/picture-model", json={"model": "maker/nobody"}).status_code, 422)

        key, view = self.ask(window, called(("picture_make", {"prompt": "A brass gear", "path": "art/gear.png", "shape": "16:9"})),
                             made(JPEG), said("There is your gear."))
        self.assertEqual((self.root / "work" / "art" / "gear.jpg").read_bytes(), JPEG)  # named for what it is
        [shot] = kinds(view, "picture")
        self.assertEqual((shot["path"], shot["by"], window.http.get("/chat/picture/" + shot["picture"]).content), ("art/gear.jpg", "made", JPEG))
        posts = [(line.split()[1], headers["authorization"], body) for line, headers, body in window.provider.requests if line.startswith("POST")]
        path, sent_key, body = posts[-2]
        self.assertEqual((path, sent_key), ("/api/v1/images", "Bearer " + KEYS["openrouter"]))
        self.assertEqual(body, {"model": "meta/muse-image-2", "prompt": "A brass gear", "aspect_ratio": "16:9", "resolution": "1K"})
        plain = view["usage"]["cost"]
        self.assertGreaterEqual(plain, 0.01)
        self.assertEqual(next(chat for chat in window.http.get("/chats").json() if chat["id"] == key)["cost"], plain)
        self.assertEqual(window.http.get("/chat/picture-model").json()["model"]["last"], 0.01)
        everything = json.dumps([view, posts[-1][2], window.http.get("/chat/picture-model").json()])
        self.assertNotIn(KEYS["openrouter"], everything)
        # Off takes the tool away, and it stays off: no model is picked for him again, by the list or by a restart.
        self.assertEqual(window.post("/chat/picture-model", model=""), {"offered": True, "ready": True, "off": True, "model": None})
        self.ask(window, said("Off."))
        self.assertNotIn("picture_make", self.tools(window))
        window.http.get("/chat/picture-models")
        window.http.close()
        window.server.should_exit = True
        window.thread.join(15)
        window.start()
        self.assertEqual(window.http.get("/chat/picture-model").json()["off"], True)
        self.ask(window, said("Still off."))
        self.assertNotIn("picture_make", self.tools(window))
        # With nothing saved, a window that starts with OpenRouter connected settles it by itself, as it did on connecting.
        (window.config / "picture-model.json").unlink()
        window.http.close()
        window.server.should_exit = True
        window.thread.join(15)
        window.start()
        for _ in range(200):
            if window.http.get("/chat/picture-model").json()["model"]:
                break
            time.sleep(0.02)
        self.assertEqual(window.http.get("/chat/picture-model").json()["model"]["auto"], True)
        self.ask(window, said("On again."))
        self.assertIn("picture_make", self.tools(window))
        # Without OpenRouter there is nothing to make pictures with, so the tool goes with the key.
        window.post("/chat/apis/openrouter/remove")
        self.assertNotIn("picture.make", window.maker.engine.broker.specs)
        self.assertNotIn(KEYS["openrouter"], json.dumps(window.http.get("/chat/picture-model").json()))
        print(PASS_LINE)

    def test_changing_a_picture_and_never_saving_over_a_file(self):
        window = self.window()
        (self.root / "work" / "gear.png").write_bytes(PNG)
        self.ask(window, called(("picture_make", {"prompt": "Make it red", "path": "gear.png", "change": "gear.png"})), made(PNG), said("Red."))
        self.assertEqual(sorted(path.name for path in (self.root / "work").iterdir()), ["gear-2.png", "gear.png"])
        body = next(body for line, _, body in window.provider.requests if "POST /api/v1/images" in line)
        self.assertEqual(body["input_references"], [{"type": "image_url", "image_url": {
            "url": "data:image/png;base64," + base64.b64encode(PNG).decode()}}])
        window.post("/chat/picture-model", model="maker/plain")
        self.ask(window, said("ok"))
        self.assertEqual(set(self.tools(window)["picture_make"]["parameters"]["properties"]), {"prompt", "path"})

    def test_what_goes_wrong_is_said_and_nothing_is_sent_twice(self):
        window = self.window()

        def trouble(reply, **arguments):
            before = sum("POST /api/v1/images" in line for line, _, _ in window.provider.requests)
            _, view = self.ask(window, called(("picture_make", {"prompt": "A gear", "path": "g.png"} | arguments)), *reply, said("ok"))
            return kinds(view, "result")[0], sum("POST /api/v1/images" in line for line, _, _ in window.provider.requests) - before
        for reply, sent, words in (
                ([(402, {}, {"error": {"message": "no credit"}})], 1, "has no credit left"),
                ([(400, {}, {"error": {"message": "SECRET WORDS OF THE PROVIDER"}})], 1, "would not make that picture (HTTP 400)"),
                ([(503, {}, {"error": {"message": "full"}})], 1, "is busy"),
                ([{"created": 1, "data": []}], 1, "may have been charged"),
                ([made(b"<svg/>")], 1, "not a picture this runtime can show")):
            with self.subTest(words):
                result, count = trouble(reply)
                self.assertEqual((result["status"], count), ("error", sent))
                self.assertIn(words, result["reason"])
                self.assertNotIn("SECRET", json.dumps(result))
        for arguments, words in (({"shape": "5:1"}, "makes these shapes: 1:1, 16:9"), ({"prompt": " "}, "what the picture should show"),
                                 ({"path": "../out.png"}, "invalid workspace path"), ({"change": "nothing.png"}, "no such file")):
            with self.subTest(words):
                result, count = trouble([], **arguments)
                self.assertEqual((result["status"], count), ("error", 0))  # refused before anything is paid for
                self.assertIn(words, result["reason"])
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_no_more_than_ten_for_one_message(self):
        window = self.window()
        one = lambda number: called(("picture_make", {"prompt": "A gear", "path": f"g{number}.png"}))  # noqa: E731
        replies = [reply for number in range(MAX_AT_ONCE) for reply in (one(number), made(PNG))]
        key, view = self.ask(window, *replies, one(99), said("Ten."))
        self.assertEqual(len(list((self.root / "work").iterdir())), MAX_AT_ONCE)
        self.assertIn("is the most for one message", kinds(view, "result")[-1]["reason"])
        window.provider.replies = [one(100), made(PNG), said("One more.")]
        window.post(f"/chats/{key}/messages", text="Go on")
        window.rest(key)
        self.assertTrue((self.root / "work" / "g100.png").exists())
        # A helper gets no pictures of its own, or ten would be ten for each of them.
        engine = window.maker.engine
        child = engine.broker.specs["agent.run"].handler.__self__._create(key, "Draw", 3)
        self.assertEqual([("picture:make" in json.loads(engine.ledger.get(one)["scopes"])) for one in (key, child)], [True, False])

    def test_the_list_is_read_field_by_field(self):
        self.assertEqual([row["id"] for row in listed(json.dumps(PAINTERS).encode())], ["meta/muse-image-2", "maker/plain"])
        self.assertEqual(listed(json.dumps(PAINTERS).encode())[0]["shapes"], ["1:1", "16:9"])
        with self.assertRaisesRegex(ValueError, "could not be read"):
            listed(b"[]")


if __name__ == "__main__":
    unittest.main()
