"""The real chat window with a stand-in model behind it, for web/tests/chat-window.spec.js.

It starts the operator's own server the way tests/test_chat_window.py does: a stand-in HTTPS provider on
loopback with a made-up key, a workspace in a temporary folder, and one real MCP peer whose tool the
operator must allow each time. It prints one JSON line (where the window is, its code, the peer's own log)
and serves until its standard input closes. No real provider is called.

With the one argument `here` it starts the window the way tests/test_local_models.py does instead: no API
connected, and a model on this computer on offer, with a made-up program, release file and library behind it.
Nothing is downloaded from the internet and no real model runs.

With `media` it starts the window the way tests/test_picture_maker.py does: a made-up OpenRouter connected, a
picture model picked for the operator, a video model he picked, and a stand-in that "makes" one clip when asked.
No real picture or video is made and no money is spent.
"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]

from test_chat_window import HOST, USAGE, Pieces, Window, called, said  # noqa: E402
from test_hosted_stream import END, chunk, counted  # noqa: E402
from test_seat_mcp import PEER, SCHEMA, input_contract  # noqa: E402
from xenteck.hosted import plain_name  # noqa: E402

WRITE, READ, LOOKUP = (plain_name(name) for name in ("file.write", "file.read", "mcp.notes.lookup"))
PROGRAM = 'print("hello from the window")\n'
# A model's own markup must reach the page as text. If it ran, the page's title would change.
ANSWER = ("Done. **hello.py** greets you:\n\n```python\n" + PROGRAM + "```\n\n- it is one line\n- it runs with Python\n\n"
          "<img src=x onerror=\"document.title='owned'\">")
closing = threading.Event()


def model(body):
    """What the stand-in says, decided only by the operator's newest message and the steps since."""
    messages = body["messages"]
    at = max(n for n, message in enumerate(messages) if message["role"] == "user")
    asked, steps = messages[at]["content"], sum(m["role"] == "assistant" for m in messages[at + 1:])
    if asked.startswith("Write a small program"):
        time.sleep(0.8 if steps else 2)  # so the page reads the record a few times and each step is seen to appear
        return [called((WRITE, {"path": "hello.py", "text": PROGRAM}), text="I will write it, then check it."),
                called((READ, {"path": "hello.py"})), said(ANSWER)][min(steps, 2)]
    if asked.startswith("Look up two words"):
        return [called((LOOKUP, {"term": "alpha"})), called((LOOKUP, {"term": "beta"})),
                said("Alpha is in the notes. You said no to beta, so I left it.")][min(steps, 2)]
    if asked.startswith("Think for a long time"):
        closing.wait(60)
        return said("This answer came too late.")
    if asked.startswith("Tell me a story"):
        words = "Once there was a **window** that showed each word as it came, and nobody had to wait.".split(" ")
        pieces = [item for word in words for item in (chunk(word + " "), 0.12)]
        return Pieces(*pieces, *([60.0] if "endless" in asked else []), chunk(stop="stop"), counted(USAGE), END)
    if asked.startswith("Which model"):
        return said("I am " + body["model"] + ".")
    return said("You said: " + asked)


class Always(list):
    """A reply list that never runs out: every request is answered by `model`."""

    def __bool__(self):
        return True

    def pop(self, index=-1):
        return model


def peer(folder):
    """The operator's file for one peer whose tool asks every time."""
    folder.mkdir(mode=0o700)
    (folder / "seat_peer_fixture.py").write_text(PEER)
    python = folder / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o700)
    log = folder / "peer.jsonl"
    path = folder / "seat-mcp.json"
    path.write_text(json.dumps({"version": 1, "peers": {"notes": {
        "command": str(python), "args": ["-m", "seat_peer_fixture", str(log), "valid", str(folder / "none"), json.dumps(SCHEMA)],
        "timeout": 20, "tools": {"lookup": {
            "description": "Look up a word in the team notes", "arguments": {"term": 64},
            "pin": input_contract("lookup", SCHEMA)[1], "risk": "ask"}}}}}))
    path.chmod(0o600)
    return path, log


def here():
    from test_local_models import HereWindow, Library, archive
    with TemporaryDirectory(prefix="xt-window-") as folder:
        root = Path(folder).resolve()
        window = HereWindow(root, Library(archive(root)))
        try:
            print(json.dumps({"url": window.url, "code": window.token, "peer_log": str(root / "none"),
                              "program": str(root / "local-model" / "program")}), flush=True)
            sys.stdin.read()
        finally:
            window.close()


def media():
    from test_connections import KEYS
    from test_picture_maker import FILMERS, JOB, MP4, PAINTERS, PaintWindow
    from xenteck import picture_maker
    picture_maker.LOOK_EVERY = 0.05  # the stand-in's clip is "made" at once; a real one is looked for every ten seconds

    def film(body):
        """The stand-in's answers: a chat model that asks for one clip, and OpenRouter taking the job on."""
        if "messages" not in body:
            return 202, {}, {"id": "job-1", "polling_url": f"https://{HOST}{JOB}", "status": "pending"}
        last = body["messages"][-1]
        if last["role"] == "tool":
            return said("Your clip is in media/clip.mp4.")
        if last["content"].startswith("Make a short clip of "):
            return called((plain_name("video.make"), {"prompt": last["content"].removeprefix("Make a short clip of "), "path": "media/clip.mp4"}))
        return said("You said: " + last["content"])

    class Films(list):
        def __bool__(self):
            return True

        def pop(self, index=-1):
            return film

    with TemporaryDirectory(prefix="xt-window-") as folder:
        root = Path(folder).resolve()
        window = PaintWindow(root)
        try:
            window.provider.painters, window.provider.filmers = PAINTERS, FILMERS
            window.provider.pages = {JOB: [{"status": "in_progress"}, {"status": "completed", "usage": {"cost": 0.8, "is_byok": False}}],
                                     JOB + "/content?index=0": [MP4]}
            window.post("/chat/apis", api="openrouter", key=KEYS["openrouter"])
            window.post("/chat/video-model", model="google/veo-3.1")
            window.provider.replies = Films()
            print(json.dumps({"url": window.url, "code": window.token, "peer_log": str(root / "none")}), flush=True)
            sys.stdin.read()
        finally:
            window.close()


def main():
    if sys.argv[1:] == ["here"]:
        return here()
    if sys.argv[1:] == ["media"]:
        return media()
    with TemporaryDirectory(prefix="xt-window-") as folder:
        root = Path(folder).resolve()
        path, log = peer(root / "operator")
        place = root / "run"
        place.mkdir()
        window = Window(place, seat_mcp=str(path))
        window.provider.replies = Always()
        try:
            print(json.dumps({"url": window.url, "code": window.token, "peer_log": str(log)}), flush=True)
            sys.stdin.read()
        finally:
            closing.set()
            window.close()


if __name__ == "__main__":
    main()
