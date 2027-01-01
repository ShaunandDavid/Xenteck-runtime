"""The chat window's own routes (run plan v11 item 39): conversations on the operator's loopback server.

The page (chat_page.html, .js, .css) is plain HTML, CSS and JavaScript served by the runtime itself, so there is
nothing to build. Every data route needs the operator's token, like the rest of api.py. A conversation
is a task (conversation.py); its turns run in this process, several at a time, and the page reads the
task's own record, so what the operator sees is what is recorded.
"""
import asyncio
from contextlib import closing, nullcontext
import json
import os
from pathlib import Path
import secrets
import stat
from time import monotonic
from typing import Annotated
import unicodedata

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import conversation, hosted, model_usage, preferences
from .connected_apps import AppError, AppUnconfirmed
from .governance import GovernanceHeld
from .hearing import MAX_SOUND
from .ledger import MAX_TURNS, TERMINAL, Conflict
from .local_models import PIECE
from .picture_maker import MAX_VIDEO
from .pictures import MAX_PICTURE, kind_of

PAGE = Path(__file__).parent
ASSETS = {"": ("chat_page.html", "text/html; charset=utf-8"), "chat.js": ("chat_page.js", "text/javascript; charset=utf-8"),
          "chat.css": ("chat_page.css", "text/css; charset=utf-8")}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' blob: data:; "
       "media-src blob:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
# A page a model built opens in the operator's own browser, which is outside the wall: it has his address, his
# sign-ins and the open internet. The page may run its own scripts and use the workspace's own files, and nothing
# else: no library, font, picture, frame or request from or to any other address, the window's own included.
# A browser still lets a page send its visitor somewhere else (a link, or a script that changes the address); the
# address bar then shows it. No content policy stops that.
SHOWN_CSP = ("default-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; "
             "style-src 'self' 'unsafe-inline'; connect-src 'self' data: blob:; worker-src 'self' blob:; "
             "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'; webrtc 'block'")
MAX_REQUEST = 160_000
MAX_WORKING = 4          # conversations working at the same time
MAX_CHATS = 200
PAGE_EVENTS = 400
PREVIEW = 12_000         # characters of one step's output the page is given
MODELS_SECONDS = 3_600
MAX_FILES = 400
MAX_SHOWN_FILE = 25 * 1024 * 1024
ATTACHED = "attached"    # the workspace folder what the operator attaches goes into
_SKIP = {"node_modules", "__pycache__", ".venv", "venv", ".git", ".cache"}
# A page a model built is shown under another name of this machine. To a browser that is another site, so
# what runs in it cannot read the window's storage (the operator's code) or act in it, and its own storage
# works. Under that name the server answers nothing but these files, and only with the address's own key.
SHOW_HOST = "localhost"
_SHOWN = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".json": "application/json",
          ".svg": "image/svg+xml", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
          ".md": "text/plain; charset=utf-8", ".csv": "text/plain; charset=utf-8", ".pdf": "application/pdf",
          ".wasm": "application/wasm", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
          ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".mp4": "video/mp4", ".webm": "video/webm"}
_IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
_VIDEOS = {".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Say(_Model):
    text: str = Field(min_length=1, max_length=conversation.MAX_MESSAGE - 6_000)
    model: str | None = Field(default=None, max_length=150)
    files: list[Annotated[str, Field(min_length=1, max_length=400)]] = Field(default=[], max_length=10)  # from /chat/attach
    note: str | None = Field(default=None, max_length=20_000)  # for a new conversation: what is wanted in it only


class ConnectGitHub(_Model):
    """The seat's own GitHub account from the window's GitHub screen. The token is used and saved by
    seat_github.Account and never returned; a request that cannot be read is refused without repeating it."""
    account: str = Field(min_length=1, max_length=60)
    token: str = Field(min_length=8, max_length=4_200)


class AddApi(_Model):
    """One API from the window's APIs screen. The key is used and saved by connections.py and never
    returned; a request that cannot be read is refused without repeating any of it (_body)."""
    api: str = Field(min_length=1, max_length=48)
    key: str | None = Field(default=None, min_length=8, max_length=4_200)  # none for a model on this computer
    name: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=512)
    model: str | None = Field(default=None, max_length=128)


class LocalModel(_Model):
    """A model for this computer, by the name its library gives it (local_models.py)."""
    model: str = Field(min_length=1, max_length=128)


class LocalFile(_Model):
    """A model file of the operator's own, by its file name and size (local_models.file_statement)."""
    name: str = Field(min_length=1, max_length=255)
    bytes: int = Field(gt=0)


class AddApp(_Model):
    """An app to connect: its address and token go to connected_apps.py and are never returned."""
    name: str = Field(min_length=1, max_length=60)
    address: str = Field(min_length=4, max_length=2_100)
    token: str = Field(default="", max_length=4_200)


class ChooseTool(_Model):
    tool: str = Field(min_length=1, max_length=100)
    mode: str = Field(pattern="^(off|ask|on)$")


class PickPictureModel(_Model):
    model: str = Field(default="", max_length=128)


class Remember(_Model):
    on: bool


class DecideSkill(_Model):
    """The operator's word on a skill a model wrote; when and steps are his own wording, if he changed it."""
    draft: str = Field(pattern=r"^[a-f0-9]{24}$")
    keep: bool
    when: str | None = Field(default=None, min_length=1, max_length=400)
    steps: str | None = Field(default=None, min_length=1, max_length=8_000)


class SaveSkill(_Model):
    name: str = Field(min_length=1, max_length=48)
    when: str = Field(min_length=1, max_length=400)
    steps: str = Field(min_length=1, max_length=8_000)


class Decide(_Model):
    operation: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: str = Field(pattern=r"^(allow|deny)$")


class Words(_Model):
    """The operator's preferences, or his note for one conversation; empty takes them away."""
    text: str = Field(max_length=20_000)


class Rename(_Model):
    title: str = Field(min_length=1, max_length=conversation.MAX_TITLE)


async def _body(request, schema):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > MAX_REQUEST:
            raise HTTPException(413, "that message is too long")
    try:
        return schema.model_validate_json(raw)
    except ValidationError:
        raise HTTPException(422, "that request could not be read") from None


async def _bytes(request, most):
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > most:
            raise HTTPException(413, f"that file is over {most // (1024 * 1024)} MB; put it in the workspace folder yourself")
    return bytes(raw)


def attached_name(name):
    """A file name safe on any machine and to say in a sentence: its own last part, plain characters, no
    leading dot. The rest of a name is kept as the operator knows it."""
    name = unicodedata.normalize("NFC", name).replace("\\", "/").rpartition("/")[2]
    name = "".join(char if char.isalnum() or char in "._-()" else "_" for char in name).strip("._ ") or "file"
    stem, dot, suffix = name.rpartition(".")
    return f"{stem[:80]}.{suffix[:12]}" if dot and stem else name[:80]


def _clip(text):
    return text if len(text) <= PREVIEW else text[:PREVIEW] + "\n[cut here; the record holds the rest]"


def _shown(content):
    """A tool result's stored JSON as the page shows it: a shell's own output, or the value itself."""
    try:
        value = json.loads(content)
    except ValueError:
        return {"text": _clip(content)}
    if isinstance(value, dict) and isinstance(value.get("output"), str):
        shown = {"text": _clip(value["output"])}
        if type(value.get("exit_code")) is int:
            shown["exit"] = value["exit_code"]
        if value.get("timed_out"):
            shown["timed_out"] = True
        return shown
    if isinstance(value, str):
        return {"text": _clip(value)}
    return {"text": _clip(json.dumps(value, indent=1, ensure_ascii=False))}


def items(events):
    """The record of a conversation as the page's items, in order; each names the event it came from."""
    out, open_calls, aside, calls = [], [], False, {}
    for event in events:
        kind, payload, seq = event["kind"], event["payload"], event["seq"]
        base = {"seq": seq, "at": event["created"]}
        if kind == conversation.MESSAGE:  # read by the model; one still on its way does not end the question
            aside = False
        if kind == conversation.SKILL_ASK:
            aside = True  # what the model says to this question is no part of its answer to the operator
        elif kind == conversation.INBOX:
            out.append(base | {"type": "you", "text": payload["text"]})
        elif kind == conversation.SKILL_DECIDED:
            out.append(base | {"type": "skill_decided", "draft": payload["draft"], "kept": payload["kept"]})
        elif kind == "assistant" and aside:
            continue
        elif kind == "assistant" and payload.get("content", "").strip():
            out.append(base | {"type": "model", "text": payload["content"]})
        elif kind == "tool_pending":
            open_calls.append(payload["operation"])
            calls[payload["operation"]] = payload["arguments"]
            out.append(base | {"type": "step", "operation": payload["operation"], "tool": payload["name"],
                               "arguments": payload["arguments"]})
        elif kind == "tool_started":
            out.append(base | {"type": "started", "operation": payload["operation"]})
        elif kind == "tool_result":
            operation = payload.get("operation")
            if operation in open_calls:
                open_calls.remove(operation)
            item = base | {"type": "result", "operation": operation, "status": payload["status"]}
            if "content" in payload:
                item |= _shown(payload["content"])
            for key in ("code", "reason", "note"):
                if key in payload:
                    item[key] = payload[key]
            out.append(item)
            if payload["name"] == "skill.save" and payload["status"] == "ok":
                try:
                    said, wrote = json.loads(payload["content"]), calls.get(operation, {})
                    out.append(base | {"type": "skill", "draft": said["draft"], "name": said["name"],
                                       "when": str(wrote.get("when", "")), "steps": str(wrote.get("steps", ""))})
                except (KeyError, TypeError, ValueError):
                    pass
        elif kind == "tool_denied":
            operation = open_calls.pop(0) if open_calls else None
            out.append(base | {"type": "refused", "operation": operation, "reason": payload.get("reason", "")})
        elif kind == conversation.TURN_ENDED:
            out.append(base | {"type": "ended", "reason": payload["reason"]}
                       | ({"partial": payload["partial"]} if payload.get("partial") else {}))
        elif kind == conversation.PICTURE_HELD:
            out.append(base | {"type": "note", "text": "This model's provider would not take the picture (it said: "
                               f"{payload['reason']}). It goes on without pictures and tries them again in ten minutes."})
        elif kind == conversation.APP_NOTES:
            out.append(base | {"type": "note", "text": f"Read {payload['app']} first." if "trouble" not in payload else
                               f"{payload['app']} could not be read, so it starts without it: {payload['trouble']}"})
        elif kind == conversation.PICTURE:
            out.append(base | {"type": "picture", "path": payload["path"], "by": payload["by"], "picture": payload["sha256"]})
        elif kind == conversation.STEP_BACK:
            out.append(base | {"type": "reminded", "steps": payload["steps"]})
        elif kind == conversation.STEP_CUT:
            out.append(base | {"type": "cut", "tool": payload.get("tool"), "arrived": payload.get("arrived", ""),
                               "chars": payload.get("chars", 0)} | ({"said": payload["said"]} if payload.get("said") else {}))
        elif kind == "seat_changed":
            out.append(base | {"type": "switched", "model": payload["to"].partition(":")[2] or payload["to"]})
        elif kind == hosted.CAP_EVENT:
            out.append(base | {"type": "capped", "cap": payload.get("cap"), "used": payload.get("used"),
                               "limit": payload.get("limit")})
        elif kind == "network" and payload.get("phase") == "request":
            out.append(base | {"type": "site", "host": payload.get("host"), "allowed": payload["decision"] == "allowed"})
    return out


class Chats:
    """The conversations of one workspace and the turns running in this process."""

    def __init__(self, engine, ledger, workspace, scopes, governance=None, hearing=None):
        self.hearing = hearing  # hearing.Hearing: talking to the window, on this machine
        self.projects = None    # projects.Projects: the separate rooms on this machine, where the start gave one
        self.engine, self.ledger, self.workspace, self.governance = engine, ledger, workspace, governance
        self.scopes = tuple(sorted({"files:read", *scopes, conversation.SCOPE}))
        self.running, self.problems = {}, {}
        self._models = (None, 0.0)
        engine.sees = self.sees
        self.views = {}  # an attached picture's path -> the smaller copy the window made of it for a model
        self.show_key = secrets.token_urlsafe(24)  # new with each start; in the address of every shown page
        self._default = next((name for name in ("hosted", "local") if name in engine.providers.profiles), "fixture")
        # The operator's connected APIs (connections.py) when the starter handed them over, else None.
        self.apis = engine.providers.connected(self._default)

    def provider(self):
        return self.engine.providers.resolve(self._default)

    def default_model(self):
        """The model a new conversation starts with; None when no API is connected yet."""
        if self.apis is not None:
            return self.apis.default()
        return getattr(self.provider(), "model", self._default)

    def profile_for(self, model):
        """The profile that seats a model by name; ValueError when this runtime cannot."""
        if self.apis is not None:
            model = model or self.default_model()
            self.apis.seat_for(model)  # ValueError, in plain words, when its API is not connected
            return f"{self._default}:{model}"
        if not model or model == self.default_model():
            return self._default
        profile = f"{self._default}:{model}"
        self.engine.providers.resolve(profile)
        return profile

    def model_of(self, row):
        return row["profile"].partition(":")[2] or self.default_model() or ""

    def row(self, key):
        try:
            row = self.ledger.get(key)
        except KeyError:
            raise HTTPException(404, "that conversation is not here") from None
        if row["workspace"] != self.engine.workspace or not conversation.is_chat(json.loads(row["scopes"])):
            raise HTTPException(404, "that conversation is not here")
        return row

    # Deleting one

    def family(self, key):
        """The conversation and the helpers it started, newest last."""
        with closing(self.ledger.connect()) as db:
            helpers = [row["task_id"] for row in db.execute(
                "SELECT task_id, payload FROM event WHERE kind='agent_parent' ORDER BY id")
                if json.loads(row["payload"]).get("task") == key]
        return [key, *dict.fromkeys(helpers)]

    def forgets(self):
        """Whether this window may delete: the tryout's own, with no governance hold on its record."""
        return self.engine.preferences is not None and getattr(self.engine, "governance", None) is None

    async def forget(self, key):
        """Delete one conversation for good: what was said, its steps, its helpers and the pictures only it had.

        What it made in the workspace is the operator's and stays. Only in the tryout's own window; an install
        whose record is evidence (a governance hold) keeps every conversation."""
        self.row(key)
        if not self.forgets():
            raise HTTPException(409, "this window keeps its conversations")
        if self.working(key):
            raise HTTPException(409, "it is still working: press Stop first, then delete it")
        await asyncio.gather(*(release(key) for release in self.engine.releases), return_exceptions=True)
        keys = self.family(key)
        try:
            for one in keys:
                self.ledger.cancel(one)
            events = [event for one in keys for event in self.ledger.events(one)]
            self.ledger.forget(keys)
        except Conflict:
            raise HTTPException(409, "something in it is still busy; try again in a moment") from None
        for held in (self.running, self.problems, self.engine.writing):
            held.pop(key, None)
        if self.engine.pictures is not None:
            waiting = {kept["sha256"] for kept in self.views.values()}
            for sha in {event["payload"].get("sha256") for event in events if event["kind"] == conversation.PICTURE} - waiting:
                with closing(self.ledger.connect()) as db:
                    shared = db.execute("SELECT 1 FROM event WHERE kind=? AND instr(payload, ?) LIMIT 1", (conversation.PICTURE, sha)).fetchone()
                if shared is None:
                    self.engine.pictures.drop(sha)

    # Running turns

    def working(self, key):
        task = self.running.get(key)
        return task is not None and not task.done()

    def kick(self, key):
        """Let the conversation work: start its turn here unless one is already running."""
        if self.working(key):
            return
        if sum(not task.done() for task in self.running.values()) >= MAX_WORKING:
            raise HTTPException(409, f"{MAX_WORKING} conversations are already working; stop one or wait for it")
        self.problems.pop(key, None)
        self.running[key] = asyncio.create_task(self._run(key))

    async def _run(self, key):
        try:
            while True:
                row = await self.engine.run(key)
                if row["state"] != conversation.WAITING or not conversation.undelivered(self.ledger.events(key)):
                    return  # else a message landed just as the turn ended: go on with it
        except GovernanceHeld:
            self.problems[key] = "the stop cord is on: nothing runs until it is cleared"
        except Conflict:
            self.problems[key] = "this conversation is busy somewhere else; try again in a moment"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.problems[key] = f"something in the runtime failed ({type(exc).__name__})"

    async def pictures(self):
        """Settle which model makes pictures, now that the window started or its APIs changed
        (picture_maker.settle). It asks OpenRouter for a list at most, and never while the stop cord is on.
        Trouble here is nobody's to see: the APIs screen settles it again when it is opened."""
        maker = self.engine.picture_maker
        if maker is None:
            return
        try:
            if self.governance is not None:
                with self.governance.admission():
                    pass
            await maker.settle()
        except (GovernanceHeld, ValueError, OSError, TimeoutError):
            maker.serve()

    async def close(self):
        """The server is stopping: end every running turn and every job a conversation left running."""
        if self.hearing is not None:
            await self.hearing.close()
        tasks = [task for task in self.running.values() if not task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for key in list(self.running):
            await asyncio.gather(*(release(key) for release in self.engine.releases), return_exceptions=True)
        program = getattr(self.apis, "local", None)
        if program is not None:
            program.stop()  # the model program this window started, and a download of it still on its way

    # What the page asks for

    def listing(self):
        with closing(self.ledger.connect()) as db:
            rows = [dict(row) for row in db.execute(
                """SELECT id,state,profile,prompt,created,turns FROM task
                   WHERE workspace=? AND scopes LIKE ? AND state<>'CANCELLED' ORDER BY created DESC LIMIT ?""",
                (self.engine.workspace, f'%"{conversation.SCOPE}"%', MAX_CHATS))]
            keys = [row["id"] for row in rows]
            if not keys:
                return []
            marks = ",".join("?" * len(keys))
            touched = {row["task_id"]: row["at"] for row in db.execute(
                f"SELECT task_id, MAX(created) AS at FROM event WHERE task_id IN ({marks}) GROUP BY task_id", keys)}
            titles = {row["task_id"]: json.loads(row["payload"])["title"] for row in db.execute(
                f"SELECT task_id, payload FROM event WHERE kind=? AND task_id IN ({marks}) ORDER BY seq",
                (conversation.TITLE, *keys))}
            usage = model_usage.totals_by_task(db, keys)
        found = [{"id": row["id"], "title": titles.get(row["id"]) or conversation.title_of(row["prompt"]),
                  "state": row["state"], "working": self.working(row["id"]), "model": self.model_of(row),
                  "touched": touched.get(row["id"], row["created"]),
                  "cost": (usage.get(row["id"]) or {}).get("cost")} for row in rows]
        return sorted(found, key=lambda chat: chat["touched"], reverse=True)

    def view(self, key, after):
        # Asked before the record is read: when it says the turn is over, what is read after it is the whole
        # turn. Asked last, a turn that ended meanwhile was shown as finished with only half of its reply.
        working = self.working(key)
        writing = self.engine.writing.get(key)  # looked at before the record, so a reply is never in both
        row = self.row(key)
        events = self.ledger.events(key)
        shown = [item for item in items(events) if item["seq"] > after][:PAGE_EVENTS]
        if after < 0:  # the first message is item 0: a page that has it does not get it again
            shown.insert(0, {"seq": 0, "at": row["created"], "type": "you", "text": row["prompt"]})
        result = {"id": key, "state": row["state"], "working": working, "model": self.model_of(row),
                  "items": shown, "last": shown[-1]["seq"] if shown else after,
                  "usage": model_usage.totals(events), "problem": self.problems.get(key),
                  "waiting": len(conversation.undelivered(events)),
                  "note": next((event["payload"]["text"] for event in reversed(events)
                                if event["kind"] == conversation.CHAT_NOTE), "")}
        if working and conversation.aside(events) is not None:
            result["busy"] = "Done. Checking whether it learned something worth keeping"
        elif working:
            try:
                result["busy"] = getattr(self.engine.providers.resolve(row["profile"]), "busy", None)
            except ValueError:
                pass  # its API was just taken away; the turn itself says so
        if (writing is not None and writing.turn > row["turns"] and writing.text.strip()
                and conversation.aside(events) is None):
            result["writing"] = writing.text
        if row["state"] == "WAITING_APPROVAL":
            call = conversation.open_calls(events)
            if call and self.ledger.decision(key, call[0]["operation"]) == "pending":
                result["ask"] = {"operation": call[0]["operation"], "tool": call[0]["name"],
                                 "arguments": call[0]["arguments"]}
        if row["state"] == hosted.CAPPED:
            result["cap"] = hosted.task_cap(events)
        return result

    async def models(self):
        known, at = self._models
        if known is None or monotonic() - at > MODELS_SECONDS:
            if self.apis is not None:
                known = await self.apis.models()
                self._models = (known, monotonic())
                return known
            provider = self.provider()
            ask = getattr(provider, "models", None)
            only = [{"id": self.default_model(), "name": self.default_model()}]
            if ask is None:
                known = only
            else:
                try:
                    known = [m for m in await ask() if m["tools"] is not False] or only
                except (ValueError, OSError, TimeoutError):
                    return only  # not remembered: asked again next time
            self._models = (known, monotonic())
        return known

    async def sees(self, profile):
        """Whether the model of a task's profile takes pictures: what its maker's list says; where a list does
        not say, yes for Anthropic's and OpenAI's own, no for any other."""
        model = self.model_of({"profile": profile})
        known = next((row for row in await self.models() if row["id"] == model), {}).get("sees")
        if known is not None:
            return known
        try:
            return getattr(self.engine.providers.resolve(profile), "PROTOCOL", None) in {"anthropic", "responses"}
        except ValueError:
            return False

    def attach(self, name, data):
        """Save one attached file in the workspace under a free name, never over another file."""
        name = attached_name(name)
        stem, dot, suffix = name.rpartition(".")
        for number in range(1, 1_000):
            free = name if number == 1 else f"{stem}-{number}.{suffix}" if dot else f"{name}-{number}"
            try:
                with self.workspace.entry(f"{ATTACHED}/{free}", create=True) as (folder, last):
                    fd = os.open(last, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
            except FileExistsError:
                continue
            except (OSError, ValueError):
                raise HTTPException(409, "the workspace's folder for attached files could not be used") from None
            with os.fdopen(fd, "wb") as file:
                file.write(data)
            return f"{ATTACHED}/{free}"
        raise HTTPException(409, "too many attached files have that name")

    def with_files(self, text, files):
        """(the message naming its files, the pictures among them as records for the model to see)."""
        pictures = []
        for path in files:
            _, data = self.file(path)  # refused when it is not a plain file in the workspace
            if self.engine.pictures is None or kind_of(data) is None:
                continue
            kept = self.views.get(path)
            if kept is None and len(data) <= MAX_PICTURE:
                kept = self.engine.pictures.keep(data)
            if kept is not None:
                pictures.append({"path": path, "by": "operator", "sha256": kept["sha256"], "kind": kept["kind"]})
        return text + ("\n\nAttached: " + ", ".join(f"`{path}`" for path in files) if files else ""), pictures

    def files(self):
        """The newest files in the workspace, private folders and the usual machine-made ones left out."""
        found, root = [], self.workspace.root
        for folder, names, leaves in os.walk(root, followlinks=False):
            names[:] = [name for name in names if name not in _SKIP and not name.startswith(".")]
            for leaf in leaves:
                path = Path(folder) / leaf
                try:
                    meta = path.lstat()
                except OSError:
                    continue
                if stat.S_ISREG(meta.st_mode) and not leaf.startswith("."):
                    found.append((meta.st_mtime, meta.st_size, path.relative_to(root).as_posix()))
            if len(found) > 20_000:
                break
        found.sort(reverse=True)
        return [{"path": path, "size": size, "changed": at} for at, size, path in found[:MAX_FILES]]

    def file(self, path, most=MAX_SHOWN_FILE):
        """One workspace file's bytes, opened without following any link."""
        try:
            with self.workspace.entry(path) as (folder, name):
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
                with os.fdopen(fd, "rb") as file:
                    meta = os.fstat(file.fileno())
                    if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1:
                        raise ValueError("not a plain file")
                    if meta.st_size > most:
                        raise HTTPException(413, "that file is too big to open here; it is in the workspace folder")
                    return name, file.read(most + 1)
        except (OSError, ValueError):
            raise HTTPException(404, "that file is not in the workspace") from None


def attach(app, chats, facts):
    """Add the page and its routes to the operator's server. facts: what the page's header says."""
    admission = (lambda: chats.governance.admission()) if chats.governance is not None else nullcontext

    @app.get("/chat/setup")
    def setup():
        return facts | {"model": chats.default_model(), "show": f"//{SHOW_HOST}", "show_key": chats.show_key, "deletes": chats.forgets(), "held": bool(
            chats.governance is not None and chats.governance.open_generation().get("held"))}

    @app.get("/chat/apis")
    def apis():
        if chats.apis is None:
            return {"connected": [], "offers": [], "fixed": True}
        return {"connected": chats.apis.listing(), "offers": chats.apis.offers(), "fixed": False,
                "trouble": chats.apis.trouble}

    @app.post("/chat/apis", status_code=201)
    async def add_api(request: Request):
        if chats.apis is None:
            raise HTTPException(409, "this window was started with one fixed API")
        said = await _body(request, AddApi)
        try:
            with admission():
                pass  # nothing new goes out while the stop cord is on
            added = await chats.apis.add(said.api, said.key, name=said.name, address=said.address, model=said.model)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "it did not answer in time. Nothing was saved.") from None
        chats._models = (None, 0.0)
        await chats.pictures()
        return added

    def here():
        program = getattr(chats.apis, "local", None)
        if program is None:
            raise HTTPException(409, "this window cannot run a model on this computer")
        return program

    @app.get("/chat/local")
    def local():
        return here().status()

    @app.post("/chat/local/size")
    async def local_size(request: Request):
        """What adding a model to this computer would download, from where and how big. Downloads nothing."""
        said = await _body(request, LocalModel)
        try:
            with admission():
                pass
            return await here().statement(said.model)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "it did not answer in time. Nothing was downloaded.") from None

    @app.post("/chat/local/setup", status_code=202)
    async def local_setup(request: Request):
        """Start the download the operator just read the size of; GET /chat/local says how far it is."""
        said = await _body(request, LocalModel)
        try:
            with admission():
                pass
            here().begin(said.model)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return here().status()

    @app.get("/chat/local/models")
    async def local_models():
        """The models on this computer now, for the screen that adds and removes them."""
        program = here()
        if not program.installed():
            return []
        try:
            return await program.models()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "the model program on this computer did not answer") from None

    @app.post("/chat/local/file")
    async def local_file(request: Request):
        """What bringing in one of the operator's own model files would do. Copies and downloads nothing."""
        said = await _body(request, LocalFile)
        try:
            with admission():
                pass
            return await here().file_statement(said.name, said.bytes)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "the model program on this computer did not answer. Nothing was copied.") from None

    @app.post("/chat/local/file/piece")
    async def local_file_piece(request: Request, at: int):
        """One piece of that file, in order. The page sends them; nothing but the file's own bytes is in one."""
        program, raw = here(), bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > PIECE:
                raise HTTPException(413, "that piece of the file is too big")
        try:
            return {"got": await asyncio.to_thread(program.file_piece, at, bytes(raw))}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except OSError:
            raise HTTPException(507, "this computer could not keep the file; its disk may be full. Nothing was kept.") from None

    @app.post("/chat/local/file/done", status_code=202)
    async def local_file_done():
        """Every piece is here: hand the file to the program as a model; GET /chat/local says how far it is."""
        try:
            with admission():
                pass
            here().begin_file()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return here().status()

    @app.post("/chat/local/remove")
    async def local_remove(request: Request):
        """Take one model off this computer. The operator's own file it may have come from is not touched."""
        said = await _body(request, LocalModel)
        if chats.apis is None or getattr(chats.apis, "local", None) is None:
            raise HTTPException(409, "this window cannot run a model on this computer")
        try:
            removed = await chats.apis.remove_model(said.model)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "the model program on this computer did not answer. Nothing was removed.") from None
        chats._models = (None, 0.0)
        return removed

    def maker():
        if chats.engine.picture_maker is None:
            raise HTTPException(409, "this window makes no pictures")
        return chats.engine.picture_maker

    async def of_pictures(action):
        """One of the operator's steps with the picture models: nothing is made and nothing is charged."""
        with admission():
            pass
        try:
            return await action
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "OpenRouter did not answer in time") from None

    @app.get("/chat/picture-model")
    def picture_model():
        return maker().view() if chats.engine.picture_maker is not None else {"offered": False, "ready": False, "model": None}

    @app.get("/chat/picture-models")
    async def picture_models():
        rows = await of_pictures(maker().models())
        await of_pictures(maker().settle(rows))
        return rows

    @app.post("/chat/picture-model")
    async def pick_picture_model(request: Request):
        said = await _body(request, PickPictureModel)
        return await of_pictures(maker().pick(said.model))

    @app.get("/chat/video-model")
    def video_model():
        return maker().video_view() if chats.engine.picture_maker is not None else {"offered": False, "ready": False, "model": None}

    @app.get("/chat/video-models")
    async def video_models():
        return await of_pictures(maker().video_models())

    @app.post("/chat/video-model")
    async def pick_video_model(request: Request):
        said = await _body(request, PickPictureModel)
        return await of_pictures(maker().video_pick(said.model))

    @app.post("/chat/apis/{label}/remove")
    async def remove_api(label: str):
        if chats.apis is None:
            raise HTTPException(409, "this window was started with one fixed API")
        try:
            await chats.apis.remove(label)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        chats._models = (None, 0.0)
        await chats.pictures()
        return {"removed": label}

    @app.get("/chat/github")
    def github():
        account = chats.engine.github
        if account is None:
            return {"offered": False, "account": None, "trouble": None}
        return {"offered": True, "account": account.name, "trouble": account.trouble}

    @app.post("/chat/github", status_code=201)
    async def connect_github(request: Request):
        if chats.engine.github is None:
            raise HTTPException(409, "this window has no GitHub")
        said = await _body(request, ConnectGitHub)
        try:
            with admission():
                pass  # nothing new goes out while the stop cord is on
            return await chats.engine.github.connect(said.account, said.token)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (OSError, TimeoutError):
            raise HTTPException(504, "GitHub did not answer in time. Nothing was saved.") from None

    @app.post("/chat/github/remove")
    async def disconnect_github():
        if chats.engine.github is None:
            raise HTTPException(409, "this window has no GitHub")
        try:
            await chats.engine.github.disconnect()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        return {"account": None}

    @app.get("/chat/models")
    async def models():
        return await chats.models()

    @app.get("/chats")
    def listing():
        return chats.listing()

    def seat(model):
        try:
            return chats.profile_for(model)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    def his_words(text, most):
        try:
            return preferences.checked(text, most)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/chat/projects")
    def read_projects():
        """The projects on this machine: the one open now, the one the next start opens, and all their names."""
        if chats.projects is None:
            return {"offered": False, "current": "", "next": "", "names": [], "main": "Main"}
        return {"offered": True} | chats.projects.said()

    @app.post("/chat/project")
    async def choose_project(request: Request):
        """Choose the project the window opens in next, making it if it is new. Nothing running changes: the one
        open now stays open, with its own files and conversations, until the window is closed."""
        said = await _body(request, Words)
        if chats.projects is None:
            raise HTTPException(409, "this window has one project only")
        try:
            with admission():
                return {"offered": True} | chats.projects.choose(said.text)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.get("/chat/preferences")
    def read_preferences():
        kept = chats.engine.preferences
        return {"offered": kept is not None, "text": kept.read() if kept is not None else "", "most": preferences.MAX_PREFERENCES}

    @app.post("/chat/preferences")
    async def save_preferences(request: Request):
        said = await _body(request, Words)
        if chats.engine.preferences is None:
            raise HTTPException(409, "this window keeps no preferences")
        text = his_words(said.text, preferences.MAX_PREFERENCES)
        with admission():
            return {"text": chats.engine.preferences.save(text)}

    @app.post("/chats/{key}/note")
    async def note(key: str, request: Request):
        chats.row(key)
        text = his_words((await _body(request, Words)).text, preferences.MAX_NOTE)
        try:
            with admission():
                chats.ledger.note(key, conversation.CHAT_NOTE, {"text": text})
        except Conflict:
            raise HTTPException(409, "that conversation is closed") from None
        return {"text": text}

    @app.post("/chats", status_code=201)
    async def start(request: Request):
        said = await _body(request, Say)
        profile = seat(said.model)
        text, pictures = chats.with_files(said.text, said.files)
        note = his_words(said.note or "", preferences.MAX_NOTE)
        try:
            with admission():
                key = chats.ledger.create(conversation.checked(text), profile=profile, max_turns=MAX_TURNS,
                                          scopes=chats.scopes, workspace=chats.engine.workspace)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if note:
            chats.ledger.note(key, conversation.CHAT_NOTE, {"text": note})
        for picture in pictures:
            chats.ledger.note(key, conversation.PICTURE, picture)
        chats.kick(key)
        return chats.view(key, -1)

    @app.get("/chats/{key}")
    def view(key: str, after: int = -1):
        return chats.view(key, after)

    @app.post("/chats/{key}/messages")
    async def say(key: str, request: Request):
        row = chats.row(key)
        said = await _body(request, Say)
        if row["state"] in TERMINAL:
            raise HTTPException(409, "that conversation is closed")
        if said.model is not None and said.model != chats.model_of(row):
            profile = seat(said.model)
            if chats.working(key):
                raise HTTPException(409, "it is still working: stop it or let it finish before you switch models")
            try:
                chats.engine.reseat(key, profile)
            except (Conflict, ValueError):
                raise HTTPException(409, "the model could not be switched just now; try again") from None
        text, pictures = chats.with_files(said.text, said.files)
        with admission():
            chats.ledger.note(key, conversation.INBOX, {"text": conversation.checked(text)})
            for picture in pictures:
                chats.ledger.note(key, conversation.PICTURE, picture)
        chats.kick(key)
        return {"sent": True}

    @app.post("/chats/{key}/stop")
    async def stop(key: str):
        row = chats.row(key)
        if chats.working(key):
            chats.engine.stop_turn(key)
        elif row["state"] not in TERMINAL | {conversation.WAITING}:
            chats.engine.stop_turn(key)
            chats.kick(key)  # nothing is running: one pass of the engine closes the turn
        return {"stopping": True}

    @app.post("/chats/stop-all")
    async def stop_all():
        keys = [key for key in chats.running if chats.working(key)]
        for key in keys:
            chats.engine.stop_turn(key)
        return {"stopping": len(keys)}

    @app.post("/chats/{key}/approval")
    async def decide(key: str, request: Request):
        chats.row(key)
        said = await _body(request, Decide)
        try:
            with admission():
                chats.ledger.approve(key, said.operation, said.decision, "chat-window-operator")
        except Conflict:
            raise HTTPException(409, "that ask is no longer open") from None
        chats.kick(key)
        return {"decided": said.decision}

    @app.post("/chats/{key}/more")
    async def more(key: str):
        row = chats.row(key)
        events = chats.ledger.events(key)
        if row["state"] != hosted.CAPPED:
            raise HTTPException(409, "this conversation is not at its limit")
        used, _ = hosted.task_usage(events)
        try:
            hosted.raise_cap(chats.ledger, key, max(hosted.task_cap(events) or 0, used) * 2, "chat-window-operator")
        except (ValueError, Conflict):
            raise HTTPException(409, "the limit could not be raised") from None
        chats.kick(key)
        return {"raised": True}

    @app.post("/chats/{key}/title")
    async def rename(key: str, request: Request):
        chats.row(key)
        said = await _body(request, Rename)
        try:
            chats.ledger.note(key, conversation.TITLE, {"title": " ".join(said.title.split())})
        except Conflict:
            raise HTTPException(409, "that conversation is closed") from None
        return {"title": said.title}

    @app.post("/chats/{key}/delete")
    async def delete(key: str):
        with admission():
            await chats.forget(key)
        return {"deleted": True}

    @app.post("/chats/{key}/close")
    async def close(key: str):
        chats.row(key)
        try:
            chats.ledger.cancel(key)
        except Conflict:
            raise HTTPException(409, "it changed just now; try again") from None
        await asyncio.gather(*(release(key) for release in chats.engine.releases), return_exceptions=True)
        return {"closed": True}

    def connectors():
        if chats.engine.connectors is None:
            raise HTTPException(409, "this window connects no apps")
        return chats.engine.connectors

    async def at_the_app(action, status=422):
        """Run one of the operator's steps with an app; a refusal comes back in the runtime's own words."""
        try:
            return await action
        except (ValueError, RuntimeError) as exc:
            if isinstance(exc, GovernanceHeld):
                raise
            raise HTTPException(status, str(exc) if isinstance(exc, (AppError, AppUnconfirmed)) else
                                "that did not work; nothing was changed") from None

    @app.get("/chat/connectors")
    def list_connectors():
        apps = chats.engine.connectors
        return {"offered": apps is not None} | (apps.listing() if apps is not None else {"apps": [], "trouble": {}})

    @app.post("/chat/connectors", status_code=201)
    async def add_connector(request: Request):
        apps = connectors()
        try:
            said = await _body(request, AddApp)
        except HTTPException:
            raise HTTPException(422, "give the app a name and its web address") from None  # never repeats the token
        with admission():
            pass  # nothing new goes out while the stop cord is on
        return await at_the_app(apps.add(said.name, said.address, said.token))

    @app.post("/chat/connectors/{label}/tool")
    async def choose_tool(label: str, request: Request):
        said, apps = await _body(request, ChooseTool), connectors()
        with admission():
            return await at_the_app(apps.choose(label, said.tool, said.mode))

    @app.post("/chat/connectors/{label}/start")
    async def read_at_start(label: str, request: Request):
        said, apps = await _body(request, Remember), connectors()
        with admission():
            return await at_the_app(apps.remember(label, said.on))

    @app.post("/chat/connectors/{label}/again")
    async def look_again(label: str):
        apps = connectors()
        with admission():
            pass
        return await at_the_app(apps.again(label))

    @app.post("/chat/connectors/{label}/remove")
    async def remove_connector(label: str):
        await at_the_app(connectors().remove(label), 404)
        return {"removed": label}

    def own_skills():
        if chats.engine.own_skills is None:
            raise HTTPException(409, "this window keeps no skills")
        return chats.engine.own_skills

    @app.get("/chat/skills")
    def skills():
        written = chats.engine.own_skills
        if written is None:
            return {"offered": False, "kept": [], "waiting": []}
        return {"offered": True, "kept": written.kept_ones(), "waiting": written.waiting()}

    @app.post("/chat/skills/decide")
    async def decide_skill(request: Request):
        said, written = await _body(request, DecideSkill), own_skills()
        try:
            with admission():
                one = written.decide(said.draft, said.keep, said.when, said.steps)
        except KeyError:
            raise HTTPException(404, "that skill was already kept or tossed") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        try:
            chats.ledger.note(one["chat"], conversation.SKILL_DECIDED, {
                "draft": said.draft, "kept": said.keep, "name": one["name"], "changed": bool(said.when or said.steps)})
        except (Conflict, KeyError, TypeError):
            pass  # its conversation is closed; the word stands
        return {"kept": said.keep, "name": one["name"]}

    @app.post("/chat/skills/save")
    async def save_skill(request: Request):
        said, written = await _body(request, SaveSkill), own_skills()
        try:
            with admission():
                return {"name": written.save(said.name, said.when, said.steps)}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/chat/skills/{name}/remove")
    def remove_skill(name: str):
        try:
            own_skills().remove(name)
        except KeyError:
            raise HTTPException(404, "there is no skill by that name") from None
        return {"removed": name}

    @app.get("/chat/voice")
    def voice():
        return chats.hearing.state() if chats.hearing is not None else {"offered": False}

    @app.post("/chat/voice/get", status_code=202)
    async def get_voice():
        """The operator's press: fetch the voice model to this machine, once."""
        if chats.hearing is None or not chats.hearing.offered:
            raise HTTPException(409, "this window cannot listen")
        with admission():
            chats.hearing.get()
        return chats.hearing.state()

    @app.post("/chat/voice/words")
    async def voice_words(request: Request):
        """What he said, as text for the message box. The sound is not saved and nothing is recorded."""
        if chats.hearing is None:
            raise HTTPException(409, "this window cannot listen")
        try:
            return {"text": await chats.hearing.words(await _bytes(request, MAX_SOUND))}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/chat/attach", status_code=201)
    async def attach_file(request: Request, name: str):
        data = await _bytes(request, MAX_SHOWN_FILE)
        path = chats.attach(name, data)
        return {"path": path, "size": len(data), "picture": kind_of(data) is not None, "shown": len(data) <= MAX_PICTURE}

    @app.post("/chat/attach/view", status_code=201)
    async def attach_view(request: Request, path: str):
        """The smaller copy the window made of an attached picture, for a model to see in its place."""
        if chats.engine.pictures is None or not path.startswith(ATTACHED + "/") or len(chats.views) >= 1_000:
            raise HTTPException(409, "that picture cannot be shown to a model")
        chats.file(path)
        try:
            chats.views[path] = chats.engine.pictures.keep(await _bytes(request, MAX_PICTURE))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"shown": True}

    @app.get("/chat/picture/{sha}")
    def picture(sha: str):
        data = chats.engine.pictures.load(sha) if chats.engine.pictures is not None else None
        if data is None:
            raise HTTPException(404, "that picture is gone")
        return Response(data, media_type=kind_of(data))

    @app.get("/chat/files")
    def files():
        return chats.files()

    @app.get("/chat/file")
    def file(path: str):
        suffix = Path(path).suffix.lower()  # a clip a model made (picture_maker.py) is bigger than other files shown here
        name, data = chats.file(path, MAX_VIDEO if suffix in _VIDEOS else MAX_SHOWN_FILE)
        kind = _IMAGES.get(suffix) or _VIDEOS.get(suffix, "application/octet-stream")
        return Response(data, media_type=kind, headers={"content-disposition": "attachment"})


def shown(chats):
    """The workspace's files as a small web site of its own (SHOW_HOST), for pages a model built."""
    site = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @site.get("/{key}/{path:path}")
    def show(key: str, path: str):
        if not secrets.compare_digest(key.encode(), chats.show_key.encode()):
            raise HTTPException(404, "that page is from an earlier start of the window; open it from the window again")
        path = path + "index.html" if not path or path.endswith("/") else path
        if any(part.startswith(".") for part in path.split("/")):
            raise HTTPException(404, "that file is not shown")
        name, data = chats.file(path)
        suffix = Path(name).suffix.lower()
        return Response(data, media_type=_SHOWN.get(suffix) or _IMAGES.get(suffix, "application/octet-stream"))
    return site


def misplaced(request):
    """True for a request that mixes the window's address with the shown pages': neither answers for the other."""
    host = request.headers.get("host", "").rpartition(":")[0] or request.headers.get("host", "")
    return (host.lower() == SHOW_HOST) != request.url.path.startswith("/show/")


def page(name):
    """One of the page's three files, by its own name only; they hold no secret and no state."""
    if name not in ASSETS:
        raise HTTPException(404, "no such page")
    file, kind = ASSETS[name]
    return FileResponse(PAGE / file, media_type=kind)
