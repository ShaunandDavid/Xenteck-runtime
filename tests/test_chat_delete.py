"""Renaming a conversation and deleting it for good (Grandpa, 2026-12-25: "make them deletable and or editable").
Driven over HTTP exactly as the page drives it, with a stand-in provider.

Pass line: a deleted conversation left the list, the record and the pictures only it had; the next one, its files
and a shared picture stayed.
"""
from pathlib import Path
import threading
import unittest

try:
    import httpx  # noqa: F401
    import test_chat_window as chat
    from test_chat_window import called, kinds, said
except ImportError:
    chat = None

from xenteck.ledger import Conflict, Ledger
from xenteck.preferences import Preferences
from xenteck.tryout import private_write

PASS_LINE = ("A deleted conversation left the list, the record and the pictures only it had; the next one, its files and a "
             "shared picture stayed")
PNG = b"\x89PNG\r\n\x1a\n"


@unittest.skipUnless(chat is not None, "requires the api extra")
class InTheWindow(unittest.TestCase):
    if chat:
        setUp, tearDown = chat.ChatWindow.setUp, chat.ChatWindow.tearDown

        def window(self, *replies, **more):
            more = {"preferences": Preferences(Path(self.folder.name) / "preferences.txt", private_write)} | more
            return chat.ChatWindow.window(self, *replies, **more)

    def attach(self, window, name, data):
        return window.http.post("/chat/attach", params={"name": name}, content=data).json()["path"]

    def listed(self, window):
        return {row["id"]: row["title"] for row in window.http.get("/chats").json()}

    def test_deleted_is_gone_and_nothing_else_is(self):
        window = self.window(called(("file_write", {"path": "kept.txt", "text": "his"})), said("PINK ELEPHANT"), said("Two."), said("Three."))
        mine, shared = self.attach(window, "mine.png", PNG + b"mine"), self.attach(window, "shared.png", PNG + b"shared")
        first = window.post("/chats", text="Write kept.txt GREEN GIRAFFE", files=[mine, shared])["id"]
        window.rest(first)
        second = window.post("/chats", text="Second", files=[shared])["id"]
        view = window.rest(second)
        window.http.post("/chat/attach/view", params={"path": mine}, content=PNG + b"waiting")
        store = window.root / "state.sqlite"
        pictures = {item["path"]: item["picture"] for item in kinds(window.http.get(f"/chats/{first}").json(), "picture")}
        self.assertEqual(window.post(f"/chats/{first}/delete"), {"deleted": True})
        self.assertEqual(self.listed(window), {second: "Second"})
        for method, path in (("get", f"/chats/{first}"), ("post", f"/chats/{first}/delete"), ("post", f"/chats/{first}/title")):
            self.assertEqual(getattr(window.http, method)(path, **({"json": {"title": "x"}} if path.endswith("title") else {})).status_code, 404)
        left = b"".join(path.read_bytes() for path in store.parent.glob("state.sqlite*") if path.is_file())
        for words in (b"GREEN GIRAFFE", b"PINK ELEPHANT", first.encode()):
            self.assertNotIn(words, left)  # overwritten in the file, not only unlisted
        self.assertEqual(window.http.get("/chat/picture/" + pictures["attached/mine.png"]).status_code, 404)
        self.assertEqual(window.http.get("/chat/picture/" + pictures["attached/shared.png"]).content, PNG + b"shared")
        self.assertEqual((window.root / "work" / "kept.txt").read_text(), "his")
        window.post(f"/chats/{second}/messages", text="Still there?")
        self.assertEqual(kinds(window.rest(second), "model")[-1]["text"], "Three.")
        self.assertEqual(len(kinds(view, "picture")), 1)
        print(PASS_LINE)

    def test_a_helper_goes_with_the_conversation_that_started_it(self):
        window = self.window(called(("agent_run", {"prompt": "Count to three", "turns": 3})), said("One two three."), said("Done."))
        key = window.post("/chats", text="Use a helper")["id"]
        window.rest(key)
        ledger = Ledger(window.root / "state.sqlite")
        self.assertEqual(len(ledger.list()), 2)
        window.post(f"/chats/{key}/delete")
        self.assertEqual(ledger.list(), [])

    def test_one_that_is_working_has_to_be_stopped_first(self):
        go_on = threading.Event()

        def slowly(_body):
            go_on.wait(20)
            return said("Done.")
        window = self.window(slowly)
        self.addCleanup(go_on.set)
        key = window.post("/chats", text="Take your time")["id"]
        refused = window.http.post(f"/chats/{key}/delete")
        self.assertEqual((refused.status_code, refused.json()["detail"]), (409, "it is still working: press Stop first, then delete it"))
        go_on.set()
        self.assertEqual(kinds(window.rest(key), "model")[-1]["text"], "Done.")  # refusing it did it no harm
        self.assertEqual(window.post(f"/chats/{key}/delete"), {"deleted": True})

    def test_a_name_and_what_is_refused(self):
        window = self.window(said("Hi."))
        key = window.post("/chats", text="Hello")["id"]
        window.rest(key)
        window.post(f"/chats/{key}/title", title="  The   bore job ")
        self.assertEqual(self.listed(window), {key: "The bore job"})
        self.assertEqual(window.http.post("/chats/" + "0" * 32 + "/delete").status_code, 404)
        plain = self.window(said("Hi."), preferences=None)  # not the tryout's window: it keeps its record
        other = plain.post("/chats", text="Hello")["id"]
        plain.rest(other)
        refused = plain.http.post(f"/chats/{other}/delete")
        self.assertEqual((refused.status_code, refused.json()["detail"]), (409, "this window keeps its conversations"))
        self.assertEqual([one.http.get("/chat/setup").json()["deletes"] for one in (window, plain)], [True, False])
        self.assertIn(other, self.listed(plain))


class InTheRecord(unittest.TestCase):
    def test_a_task_that_has_not_ended_stays_whole(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            ledger = Ledger(Path(folder) / "s.sqlite")
            open_one, ended = ledger.create("open"), ledger.create("ended")
            ledger.cancel(ended)
            with self.assertRaises(Conflict):
                ledger.forget([ended, open_one])
            self.assertEqual(len(ledger.list()), 2)
            self.assertTrue(ledger.events(ended))
            ledger.forget([ended])
            self.assertEqual([row["id"] for row in ledger.list()], [open_one])


if __name__ == "__main__":
    unittest.main()
