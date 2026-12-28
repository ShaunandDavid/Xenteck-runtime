"""Making pictures in the chat window (picture_maker.py; Grandpa's list of 2026-12-25). OpenRouter is a stand-in over
https on loopback with a made-up key; no real picture is made and no money is spent.

Pass line: with OpenRouter connected a picture model was picked for him, and a model's picture was saved, shown and
counted in the conversation's cost; Off took the tool away and stayed off; his key went only to the picture model's host.
"""
import asyncio
import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import unittest.mock

try:
    import httpx  # noqa: F401
    from test_connections import KEYS, ApisWindow
    from test_chat_window import HOST, called, kinds, said
except ImportError:
    ApisWindow = None

from xenteck import picture_maker, tryout
from xenteck.picture_maker import MAX_AT_ONCE, MAX_CLIPS, SEEN, PictureMaker, filmed, listed

PASS_LINE = ("With OpenRouter connected a picture model was picked for him, and a model's picture was saved, shown and counted "
             "in the conversation's cost; Off took the tool away and stayed off; his key went only to the picture model's host")
VIDEO_LINE = ("No video tool until he picked a video model; then a clip was asked for, waited for and fetched from OpenRouter "
              "alone, saved and counted in the conversation's cost; one from a picture sent that picture; three for one message at most")
LOST_LINE = ("A picture that was made and charged and then could not be saved said so, with its cost in the conversation's total; one that "
             "was saved but could not be shown, or whose price could not be noted, was still a finished picture")
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"made up"
FILMERS = {"data": [
    {"id": "maker/words-only", "name": "Words Only", "supported_durations": None, "supported_resolutions": ["4K"],
     "supported_aspect_ratios": [], "supported_frame_images": None, "generate_audio": False, "pricing_skus": {"per-generation": "1"}},
    {"id": "google/veo-3.1", "name": "Veo 3.1", "supported_durations": [8, 4, 6, "x", 999], "supported_resolutions": ["1080p", "720p"],
     "supported_aspect_ratios": ["16:9", "9:16", 7], "supported_frame_images": ["first_frame", "last_frame"], "generate_audio": True,
     "pricing_skus": {"duration_seconds_with_audio": "0.40", "duration_seconds_without_audio": "0.20", "cents_per_second_4k": "90"}},
    {"id": "bad id"}, 7]}
JOB = "/api/v1/videos/job-1"
JPEG = b"\xff\xd8\xff\xe0" + b"made up"
PNG = b"\x89PNG\r\n\x1a\n" + b"made up"
PAINTERS = {"data": [
    {"id": "maker/plain", "name": "Plain", "supported_parameters": {"resolution": {"type": "enum", "values": ["2K"]}}},
    {"id": "meta/muse-image-2", "name": "Muse Image 2", "supported_parameters": {
        "aspect_ratio": {"type": "enum", "values": ["1:1", "16:9", "auto", 7]}, "input_references": {"type": "range", "min": 0, "max": 4},
        "resolution": {"type": "enum", "values": ["1K", "2K"]}}}, {"id": "bad id"}, 7]}


def full_disk(fd, data):
    """A disk that fills in the middle of a file: some of it is written, then no more."""
    with os.fdopen(fd, "wb") as file:
        file.write(data[:12])
    raise OSError(28, "No space left on device")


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
                ([(502, {}, {"error": {"message": "SECRET WORDS OF THE PROVIDER"}})], 1, "(HTTP 502), which can come after the work was done, so the picture may or may not have been made and charged"),
                ([(408, {}, {"error": {"message": "slow"}})], 1, "(HTTP 408), which can come after the work was done"),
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
        with unittest.mock.patch.object(PictureMaker, "_put", staticmethod(full_disk)):
            result, count = trouble([made(PNG)])
        self.assertEqual((result["status"], count, list((self.root / "work").iterdir())), ("error", 1, []))

    def test_made_and_charged_and_then_lost_is_said_and_counted(self):
        window = self.window()
        work = self.root / "work"

        def paint(reply, path="g.png"):
            before = sum("POST /api/v1/images" in line for line, _, _ in window.provider.requests)
            _, view = self.ask(window, called(("picture_make", {"prompt": "A gear", "path": path})), reply, said("ok"))
            self.assertEqual(sum("POST /api/v1/images" in line for line, _, _ in window.provider.requests) - before, 1)
            return kinds(view, "result")[0], view

        def no_room(*_, **__):
            raise OSError(28, "No space left on device")
        # Lost on the way into the workspace: the model is told it was made and charged, so it does not just ask again.
        with unittest.mock.patch.object(PictureMaker, "_put", staticmethod(full_disk)):
            result, view = paint(made(PNG, cost=4))
        self.assertEqual((result["status"], list(work.iterdir())), ("error", []))
        self.assertIn("the picture was made and charged, but it could not be saved in the workspace; its disk may be full", result["reason"])
        self.assertIn("tell the operator before making it again", result["reason"])
        self.assertGreaterEqual(view["usage"]["cost"], 4)
        # A disk that has no room even to begin the file is the same thing.
        with unittest.mock.patch.object(PictureMaker, "_save", no_room):
            result, view = paint(made(PNG, cost=4))
        self.assertIn("the picture was made and charged, but it could not be saved", result["reason"])
        self.assertGreaterEqual(view["usage"]["cost"], 4)
        # So is a name that has no free number left: what it is saved as is known only once it is made.
        (work / "many").mkdir()
        for number in range(1, 1_000):
            (work / "many" / f"g{'' if number == 1 else f'-{number}'}.png").touch()
        result, view = paint(made(PNG, cost=4), path="many/g.png")
        self.assertIn("the picture was made and charged, but it could not be saved: too many files have that name", result["reason"])
        self.assertGreaterEqual(view["usage"]["cost"], 4)
        # An answer that says what it cost and holds no picture that can be used is counted at what it says.
        for reply, words in ((made(b"<svg/>", cost=4), "not a picture this runtime can show"),
                             ({"created": 1, "data": [], "usage": {"cost": 4}}, "there was no picture in it")):
            with self.subTest(words):
                result, view = paint(reply)
                self.assertIn(words, result["reason"])
                self.assertGreaterEqual(view["usage"]["cost"], 4)
        # Once it is saved it is a finished picture, whatever else there is no room for: the copy shown in the
        # conversation, or the note of what the last one cost.
        shelf, moved = window.maker.engine.pictures.folder, Path.replace
        with unittest.mock.patch.object(Path, "replace", lambda one, to: no_room() if one.parent == shelf else moved(one, to)):
            result, view = paint(made(PNG, cost=4), path="unseen.png")
        self.assertEqual(list(shelf.iterdir()), [])  # and no half copy is left on the full disk
        self.assertEqual((result["status"], (work / "unseen.png").read_bytes(), kinds(view, "picture")), ("ok", PNG, []))
        self.assertIn("could not be shown here", json.dumps(view))
        self.assertGreaterEqual(view["usage"]["cost"], 4)
        with unittest.mock.patch.object(window.maker, "write", no_room):
            result, view = paint(made(PNG, cost=4), path="unnoted.png")
        self.assertEqual((result["status"], (work / "unnoted.png").read_bytes(), len(kinds(view, "picture"))), ("ok", PNG, 1))
        self.assertGreaterEqual(view["usage"]["cost"], 4)
        # The same two for a clip, which costs dollars.
        window.provider.filmers = FILMERS
        window.post("/chat/video-model", model="google/veo-3.1")
        for number in range(1, 1_000):
            (work / "many" / f"c{'' if number == 1 else f'-{number}'}.mp4").touch()
        with unittest.mock.patch.object(picture_maker, "LOOK_EVERY", 0.01):
            dear = [{"status": "completed", "usage": {"cost": 8}}]
            _, view, _ = self.film(window, {"prompt": "A gear", "path": "many/c.mp4"}, looks=dear)
            self.assertIn("the clip was made and charged, but it could not be saved: too many files have that name", kinds(view, "result")[0]["reason"])
            self.assertGreaterEqual(view["usage"]["cost"], 8)
            with unittest.mock.patch.object(window.maker, "write", no_room):
                _, view, _ = self.film(window, {"prompt": "A gear", "path": "media/unnoted.mp4"}, looks=dear)
        self.assertEqual((kinds(view, "result")[0]["status"], (work / "media" / "unnoted.mp4").read_bytes()), ("ok", MP4))
        self.assertGreaterEqual(view["usage"]["cost"], 8)
        print(LOST_LINE)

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

    def film(self, window, arguments, taken=None, looks=(), clip=MP4, words="There is your clip.", text="Make me a clip"):
        """One conversation in which the model asks for one clip. taken: OpenRouter's answer to the asking;
        looks: its answers to each look at the job; clip: what fetching it gives."""
        taken = (202, {}, {"id": "job-1", "polling_url": f"https://{HOST}{JOB}", "status": "pending"}) if taken is None else taken
        window.provider.pages = {JOB: list(looks) or [{"status": "completed", "usage": {"cost": 0.8, "is_byok": False}}],
                                 JOB + "/content?index=0": clip if type(clip) is list else [clip]}
        before = len(window.provider.requests)
        key, view = self.ask(window, called(("video_make", arguments)), *([taken] if taken else []), said(words), text=text)
        asked = [(line.split()[0], line.split()[1], body) for line, _, body in window.provider.requests[before:] if "/videos" in line]
        return key, view, asked

    def test_a_clip_from_words_and_from_a_picture(self):
        window = self.window()
        window.provider.filmers = FILMERS
        self.addCleanup(setattr, picture_maker, "LOOK_EVERY", picture_maker.LOOK_EVERY)
        picture_maker.LOOK_EVERY = 0.01
        # Off until he picks a video model: a clip costs dollars, so the pick is his yes. Its price is in the list.
        self.assertEqual(window.http.get("/chat/video-model").json(), {"offered": True, "ready": True, "model": None})
        self.ask(window, said("I cannot film."))
        self.assertNotIn("video_make", self.tools(window))
        rows = window.http.get("/chat/video-models").json()
        self.assertEqual([(row["id"], row["price"], row["starts"], row["seconds"], row["shapes"]) for row in rows], [
            ("google/veo-3.1", "$0.20 to $0.40 a second", True, [4, 6, 8], ["16:9", "9:16"]), ("maker/words-only", "", False, [], [])])
        self.assertEqual([row["sound"] for row in rows], [True, False])  # the first makes sound unless told not to
        self.assertEqual(window.http.post("/chat/video-model", json={"model": "maker/nobody"}).status_code, 422)
        self.assertEqual(window.post("/chat/video-model", model="google/veo-3.1")["model"],
                         {"id": "google/veo-3.1", "name": "Veo 3.1", "price": "$0.20 to $0.40 a second", "last": None})
        self.ask(window, said("I can film."))
        tool = self.tools(window)["video_make"]
        self.assertEqual(set(tool["parameters"]["properties"]), {"prompt", "path", "seconds", "shape", "start", "sound"})
        self.assertEqual(tool["parameters"]["properties"]["sound"], {"type": "boolean"})
        self.assertIn("Make a short video clip with Veo 3.1, the video model the operator picked.", tool["description"])
        self.assertIn("Each clip costs the operator real money ($0.20 to $0.40 a second)", tool["description"])
        self.assertIn("left out, the clip is asked for silent", tool["description"])
        # The tool's own limit is every step at its longest and a minute over: a slow clip is stopped by a step, which says why.
        self.assertEqual((window.maker.engine.broker.specs["video.make"].timeout, picture_maker.CLIP_LIMIT), (1260, 120 + 840 + 10 + 30 + 200 + 60))

        # From words: asked for once, looked at until it is made, fetched when it is there, saved as what it is.
        key, view, asked = self.film(window, {"prompt": "A brass gear turning", "path": "media/gear.mov"},
                                     looks=[{"status": "pending"}, (503, {}, {"error": {"message": "busy"}}), {"status": "in_progress", "progress": 40},
                                            {"status": "completed", "usage": {"cost": 0.8, "is_byok": False}, "urls": ["https://elsewhere.test/x"]}],
                                     clip=[(409, {}, {"error": {"message": "not ready"}}), MP4])
        self.assertEqual((self.root / "work" / "media" / "gear.mp4").read_bytes(), MP4)
        # The shortest, at the plain size, and silent: said, because left out this model makes sound at twice the price.
        self.assertEqual(asked[0], ("POST", "/api/v1/videos", {"model": "google/veo-3.1", "prompt": "A brass gear turning",
                                                               "duration": 4, "resolution": "720p", "generate_audio": False}))
        # One look that failed was not the clip failing; a clip not there yet was fetched again; no other address was followed.
        self.assertEqual([(verb, path) for verb, path, _ in asked[1:]], [("GET", JOB)] * 4 + [("GET", JOB + "/content?index=0")] * 2)
        result = json.loads(kinds(view, "result")[0]["text"])
        self.assertEqual(result, {"path": "media/gear.mp4", "made with": "Veo 3.1", "bytes": len(MP4), "seconds": 4, "cost": 0.8})
        self.assertGreaterEqual(view["usage"]["cost"], 0.8)
        self.assertEqual(window.http.get("/chat/video-model").json()["model"]["last"], 0.8)
        got = window.http.get("/chat/file", params={"path": "media/gear.mp4"})
        self.assertEqual((got.headers["content-type"], got.content), ("video/mp4", MP4))
        # His key went with every request of it, all of them to the one host this runtime talks to.
        sent = {headers["authorization"] for line, headers, _ in window.provider.requests if "/videos" in line}
        self.assertEqual(sent, {"Bearer " + KEYS["openrouter"]})
        self.assertNotIn(KEYS["openrouter"], json.dumps([view, window.http.get("/chat/video-model").json()]))

        # From a picture: that one picture goes out with the words. A file he has is never saved over.
        (self.root / "work" / "logo.png").write_bytes(PNG)
        _, view, asked = self.film(window, {"prompt": "The logo spins", "path": "media/gear.mp4", "start": "logo.png", "seconds": 6,
                                            "shape": "9:16", "sound": True})
        self.assertEqual(asked[0][2], {"model": "google/veo-3.1", "prompt": "The logo spins", "duration": 6, "aspect_ratio": "9:16", "resolution": "720p",
                                       "generate_audio": True,
                                       "frame_images": [{"type": "image_url", "frame_type": "first_frame", "image_url": {
                                           "url": "data:image/png;base64," + base64.b64encode(PNG).decode()}}]})
        self.assertEqual(sorted(path.name for path in (self.root / "work" / "media").iterdir()), ["gear-2.mp4", "gear.mp4"])

        # What is wrong with the asking is said before anything is paid for.
        for arguments, words in (({"seconds": 5}, "clips of these lengths in seconds: 4, 6, 8"), ({"shape": "1:1"}, "makes these shapes: 16:9, 9:16"),
                                 ({"prompt": " "}, "what the clip should show"), ({"start": "nothing.png"}, "no such file"),
                                 ({"path": "../out.mp4"}, "invalid workspace path")):
            with self.subTest(words):
                _, view, asked = self.film(window, {"prompt": "A gear", "path": "media/x.mp4"} | arguments, taken=False)
                self.assertEqual((kinds(view, "result")[0]["status"], asked), ("error", []))
                self.assertIn(words, kinds(view, "result")[0]["reason"])
        # What goes wrong afterwards is said, nothing is saved, and nothing is asked for a second time.
        made = [{"status": "in_progress"}, {"status": "completed", "usage": {"cost": 1.6}}]
        for more, sent, words in (
                ({"taken": (400, {}, {"error": {"message": "SECRET WORDS OF THE PROVIDER"}})}, 1, "would not make that clip (HTTP 400)"),
                ({"taken": (402, {}, {"error": {"message": "no credit"}})}, 1, "has no credit left"),
                ({"taken": (503, {}, {"error": {"message": "full"}})}, 1, "is busy (HTTP 503). No clip was made"),
                # An error of OpenRouter's own can come after the clip was taken on: never "no clip was made", or it is asked for twice.
                *(({"taken": (status, {}, {"error": {"message": "SECRET WORDS OF THE PROVIDER"}})}, 1,
                   f"(HTTP {status}), which can come after the work was done, so the clip may or may not be on its way and charged")
                  for status in (408, 500, 502, 504, 524)),
                ({"taken": (202, {}, {"polling_url": "https://elsewhere.test/api/v1/videos/job-1"})}, 1, "did not say where the clip will be"),
                ({"taken": (202, {}, {"polling_url": f"https://{HOST}/api/v1/videos/job-1/../../key"})}, 1, "did not say where the clip will be"),
                ({"taken": (202, {}, {"id": ".."})}, 1, "did not say where the clip will be"),
                ({"taken": (202, {}, {"polling_url": f"https://{HOST}@elsewhere.test/api/v1/videos/job-1"})}, 1, "did not say where the clip will be"),
                ({"looks": [{"status": "in_progress"}, {"status": "failed", "error": "SECRET WORDS OF THE PROVIDER"}]}, 3, "the clip was not made"),
                ({"looks": made, "clip": b"<html>not a video</html>"}, 4, "not a video this runtime can save"),
                ({"looks": made, "clip": [(410, {}, {"error": {"message": "gone"}})]}, 4, "made and charged, but it could not be fetched")):
            with self.subTest(words):
                key, view, asked = self.film(window, {"prompt": "A gear", "path": "media/bad.mp4"}, **more)
                result = kinds(view, "result")[0]
                self.assertEqual((result["status"], len(asked), sum(verb == "POST" for verb, _, _ in asked)), ("error", sent, 1))
                self.assertIn(words, result["reason"])
                self.assertNotIn("SECRET", json.dumps(result))
                # A clip that was made and charged and then lost is still in the conversation's total; one never made is not.
                self.assertEqual(view["usage"]["cost"] >= 1.6, more.get("looks") is made, view["usage"])
        # An address on another host is not followed, even one of OpenRouter's own: the job is looked for by its name on
        # the host the key was saved for, and the clip is fetched there.
        _, view, asked = self.film(window, {"prompt": "A gear", "path": "media/regional.mp4"},
                                   taken=(202, {}, {"id": "job-1", "polling_url": "https://eu.elsewhere.test/api/v1/videos/job-1"}))
        self.assertEqual(([(verb, path) for verb, path, _ in asked[1:]], kinds(view, "result")[0]["status"]),
                         ([("GET", JOB), ("GET", JOB + "/content?index=0")], "ok"))
        # A clip that cannot be saved, or fetched in time, was still made and charged: both are said, with the cost counted.
        with unittest.mock.patch.object(PictureMaker, "_put", staticmethod(full_disk)):
            _, view, _ = self.film(window, {"prompt": "A gear", "path": "media/full.mp4"}, looks=made)
        self.assertIn("made and charged, but it could not be saved in the workspace", kinds(view, "result")[0]["reason"])
        self.assertGreaterEqual(view["usage"]["cost"], 1.6)
        self.assertFalse((self.root / "work" / "media" / "full.mp4").exists())  # and the full disk is not left with half a clip on it
        # A request for a clip that gets no answer in its own time says so; the tool's limit is never what stops it.
        seat = type(window.maker._seat())
        real = seat._send

        async def unanswered(self, body, path=None, **more):
            if path == picture_maker.FILM:
                await asyncio.sleep(30)
            return await real(self, body, path=path, **more)
        with unittest.mock.patch.object(picture_maker, "ASKING", 0.1), unittest.mock.patch.object(seat, "_send", unanswered):
            _, view, asked = self.film(window, {"prompt": "A gear", "path": "media/unanswered.mp4"}, taken=False)
        self.assertIn("no answer came in time, so the clip may or may not be on its way and charged", kinds(view, "result")[0]["reason"])
        self.assertEqual(asked, [])
        async def slow(seat, job):
            await asyncio.sleep(30)
        with unittest.mock.patch.object(picture_maker, "FETCHING", 0.1), unittest.mock.patch.object(PictureMaker, "_fetched", staticmethod(slow)):
            _, view, _ = self.film(window, {"prompt": "A gear", "path": "media/slow.mp4"}, looks=made)
        self.assertIn("the clip was made and charged, but fetching it took too long", kinds(view, "result")[0]["reason"])
        self.assertGreaterEqual(view["usage"]["cost"], 1.6)
        self.assertFalse((self.root / "work" / "media" / "bad.mp4").exists())

        # Three clips for one message of his, and no more. A video model that takes no picture is not offered one.
        one = lambda number: called(("video_make", {"prompt": "A gear", "path": f"media/n{number}.mp4"}))  # noqa: E731
        taken = (202, {}, {"id": "job-1", "polling_url": JOB})
        window.provider.pages = {JOB: [{"status": "completed"}], JOB + "/content?index=0": [MP4]}
        _, view = self.ask(window, *[reply for number in range(MAX_CLIPS) for reply in (one(number), taken)], one(9), said("Three."))
        self.assertEqual(len(list((self.root / "work" / "media").glob("n*.mp4"))), MAX_CLIPS)
        self.assertIn("3 clips is the most for one message", kinds(view, "result")[-1]["reason"])
        window.post("/chat/video-model", model="maker/words-only")
        _, view, asked = self.film(window, {"prompt": "A gear", "path": "media/w.mp4"})
        self.assertEqual(set(self.tools(window)["video_make"]["parameters"]["properties"]), {"prompt", "path"})
        self.assertEqual(asked[0][2], {"model": "maker/words-only", "prompt": "A gear", "resolution": "4K"})  # it cannot make sound: no word on it
        # Off takes the tool away; so does taking the OpenRouter key away.
        self.assertIsNone(window.post("/chat/video-model", model="")["model"])
        self.ask(window, said("Off."))
        self.assertNotIn("video_make", self.tools(window))
        window.post("/chat/video-model", model="google/veo-3.1")
        window.post("/chat/apis/openrouter/remove")
        self.assertNotIn("video.make", window.maker.engine.broker.specs)
        print(VIDEO_LINE)

    def test_the_list_is_read_field_by_field(self):
        self.assertEqual([(row["id"], row["seconds"], row["price"]) for row in filmed(json.dumps(FILMERS).encode())],
                         [("google/veo-3.1", [4, 6, 8], "$0.20 to $0.40 a second"), ("maker/words-only", [], "")])
        self.assertIsNone(filmed(json.dumps({"data": [{"id": "maker/quiet", "generate_audio": "yes"}]}).encode())[0]["sound"])
        with self.assertRaisesRegex(ValueError, "video models could not be read"):
            filmed(b"[]")
        self.assertEqual([picture_maker._price(skus) for skus in ({"per-video-second": "0.50", "per-video-second-1080p": "0.75"},
                                                                  {"cents_per_second": "3"}, {"per_second": "0.004"}, {"per_second": "free"}, None)],
                         ["$0.50 to $0.75 a second", "$0.03 a second", "$0.0040 a second", "", ""])
        # Asking for the plain size, a price named for a bigger one is left out of what he is shown.
        self.assertEqual(picture_maker._price({"per-video-second": "0.50", "per-video-second-1080p": "0.75"}, plain=True), "$0.50 a second")
        self.assertEqual([row["id"] for row in listed(json.dumps(PAINTERS).encode())], ["meta/muse-image-2", "maker/plain"])
        self.assertEqual(listed(json.dumps(PAINTERS).encode())[0]["shapes"], ["1:1", "16:9"])
        with self.assertRaisesRegex(ValueError, "could not be read"):
            listed(b"[]")


if __name__ == "__main__":
    unittest.main()
