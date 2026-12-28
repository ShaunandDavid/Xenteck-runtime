"""Making pictures in the chat window (Grandpa's list of 2026-12-25, after attached files and eyes).

picture.make sends words, and if the model wants a picture changed that one picture, to the picture model the
operator picked, through his OpenRouter connection: its key, its host, its checked https (hosted.py). What
comes back is saved in the workspace under a free name, never over another file, and shown in the conversation,
to him and to the model that asked for it.

Pictures just happen when he asks for one (his word, 2026-12-27, 4:22 PM Eastern: "I just say make a picture
... And they automatically do ... it's not like I have to choose something different unless I wanted to").
So with OpenRouter connected and nothing picked, the window picks the picture model for him: the most used one
OpenRouter lists (settle). Before that day there was no such tool until he picked one. He can pick another, or
switch pictures off, on the APIs screen; Off stays off until he picks a model again.

A picture costs money each time. What each one cost, as OpenRouter reports it, is in the record and in the
conversation's total. A model gets MAX_AT_ONCE pictures for each message of his, so one lost in a loop cannot
run up a bill. A request whose answer never came may have been charged: that is said, and it is never sent
again by itself.

Video, for Level 7 Media (his words, 2026-12-27: "image to picture, image to video, text"; told the video maker
is one more company his words go to: "I mean, what is to come back? Because we are level 7 media. LOL.").
video.make sends words, and a picture to start from if the model gives one, to the video model he picked, through
the same OpenRouter connection and key. A clip is asked for, waited for (it takes minutes) and then fetched from
OpenRouter itself; the key goes to no other host and no address a reply names is followed anywhere else. It is
saved in the workspace as an .mp4 under a free name. A clip can cost dollars, not cents, so there is no video tool
until he picks a video model: that pick is his yes, and the list shows each one's price as OpenRouter gives it.
MAX_CLIPS for each message of his. OpenRouter's own pages for this were read on 2026-12-27 (docs/DECISIONS.md).
"""
import asyncio
import base64
import json
import os
from pathlib import Path
import re
from time import monotonic

from . import conversation, hosted, model_usage
from .pictures import MAX_PICTURE, kind_of
from .policy import ToolSpec

NAME = "picture.make"
SCOPE = "picture:make"
MAKE, LIST = "/api/v1/images", "/api/v1/images/models"
MAX_AT_ONCE = 10
VIDEO = "video.make"
FILM, FILMS = "/api/v1/videos", "/api/v1/videos/models"
MAX_CLIPS = 3                       # for each message of the operator's
MAX_VIDEO = 200 * 1024 * 1024
LOOK_EVERY = 10                     # seconds between looks at a clip being made; OpenRouter asks for 10 to 30
PATIENCE = 840                      # seconds to wait for one clip; the tool's own limit leaves time to ask and to fetch
FETCHING = 200                      # seconds to fetch a finished clip in, so running out of them is said in words
ASKING = 120                        # seconds for the request that asks for a clip
LOOKING = 30                        # seconds for one look at a clip being made
# The clip tool's own limit: every step above at its longest, and a minute over, so what stops a slow clip is always
# one of those steps, which says why, and never the tool's limit, which cannot.
CLIP_LIMIT = ASKING + PATIENCE + LOOK_EVERY + LOOKING + FETCHING + 60
_JOB = re.compile(r"/api/v1/videos/[A-Za-z0-9][A-Za-z0-9_-]{0,199}")
MAX_REPLY = 64 * 1024 * 1024
MAX_PROMPT = 4_000
SUFFIX = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
_SHAPE = re.compile(r"[0-9.]{1,4}:[0-9.]{1,4}")
# OpenRouter's own collection page on 2026-12-25, most used first. Its list of picture models says no price, so
# this is what the window can say before the first picture; after it, the window says what the last one cost.
SEEN = {"meta/muse-image-2": "$0.01 each", "google/gemini-nano-banana-3": "priced by size",
        "openai/gpt-image-2.5-flare": "priced by size", "google/gemini-3.1-flash-image": "priced by size",
        "bytedance-seed/seedream-5-0-flash": "from $0.018 each", "bytedance-seed/seedream-5-5": "from $0.02 each",
        "recraft/recraft-v4.1-flash-v2": "$0.007 each", "openai/gpt-image-2.6-sunburst": "priced by size",
        "x-ai/grok-imagine-image-2.0": "from $0.04 each"}


class PictureUnconfirmed(RuntimeError):
    """The request went out and nothing usable came of it: a picture or a clip may have been, or was, made and
    charged. cost: what it is known to have cost, when its maker had said so before it went wrong."""
    outcome_unknown = True

    def __init__(self, words, cost=None):
        super().__init__(words)
        self.cost = cost


def listed(raw):
    """OpenRouter's picture models, checked field by field; what is odd is left out."""
    try:
        rows = json.loads(raw)["data"]
    except (ValueError, RecursionError, KeyError, TypeError):
        raise ValueError("OpenRouter's list of picture models could not be read") from None
    found = []
    for row in rows if type(rows) is list else []:
        if type(row) is not dict or type(row.get("id")) is not str or not hosted._MODEL.fullmatch(row["id"]):
            continue
        takes = row["supported_parameters"] if type(row.get("supported_parameters")) is dict else {}

        def values(name):
            one = takes.get(name)
            one = one.get("values") if type(one) is dict else None
            return [value for value in one if type(value) is str and len(value) <= 12][:40] if type(one) is list else []
        name = row.get("name")
        found.append({"id": row["id"], "name": name[:80] if type(name) is str and name.strip() and name.isprintable() else row["id"],
                      "shapes": [shape for shape in values("aspect_ratio") if _SHAPE.fullmatch(shape)],
                      "sizes": values("resolution"), "changes": "input_references" in takes, "price": SEEN.get(row["id"], "")})
        if len(found) == 500:
            break
    order = {name: index for index, name in enumerate(SEEN)}
    return sorted(found, key=lambda row: (order.get(row["id"], len(order)), row["name"].lower()))


def _price(skus, plain=False):
    """What a video model costs for one second, in words, from OpenRouter's own price list for it: one amount, or
    the lowest to the highest, since sound and size change it. plain: this runtime asks for the plain size, so
    prices named for a bigger one are left out. "" when the list gives none this runtime can read. Its amounts are
    dollars unless the name says cents."""
    found = {}
    for name, value in (skus.items() if type(skus) is dict else ()):
        if type(name) is str and "second" in name.lower():
            try:
                amount = float(value) / (100 if "cent" in name.lower() else 1)
            except (TypeError, ValueError):
                continue
            if 0 < amount < 1_000:
                found[name.lower()] = amount
    small = [amount for name, amount in found.items() if not re.search(r"4k|2k|1080|1440|2160", name)]
    amounts = small if plain and small else list(found.values())
    if not amounts:
        return ""
    low, high = (f"${amount:.2f}" if amount >= 0.01 else f"${amount:.4f}" for amount in (min(amounts), max(amounts)))
    return f"{low} a second" if low == high else f"{low} to {high} a second"


def filmed(raw):
    """OpenRouter's video models, checked field by field; what is odd is left out."""
    try:
        rows = json.loads(raw)["data"]
    except (ValueError, RecursionError, KeyError, TypeError):
        raise ValueError("OpenRouter's list of video models could not be read") from None
    found = []
    for row in rows if type(rows) is list else []:
        if type(row) is not dict or type(row.get("id")) is not str or not hosted._MODEL.fullmatch(row["id"]):
            continue

        def words(name):
            one = row.get(name)
            return [value for value in one if type(value) is str and len(value) <= 12][:40] if type(one) is list else []
        seconds, name, sizes = row.get("supported_durations"), row.get("name"), words("supported_resolutions")
        found.append({"id": row["id"], "name": name[:80] if type(name) is str and name.strip() and name.isprintable() else row["id"],
                      "seconds": sorted({one for one in seconds if type(one) is int and 0 < one <= 120})[:20] if type(seconds) is list else [],
                      "shapes": [shape for shape in words("supported_aspect_ratios") if _SHAPE.fullmatch(shape)],
                      "sizes": sizes, "starts": "first_frame" in words("supported_frame_images"),
                      # Whether it can make sound with the clip, where its list says; None where it does not say.
                      "sound": row["generate_audio"] if type(row.get("generate_audio")) is bool else None,
                      "price": _price(row.get("pricing_skus"), plain=bool({"720p", "480p"} & set(sizes)))})
        if len(found) == 500:
            break
    return sorted(found, key=lambda row: row["name"].lower())


class PictureMaker:
    def __init__(self, path, connections, write):
        self.path, self.connections, self.write, self.engine = Path(path), connections, write, None
        self.video_path = self.path.with_name("video-model.json")

    def join(self, engine):
        self.engine, engine.picture_maker = engine, self
        self.serve()

    # The operator's side

    def _saved(self):
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return saved if type(saved) is dict else {}

    def kept(self):
        """The picture model in use, as it was listed when it was picked: by him, or for him (its "auto"). None
        when there is none."""
        saved = self._saved()
        try:
            if hosted._MODEL.fullmatch(saved["id"]) and type(saved["name"]) is str:
                return {"id": saved["id"], "name": saved["name"][:80], "shapes": [str(one) for one in saved["shapes"]],
                        "sizes": [str(one) for one in saved["sizes"]], "changes": saved["changes"] is True,
                        "price": str(saved.get("price", "")), "last": saved.get("last"), "auto": saved.get("auto") is True}
        except (ValueError, KeyError, TypeError):
            pass
        return None

    def off(self):
        """Whether he switched making pictures off. It stays off until he picks a model again."""
        return self._saved().get("off") is True

    async def settle(self, rows=None):
        """With OpenRouter connected, nothing picked and pictures not switched off, pick the picture model for
        him: the most used one OpenRouter lists now, else the first it lists. Asks OpenRouter for its list,
        which makes nothing and costs nothing. Does nothing when there is nothing to settle."""
        if self.kept() is None and not self.off() and self.connections.connected(self.connections.FIRST) is not None:
            rows = await self.models() if rows is None else rows
            row = next((row for row in rows if row["id"] in SEEN), rows[0] if rows else None)
            if row is not None and self.kept() is None and not self.off():  # he may have chosen while it was asked
                self.write(self.path, json.dumps(row | {"auto": True}))
        self.serve()

    def _seat(self):
        seat = self.connections.connected(self.connections.FIRST)
        if seat is None:
            raise ValueError("pictures are made through OpenRouter, and it is not connected; add it with the APIs button")
        return seat

    def view(self):
        kept = self.kept()
        return {"offered": True, "ready": self.connections.connected(self.connections.FIRST) is not None, "off": self.off(),
                "model": kept and {key: kept[key] for key in ("id", "name", "price", "last", "auto")}}

    async def models(self):
        """What can be picked. Asks OpenRouter for its list, which makes nothing and costs nothing."""
        return listed(await self._seat()._send(None, path=LIST))

    async def pick(self, model):
        """Make pictures with this model from now on, or, with no model named, switch them off."""
        if not model:
            self.write(self.path, json.dumps({"off": True}))
        else:
            row = next((row for row in await self.models() if row["id"] == model), None)
            if row is None:
                raise ValueError("OpenRouter does not list that picture model")
            self.write(self.path, json.dumps(row))
        self.serve()
        return self.view()

    def serve(self):
        """Give the models the picture tool, or take it away: it is there when a picture model is in use and
        OpenRouter, which makes the pictures, is connected."""
        if self.engine is None:
            return
        kept, film, specs = self.kept(), self.video_kept(), self.engine.broker.specs
        specs.pop(NAME, None)
        specs.pop(VIDEO, None)
        if self.connections.connected(self.connections.FIRST) is not None:
            if kept is not None:
                specs[NAME] = self.spec(kept)
            if film is not None:
                specs[VIDEO] = self.video_spec(film)

    # Video: the operator's side

    def video_kept(self):
        """The video model he picked, as it was listed when he picked it, or None."""
        try:
            saved = json.loads(self.video_path.read_text(encoding="utf-8"))
            if hosted._MODEL.fullmatch(saved["id"]) and type(saved["name"]) is str:
                return {"id": saved["id"], "name": saved["name"][:80], "seconds": [int(one) for one in saved["seconds"]],
                        "shapes": [str(one) for one in saved["shapes"]], "sizes": [str(one) for one in saved["sizes"]],
                        "starts": saved["starts"] is True, "sound": saved.get("sound") if type(saved.get("sound")) is bool else None,
                        "price": str(saved.get("price", "")), "last": saved.get("last")}
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def video_view(self):
        kept = self.video_kept()
        return {"offered": True, "ready": self.connections.connected(self.connections.FIRST) is not None,
                "model": kept and {key: kept[key] for key in ("id", "name", "price", "last")}}

    async def video_models(self):
        """What can be picked. Asks OpenRouter for its list, which makes nothing and costs nothing."""
        return filmed(await self._seat()._send(None, path=FILMS))

    async def video_pick(self, model):
        """Make video with this model from now on, or, with no model named, with none."""
        if not model:
            self.video_path.unlink(missing_ok=True)
        else:
            row = next((row for row in await self.video_models() if row["id"] == model), None)
            if row is None:
                raise ValueError("OpenRouter does not list that video model")
            self.write(self.video_path, json.dumps(row))
        self.serve()
        return self.video_view()

    # The model's side

    def spec(self, kept):
        fields = {"prompt": MAX_PROMPT, "path": 300}
        how = "path is where it is saved, such as art/logo.png."
        if kept["shapes"]:
            fields["shape"] = 9
            how += " shape is width:height, one of " + ", ".join(kept["shapes"][:14]) + "."
        if kept["changes"]:
            fields["change"] = 300
            how += " To change a picture you already have, put its path in change and say in prompt what should be different."
        return ToolSpec(NAME, f"Make a picture from words with {kept['name']}, this window's picture model. Describe what is "
                              f"in it, the style, the light and any words written in it. {how} It comes right after the result, so "
                              "look at it before you say it is right. Each one costs the operator money: make one, and another only "
                              "when it is needed.",
                        fields, SCOPE, "allow", self.make, timeout=320, optional=frozenset(fields) - {"prompt", "path"})

    def _made(self, task_id, name=NAME):
        """How many were started since the operator's last message, this one included."""
        count = 0
        for event in self.engine.ledger.events(task_id):
            if event["kind"] == conversation.MESSAGE:
                count = 0
            elif event["kind"] == "tool_started" and event["payload"].get("name") == name:
                count += 1
        return count

    async def make(self, prompt, path, shape=None, change=None):
        from .seat_agents import CALLER, admit_caller
        kept, seat = self.kept(), self._seat()
        if kept is None:
            raise ValueError("the operator switched making pictures off")
        if not prompt.strip():
            raise ValueError("say in prompt what the picture should show")
        caller = CALLER.get()
        if caller is not None and self._made(caller[0]) > MAX_AT_ONCE:
            raise ValueError(f"{MAX_AT_ONCE} pictures is the most for one message of the operator's; show what you have and ask")
        pictures = self.engine.pictures
        stem = re.sub(r"\.(png|jpe?g|webp|gif)$", "", path, flags=re.I)
        with pictures.workspace.entry(stem + ".png", create=True):
            pictures.workspace.writable(stem)  # a place it cannot be saved in is refused before anything is paid for
        body = {"model": kept["id"], "prompt": prompt}
        if shape:
            if shape not in kept["shapes"]:
                raise ValueError(f"{kept['name']} makes these shapes: " + ", ".join(kept["shapes"]))
            body["aspect_ratio"] = shape
        if "1K" in kept["sizes"]:
            body["resolution"] = "1K"
        if change:
            data = pictures.read(change, MAX_PICTURE)
            if kind_of(data) is None:
                raise ValueError("the file in change is not a picture")
            body["input_references"] = [{"type": "image_url", "image_url": {
                "url": f"data:{kind_of(data)};base64," + base64.b64encode(data).decode("ascii")}}]
        admit_caller(getattr(self.engine, "governance", None))
        data, cost = self._answer(await self._sent(seat, body))
        kind = kind_of(data)
        saved = self._landed("picture", stem, SUFFIX[kind], data, cost)
        self._noted(self.path, self.kept() or kept, cost)
        try:
            shown = {"picture": pictures.keep(data)} if len(data) <= MAX_PICTURE else {"note": "too big to show here; it is in the file"}
        except OSError:  # it is in the workspace all the same: a finished picture, not a failure to be made again
            shown = {"note": "it could not be shown here, the disk may be full; it is in the file"}
        return {"path": saved, "made with": kept["name"], "bytes": len(data)} | ({"cost": cost} if cost is not None else {}) | shown

    # Video: the model's side

    def video_spec(self, kept):
        fields, types = {"prompt": MAX_PROMPT, "path": 300}, {}
        how = "path is where it is saved, such as media/clip.mp4."
        if kept["seconds"]:
            fields["seconds"], types["seconds"] = max(kept["seconds"]), "integer"
            how += " seconds is how long, one of " + ", ".join(map(str, kept["seconds"])) + "; left out, it is the shortest."
        if kept["shapes"]:
            fields["shape"] = 9
            how += " shape is width:height, one of " + ", ".join(kept["shapes"][:14]) + "."
        if kept["starts"]:
            fields["start"] = 300
            how += " To start the clip from a picture you have, put the picture's path in start."
        if kept["sound"]:
            fields["sound"], types["sound"] = 1, "boolean"
            how += " sound is true to have sound made with it, which costs more; left out, the clip is asked for silent."
        price = f" ({kept['price']})" if kept["price"] else ""
        return ToolSpec(VIDEO, f"Make a short video clip with {kept['name']}, the video model the operator picked. Describe what "
                               f"happens in it, the look and how the camera moves. {how} It takes a few minutes; the result says "
                               f"where the clip is. Each clip costs the operator real money{price}: make one, tell him it is "
                               "there, and make another only when he asks.",
                        fields, SCOPE, "allow", self.make_video, timeout=CLIP_LIMIT, types=types,
                        optional=frozenset(fields) - {"prompt", "path"})

    async def make_video(self, prompt, path, seconds=None, shape=None, start=None, sound=None):
        from .seat_agents import CALLER, admit_caller
        kept, seat = self.video_kept(), self._seat()
        if kept is None:
            raise ValueError("the operator switched making video off")
        if not prompt.strip():
            raise ValueError("say in prompt what the clip should show")
        caller = CALLER.get()
        if caller is not None and self._made(caller[0], VIDEO) > MAX_CLIPS:
            raise ValueError(f"{MAX_CLIPS} clips is the most for one message of the operator's; tell him what you have and ask")
        pictures = self.engine.pictures
        stem = re.sub(r"\.(mp4|mov|webm)$", "", path, flags=re.I)
        with pictures.workspace.entry(stem + ".mp4", create=True):
            pictures.workspace.writable(stem)  # a place it cannot be saved in is refused before anything is paid for
        body = {"model": kept["id"], "prompt": prompt}
        if kept["seconds"]:
            if seconds is not None and seconds not in kept["seconds"]:
                raise ValueError(f"{kept['name']} makes clips of these lengths in seconds: " + ", ".join(map(str, kept["seconds"])))
            body["duration"] = seconds if seconds is not None else min(kept["seconds"])
        if shape:
            if shape not in kept["shapes"]:
                raise ValueError(f"{kept['name']} makes these shapes: " + ", ".join(kept["shapes"]))
            body["aspect_ratio"] = shape
        if kept["sizes"]:
            # Named, because a size left out is the maker's own choice, which can be a dearer one.
            body["resolution"] = next((size for size in ("720p", "480p") if size in kept["sizes"]), kept["sizes"][0])
        if kept["sound"]:
            # Said, never left to the maker: OpenRouter's reference has a request with no word on sound take the
            # model's own setting, so a model that can make sound does, at its dearer price (the hourly run's
            # second look, 2026-12-27). A model that cannot is sent no word on it and offered none.
            body["generate_audio"] = sound is True
        if start:
            if not kept["starts"]:
                raise ValueError(f"{kept['name']} cannot start a clip from a picture")
            data = pictures.read(start, MAX_PICTURE)
            if kind_of(data) is None:
                raise ValueError("the file in start is not a picture")
            body["frame_images"] = [{"type": "image_url", "frame_type": "first_frame", "image_url": {
                "url": f"data:{kind_of(data)};base64," + base64.b64encode(data).decode("ascii")}}]
        admit_caller(getattr(self.engine, "governance", None))
        job = self._job(await self._asked(seat, body), seat)
        cost = await self._waited(seat, job)
        try:  # from here the clip is made and charged: a failure says so, and what it cost still counts (record)
            async with asyncio.timeout(FETCHING):
                data = await self._fetched(seat, job)
        except PictureUnconfirmed as exc:
            exc.cost = cost
            raise
        except TimeoutError:
            raise self._lost("clip", "fetching it took too long", cost) from None
        saved = self._landed("clip", stem, "mp4", data, cost)
        self._noted(self.video_path, self.video_kept() or kept, cost)
        return {"path": saved, "made with": kept["name"], "bytes": len(data)} | ({"seconds": body["duration"]} if "duration" in body else {}) | (
            {"cost": cost} if cost is not None else {})

    @staticmethod
    def _unsure(exc, what):
        """Words for a failed request that may still have been taken and charged, or None when it surely was not.
        No answer after it was sent, a 408 and a 5xx can all come after the work was done (hosted.trouble counts
        them the same way); a busy answer (429, 503, 529) is the provider turning it away before any. Told
        "nothing was made" after one of the first kind, a model may ask again and the operator pay twice (the
        hourly run, 2026-12-28)."""
        if not getattr(exc, "sent", True) or isinstance(exc, hosted.HostedBusy):
            return None
        if exc.http is None:
            return f"no answer came back, so {what}; nothing was sent again"
        if exc.http == 408 or exc.http >= 500:
            return (f"OpenRouter answered with an error of its own (HTTP {exc.http}), which can come after the work was "
                    f"done, so {what}; nothing was sent again, and the operator can see at OpenRouter which it was")
        return None

    @staticmethod
    async def _asked(seat, body):
        try:
            async with asyncio.timeout(ASKING):
                return await seat._send(body, path=FILM, ok=(200, 202))
        except hosted.HostedFailed as exc:
            unsure = PictureMaker._unsure(exc, "the clip may or may not be on its way and charged")
            if unsure:
                raise PictureUnconfirmed(unsure) from None
            if exc.http in {400, 403, 422}:
                raise ValueError(f"OpenRouter would not make that clip (HTTP {exc.http}): often the words, sometimes the length, "
                                 "the shape or the sound. Nothing was made; say it another way once, or tell the operator") from None
            raise ValueError(f"{exc}. No clip was made") from None
        except TimeoutError:
            raise PictureUnconfirmed("no answer came in time, so the clip may or may not be on its way and charged; "
                                     "nothing was sent again") from None

    @staticmethod
    def _lost(what, why, cost):
        # A clip is a job at OpenRouter that he can look up. A picture comes inside the answer, and nothing read for
        # this says OpenRouter keeps one, so that is not promised.
        then = "the operator can find it at OpenRouter" if what == "clip" else "tell the operator before making it again"
        return PictureUnconfirmed(f"the {what} was made and charged, but {why}; {then}", cost)

    def _landed(self, what, stem, suffix, data, cost):
        """Save what was made and charged, and say its name. When it cannot be saved the model is told that it was
        made and charged, or it asks again and the operator pays twice, and its cost still counts (record)."""
        try:
            return self._save(stem, suffix, data)
        except OSError:
            why = "it could not be saved in the workspace; its disk may be full"
        except ValueError as exc:
            why = f"it could not be saved: {exc}"
        raise self._lost(what, why, cost)

    def _noted(self, path, row, cost):
        """Keep what the last one cost, for the window to show. No room for that note is no failure: it is made
        and saved by now, and its cost is in the record."""
        if cost is not None:
            try:
                self.write(path, json.dumps(row | {"last": cost}))
            except OSError:
                pass

    @staticmethod
    def _job(raw, seat):
        """Where to look for the clip: the address OpenRouter gives, when it is on the host the key was saved for
        and under its video addresses. An address anywhere else, one of OpenRouter's own regional hosts included,
        is not followed: the job is looked for by its name on the key's own host instead. The key goes nowhere a
        reply names."""
        try:
            said = json.loads(raw)
        except (ValueError, RecursionError):
            said = None
        said = said if type(said) is dict else {}
        where, home = said.get("polling_url"), "https://" + seat.profile.host
        for path in ((where[len(home):] if type(where) is str and where.startswith(home + "/") else None),
                     (where if type(where) is str and where.startswith("/") else None),
                     ("/api/v1/videos/" + said["id"] if type(said.get("id")) is str else None)):
            if path is not None and _JOB.fullmatch(path):
                return path
        raise PictureUnconfirmed("OpenRouter answered, but did not say where the clip will be; it may have been charged")

    @staticmethod
    async def _waited(seat, job):
        """Look until the clip is made. Returns what it cost, if OpenRouter says."""
        end = monotonic() + PATIENCE
        while True:
            await asyncio.sleep(LOOK_EVERY)
            try:
                async with asyncio.timeout(LOOKING):
                    said = json.loads(await seat._send(None, path=job))
                state = said.get("status")
            except (hosted.HostedFailed, TimeoutError, ValueError, RecursionError, AttributeError):
                state = None  # one look that failed is not the clip failing
            if state == "completed":
                usage = said.get("usage")
                cost = usage.get("cost") if type(usage) is dict else None
                return round(cost, 6) if type(cost) in {int, float} and 0 <= cost < 100_000 else None
            if state in {"failed", "cancelled", "expired"}:
                raise ValueError("the clip was not made: its maker refused it or failed, often over the words or the picture. "
                                 "Nothing was saved. It may still have been charged; the operator can see that at OpenRouter")
            if monotonic() > end:
                raise PictureUnconfirmed(f"no finished clip after {PATIENCE // 60} minutes; it may still be made and charged, and "
                                         "it was not asked for again")

    @staticmethod
    async def _fetched(seat, job):
        """The finished clip's bytes, from OpenRouter itself."""
        for attempt in range(6):
            try:
                data = await seat._send(None, path=job + "/content?index=0", most=MAX_VIDEO)
            except hosted.HostedFailed as exc:
                if exc.http == 409 and attempt < 5:
                    await asyncio.sleep(LOOK_EVERY / 2)  # made, and not yet there to fetch
                    continue
                raise PictureUnconfirmed("the clip was made and charged, but it could not be fetched from OpenRouter; "
                                         "the operator can find it at OpenRouter") from None
            except TimeoutError:
                raise PictureUnconfirmed("the clip was made and charged, but fetching it took too long; "
                                         "the operator can find it at OpenRouter") from None
            if data[4:8] != b"ftyp":
                raise PictureUnconfirmed("what came back is not a video this runtime can save; it was charged as one")
            return data

    @staticmethod
    async def _sent(seat, body):
        try:
            return await seat._send(body, path=MAKE, most=MAX_REPLY)
        except hosted.HostedFailed as exc:
            unsure = PictureMaker._unsure(exc, "the picture may or may not have been made and charged")
            if unsure:
                raise PictureUnconfirmed(unsure) from None
            if exc.http in {400, 403, 422}:
                raise ValueError(f"OpenRouter would not make that picture (HTTP {exc.http}): often the words, sometimes the shape. "
                                 "Nothing was made; say it another way once, or tell the operator") from None
            raise ValueError(f"{exc}. No picture was made") from None
        except TimeoutError:
            raise PictureUnconfirmed("no answer came in time, so the picture may or may not have been made and charged; "
                                     "nothing was sent again") from None

    @staticmethod
    def _answer(raw):
        cost = None
        try:
            said = json.loads(raw)
            usage = said.get("usage")
            cost = usage.get("cost") if type(usage) is dict else None
            cost = round(cost, 6) if type(cost) in {int, float} and 0 <= cost < 1_000 else None
            data = base64.b64decode(said["data"][0]["b64_json"], validate=True)
        except (ValueError, RecursionError, KeyError, IndexError, TypeError, AttributeError):
            raise PictureUnconfirmed("OpenRouter answered, but there was no picture in it; it may have been charged", cost) from None
        if kind_of(data) is None:
            raise PictureUnconfirmed("what came back is not a picture this runtime can show; it was charged as one", cost)
        return data, cost

    def _save(self, stem, suffix, data):
        workspace = self.engine.pictures.workspace
        for number in range(1, 1_000):
            free = f"{stem}{'' if number == 1 else f'-{number}'}.{suffix}"
            try:
                with workspace.entry(free, create=True) as (folder, last):
                    fd = os.open(last, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
            except FileExistsError:
                continue
            try:
                self._put(fd, data)
            except OSError:
                # A disk that fills is not left with half a file on it, and he is not shown one that will not open
                # (the hourly run, 2026-12-28).
                try:
                    with workspace.entry(free) as (folder, last):
                        os.unlink(last, dir_fd=folder)
                except OSError:
                    pass
                raise
            return free
        raise ValueError("too many files have that name")

    @staticmethod
    def _put(fd, data):
        with os.fdopen(fd, "wb") as file:
            file.write(data)

    @staticmethod
    def record(name, payload):
        """What a finished picture or clip cost, for the conversation's total (model_usage.py). One that was made,
        charged and then lost counts too: its failure carries the cost (engine.py puts it in the record)."""
        if name not in {NAME, VIDEO}:
            return []
        try:
            cost = json.loads(payload["content"]).get("cost") if payload.get("status") == "ok" else payload.get("cost")
        except (KeyError, TypeError, ValueError, AttributeError):
            return []
        return [(model_usage.PICTURE_KIND, {"cost": cost})] if type(cost) in {int, float} else []
