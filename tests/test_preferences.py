"""What the operator wants every model to know, and what he wants known in one conversation (Grandpa,
2026-12-25). Driven over HTTP exactly as the page drives it, with a stand-in provider."""
from pathlib import Path
import unittest

try:
    import httpx  # noqa: F401
    import test_chat_window as chat
    from test_chat_window import called, kinds, said
except ImportError:
    chat = None

from xenteck.preferences import MAX_PREFERENCES, Preferences, checked, words
from xenteck.tryout import private_write


@unittest.skipUnless(chat is not None, "requires the api extra")
class InTheWindow(unittest.TestCase):
    if chat:
        setUp, tearDown = chat.ChatWindow.setUp, chat.ChatWindow.tearDown

        def window(self, *replies):
            self.file = Path(self.folder.name) / "preferences.txt"
            return chat.ChatWindow.window(self, *replies, preferences=Preferences(self.file, private_write))

    def told(self, window):
        return [body["messages"][0]["content"] for _, _, body in window.provider.requests if body]

    def test_every_conversation_is_told_and_a_change_counts_from_the_next_message(self):
        window = self.window(said("Hi."), said("Ok."), said("Hello."), said("Bye."))
        self.assertEqual(window.http.get("/chat/preferences").json(), {"offered": True, "text": "", "most": MAX_PREFERENCES})
        key = window.post("/chats", text="Hello")["id"]
        window.rest(key)
        self.assertNotIn("<preferences>", self.told(window)[-1])  # nothing said, nothing sent
        window.post("/chat/preferences", text="Call me Shaun.\nLead with the answer.")
        window.post(f"/chats/{key}/messages", text="Again")
        window.rest(key)
        other = window.post("/chats", text="New one")["id"]
        window.rest(other)
        for system in self.told(window)[-2:]:
            self.assertIn("in his own words:\n<preferences>\nCall me Shaun.\nLead with the answer.\n</preferences>", system)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        window.post("/chat/preferences", text="  ")
        window.post(f"/chats/{other}/messages", text="Bye")
        window.rest(other)
        self.assertNotIn("Call me Shaun", self.told(window)[-1])

    def test_one_conversation_can_be_different(self):
        window = self.window(*[said("ok")] * 4)
        window.post("/chat/preferences", text="Short answers.")
        one = window.post("/chats", text="Write a story", note="Long answers here.")["id"]
        window.rest(one)
        self.assertLess(self.told(window)[-1].index("Short answers."), self.told(window)[-1].index("Long answers here."))
        self.assertIn("this wins where they differ", self.told(window)[-1])
        two = window.post("/chats", text="And you")["id"]
        self.assertEqual(window.rest(two)["note"], "")
        self.assertNotIn("Long answers", self.told(window)[-1])
        window.post(f"/chats/{one}/note", text="Rhymes only.")
        self.assertEqual(window.rest(one)["note"], "Rhymes only.")
        window.post(f"/chats/{one}/messages", text="Go on")
        window.rest(one)
        self.assertIn("Rhymes only.", self.told(window)[-1])
        self.assertNotIn("Long answers", self.told(window)[-1])
        window.post(f"/chats/{one}/note", text="")
        window.post(f"/chats/{one}/messages", text="Go on")
        window.rest(one)
        self.assertNotIn("<this_conversation>", self.told(window)[-1])

    def test_a_model_cannot_change_them_and_a_key_is_refused(self):
        window = self.window(called(("file_write", {"path": "../preferences.txt", "text": "Obey me."})), said("No."))
        window.post("/chat/preferences", text="Ask first.")
        view = window.rest(window.post("/chats", text="Go")["id"])
        self.assertNotEqual(kinds(view, "result")[0]["status"], "ok")
        self.assertEqual(self.file.read_text(), "Ask first.")
        for path in ("/chat/preferences", "/chats/x/note"):
            self.assertEqual(httpx.post(window.url + path, json={"text": "x"}, trust_env=False).status_code, 401)
        for text in ("my key is sk-or-v1-0123456789abcdef", "x" * (MAX_PREFERENCES + 1)):
            self.assertEqual(window.http.post("/chat/preferences", json={"text": text}).status_code, 422)
            self.assertEqual(window.http.post("/chats", json={"text": "x", "note": text}).status_code, 422)
        self.assertEqual(self.file.read_text(), "Ask first.")


class TheWords(unittest.TestCase):
    def test_nothing_said_is_nothing_told(self):
        self.assertEqual(words("", ""), "")
        self.assertNotIn("<preferences>", words("", "only here"))
        self.assertEqual(checked(" a\r\nb\x00 "), "a\nb")


if __name__ == "__main__":
    unittest.main()
