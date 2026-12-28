"""Pictures a model can look at in the chat window (Grandpa, 2026-12-25: attach files and eyes come first).

Two ways in: the operator attaches one, or the model asks for one with picture.look, a file in its workspace
or a web page it built, opened in the headless browser and photographed. Either way the bytes are kept once,
under their SHA-256, in a private folder beside the task record, and the record holds a PICTURE event naming
them, so a later change to the file changes nothing the model was shown.

A picture reaches a model as part of a user message (context_window), in the provider's own form. Only the
newest MAX_SHOWN go out with a request; an older one is named in words. A model that cannot take pictures is
told so in words, and gets them if another model is put in the seat.

A provider can refuse a request only because a picture is in it (Grandpa's run of 2026-12-25, 09:27: NVIDIA's
own check of pictures was down, HTTP 503). A picture stays in the conversation, so every later request would
fail the same way. The turn then goes on without pictures, the model is told, and they are tried again later.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from time import monotonic

from .conversation import PICTURE
from .policy import ToolSpec

NAME = "picture.look"
SCOPE = "files:read"
MAX_PICTURE = 3_500_000   # bytes; the smallest limit among the providers is 5 MB after base64
MAX_OPENED = 7_500_000    # bytes; a bigger file than MAX_PICTURE is opened in the browser up to this, and its view is sent
MAX_SHOWN = 6
_SHA = re.compile(r"[0-9a-f]{64}")
_PAGES = (".html", ".htm")
GONE = " (an earlier picture; look at it again if you need it)"
BLIND = " (the model now in the seat cannot see pictures)"
HELD = " (this model's provider is not taking pictures right now, so you did not see it: go by the words you have, and say so)"
HELD_SECONDS = 600


def kind_of(data):
    """The picture's type by its own first bytes, never by its name; None for anything else."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class Pictures:
    def __init__(self, folder, workspace, browser=None, engine=None):
        self.folder, self.workspace, self.browser, self.engine = Path(folder), workspace, browser, engine
        self._held = {}  # task profile: when its provider may be sent a picture again

    def held(self, profile):
        return self._held.get(profile, 0) > monotonic()

    def hold(self, profile, exc):
        """Whether this failed request, which had a picture in it, is worth sending again without one: the
        provider answered and turned it away before doing any work, and not over the key, money or a limit."""
        if getattr(exc, "http", None) not in {400, 404, 413, 415, 422, 503, 529}:
            return False
        self._held[profile] = monotonic() + HELD_SECONDS
        return True

    def keep(self, data):
        """Store the bytes under their own hash and return {"sha256", "kind", "bytes"}."""
        kind = kind_of(data)
        if kind is None:
            raise ValueError("that is not a picture a model can take: use PNG, JPEG, GIF or WebP")
        if len(data) > MAX_PICTURE:
            raise ValueError(f"that picture is {len(data) / 1e6:.1f} MB; a model takes at most {MAX_PICTURE / 1e6:.1f} MB. "
                             "Make a smaller copy (about 1500 pixels on its long side) and look at that")
        sha = hashlib.sha256(data).hexdigest()
        self.folder.mkdir(mode=0o700, exist_ok=True)
        place = self.folder / sha
        if not place.exists():
            fresh = self.folder / f".{sha}.{os.getpid()}.{os.urandom(4).hex()}"
            fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
                fresh.replace(place)
            except BaseException:
                fresh.unlink(missing_ok=True)  # a disk that fills is not left with half a picture on it
                raise
        return {"sha256": sha, "kind": kind, "bytes": len(data)}

    def drop(self, sha):
        """Remove one kept picture; the caller has checked that no record names it any more."""
        if type(sha) is str and _SHA.fullmatch(sha):
            (self.folder / sha).unlink(missing_ok=True)

    def load(self, sha):
        """The kept bytes, checked against their hash; None when they are gone."""
        if type(sha) is not str or not _SHA.fullmatch(sha):
            return None
        try:
            data = (self.folder / sha).read_bytes()
        except OSError:
            return None
        return data if hashlib.sha256(data).hexdigest() == sha else None

    def read(self, path, most):
        """One workspace file's bytes, opened without following any link."""
        try:
            with self.workspace.entry(path) as (folder, name):
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
                with os.fdopen(fd, "rb") as file:
                    meta = os.fstat(file.fileno())
                    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                        raise ValueError("not a plain file")
                    if meta.st_size > most:
                        raise ValueError(f"that file is {meta.st_size / 1e6:.1f} MB; the most here is {most / 1e6:.1f} MB")
                    return file.read(most + 1)
        except OSError:
            raise ValueError("there is no such file in the workspace") from None

    def spec(self):
        page = (" or at a web page you built (.html): it is opened in a browser and you see what a person would see, "
                "with any script errors" if self.browser is not None else "")
        return ToolSpec(NAME, f"Look at a picture in your workspace (PNG, JPEG, GIF, WebP){page}. The picture comes right "
                              "after the result. Use it to check what you made before you say it works.",
                        {"path": 1024}, SCOPE, "allow", self.look, timeout=120)

    async def look(self, path):
        from .seat_agents import CALLER
        caller = CALLER.get()
        if caller is not None and not await self.seen_by(self.engine.ledger.get(caller[0])["profile"]):
            raise ValueError("the model in the seat cannot see pictures; tell the operator, who can pick one that does")
        held = caller is not None and self.held(self.engine.ledger.get(caller[0])["profile"])
        if path.lower().endswith(_PAGES):
            if self.browser is None:
                raise ValueError("there is no browser here to open that page with")
            shown = await self.browser.built(path, self.read)
            if held:  # its words and its script errors are still worth having
                shown.pop("picture")
                return {"path": path} | shown | {"note": "The page was opened and this is what it says. No picture of it: this "
                                                         "model's provider is not taking pictures right now."}
            return {"path": path} | shown | {"picture": self.keep(base64.b64decode(shown.pop("picture")))}
        if held:
            raise ValueError("this model's provider is not taking pictures right now; go on without, and tell the operator")
        data = self.read(path, 25_000_000)
        if self.browser is not None and MAX_PICTURE < len(data) <= MAX_OPENED and kind_of(data) is not None:
            view = await self._view(data)
            if view is not None:
                return {"path": path, "picture": view, "note": f"The file is {len(data) / 1e6:.1f} MB, so this is a smaller view of "
                        "it, whole, on a white page. For fine detail cut out the part you want and look at that."}
        return {"path": path, "picture": self.keep(data)}

    async def _view(self, data):
        """A picture too big for a model as the browser shows it, whole and smaller, or None when it cannot.

        Grandpa's run of 2026-12-25, 15:25: a 5.4 MB picture was refused here, and the model spent over a minute
        installing a picture library to make the smaller copy itself."""
        from .seat_browser import BrowserError
        name = "picture." + kind_of(data).removeprefix("image/")
        files = {name: data, "view.html": (
            "<!doctype html><title>whole</title><style>html,body{margin:0;height:100%;background:#fff}"
            "img{display:block;width:100%;height:100%;object-fit:contain;object-position:0 0}</style>"
            f"""<img src="{name}" onerror="document.title='broken'">""").encode()}

        def read(path, _most):
            if path not in files:
                raise ValueError("there is no such file")
            return files[path]
        try:
            shown = await self.browser.built("view.html", read)
            return self.keep(base64.b64decode(shown["picture"])) if shown["title"] == "whole" else None
        except (BrowserError, ValueError):
            return None

    async def seen_by(self, profile):
        sees = getattr(self.engine, "sees", None)
        return bool(sees is not None and await sees(profile))

    def record(self, name, payload):
        """The PICTURE record a finished picture.look or picture.make leaves, as a list of none or one."""
        if name not in {NAME, "picture.make"} or payload.get("status") != "ok":
            return []
        try:
            result = json.loads(payload["content"])
            return [(PICTURE, {"path": str(result["path"])[:1024], "by": "model" if name == NAME else "made"} | self.checked(result["picture"]))]
        except (KeyError, TypeError, ValueError):
            return []

    @staticmethod
    def checked(kept):
        if not _SHA.fullmatch(kept["sha256"]) or type(kept["kind"]) is not str:
            raise ValueError("not a kept picture")
        return {"sha256": kept["sha256"], "kind": kept["kind"]}

    def shown(self, messages, sees, held=False):
        """The messages with the newest pictures' bytes in place, and words where a picture is not sent."""
        left, out = MAX_SHOWN if sees and not held else 0, []
        for message in reversed(messages):
            images = message.get("images")
            if images:
                message = {key: value for key, value in message.items() if key != "images"}
                data = self.load(images[0]["sha256"]) if left else None
                if data is not None:
                    left -= 1
                    message["images"] = [{"kind": images[0]["kind"], "data": base64.b64encode(data).decode("ascii")}]
                else:
                    message["content"] += HELD if sees and held else GONE if sees else BLIND
            out.append(message)
        return out[::-1]


def message(payload):
    """A PICTURE event as the model's history has it, before the bytes are put in."""
    who = {"operator": "from the operator, in front of you here", "made": "that you made"}.get(payload.get("by"), "that you asked to look at")
    return {"role": "user", "content": f"[Picture {who}: {payload['path']}]",
            "images": [{"sha256": payload["sha256"], "kind": payload["kind"]}]}
