"""The operator's connected APIs in tryout mode: add one, use its models, take it away, all while the
chat window is open.

Grandpa's word, 2026-12-24, 11:16 PM Eastern: "where can i go to put a different api in, making that easy
may be better lol". Each API is the same private profile file and named key hosted.py has always read
(H2, H3), made here from what he picks and pastes in his own window on his own machine. The key goes
into his private key file and the provider's header, and nowhere else: no route, error, log or record
returns one. Adding an API asks the maker for its list of models (OpenRouter: for the key's own limit),
which runs no model and is not billed, so a wrong key is caught before it is saved.

A model's name in the window is the maker's own name; for any API but the first kind it starts with
"@LABEL/", such as "@openai/gpt-6.3-astra". A name without one belongs to OpenRouter, where every
conversation so far began.

One more kind needs no key and no address: a model that runs on this computer (local_models.py, Grandpa's
word of 2026-12-27). It is "@this-computer/NAME" in the window, listed last, and its own calls go to no provider.
"""
import asyncio
import json
from pathlib import Path
import re

from . import hosted
from .local_models import ABOUT as HERE_ABOUT, FILE as HERE_FILE, LABEL as HERE, NAME as HERE_NAME

FIRST = "openrouter"
CAPS = {"tokens_per_task": 3_000_000, "tokens_per_day": 50_000_000}
MAX_APIS = 20
# Each maker's own documentation, read 2026-12-24 (docs/DECISIONS.md). `skip`: models in its list that do
# not hold a conversation. Google is not here: its models refuse a tool's result without a signature this
# runtime does not carry back, so they are used through OpenRouter.
PRESETS = {
    FIRST: {"name": "OpenRouter", "endpoint": "https://openrouter.ai/api/v1/chat/completions", "protocol": "openai",
            "model": "anthropic/claude-opus-5.6", "about": "Every maker's models on one key", "keys": "openrouter.ai/keys"},
    "anthropic": {"name": "Anthropic", "endpoint": "https://api.anthropic.com/v1/messages", "protocol": "anthropic",
                  "model": "claude-opus-5-6", "about": "Claude", "keys": "platform.claude.com"},
    "openai": {"name": "OpenAI", "endpoint": "https://api.openai.com/v1/responses", "protocol": "responses",
               "model": "gpt-6.3-astra", "about": "GPT", "keys": "platform.openai.com",
               "skip": r"embedding|whisper|tts|dall-e|image|audio|realtime|moderation|transcribe|sora|babbage|davinci|instruct"},
    "xai": {"name": "xAI", "endpoint": "https://api.x.ai/v1/responses", "protocol": "responses",
            "model": "grok-4.7", "about": "Grok", "keys": "console.x.ai", "skip": r"image|video|imagine|voice"},
}
_NAME = re.compile(r"[^\W_][\w .&+-]{0,39}")


class NotConnected(hosted.HostedRefused):
    def __init__(self, message):
        super().__init__(message, sent=False)


def endpoint_for(address):
    """(endpoint, protocol) from what an operator pastes: a full address, or a base such as https://host/v1."""
    address = address.strip().rstrip("/")
    if "://" not in address:
        address = "https://" + address
    for tail, protocol in (("/chat/completions", "openai"), ("/responses", "responses"), ("/messages", "anthropic")):
        if address.endswith(tail):
            break
    else:
        address, protocol = address + "/chat/completions", "openai"
    hosted.endpoint_parts(address)
    return address, protocol


class Connections:
    """Registered as the hosted seat: the registry asks it for a model by name (models.ProviderRegistry)."""

    def __init__(self, folder, keys, *, write, inside=(), network=None, timeout=300, presets=PRESETS, local=None):
        self.folder, self.keys, self.write = Path(folder), Path(keys), write
        self.inside, self.network, self.timeout, self.presets = tuple(inside), network, timeout, presets
        self.local = local  # local_models.LocalProgram where this machine can run a model itself, else None
        self._seats, self._bases = {}, {}
        self._lock = asyncio.Lock()
        self.reload()

    # The files

    def _path(self, label):
        return self.folder / ("openrouter.json" if label == FIRST else f"apis/{label}.json")

    def reload(self):
        """Read every API that has both a profile and a key; one that cannot be read is left out."""
        self._seats, self._bases, self.trouble = {}, {}, {}
        paths = [self._path(FIRST), *sorted((self.folder / "apis").glob("*.json"))]
        for path in paths:
            label = path.stem
            if not path.exists():
                continue
            try:
                profile = hosted.load_profile(path, inside=self.inside)
                if profile.label != label:
                    raise ValueError("its label does not match its file")
                self._bases[label] = self._seat(profile, hosted.read_key(self.keys, profile.key_name, inside=self.inside))
            except ValueError as exc:
                self.trouble[label] = str(exc)
        if self.local is not None and (self.folder / HERE_FILE).exists():
            try:
                path, meta = hosted._plain_file(self.folder / HERE_FILE, "profile", private=False, inside=self.inside)
                self._bases[HERE] = self.local.seat(hosted._read(path, meta, "profile")["model"])
            except (ValueError, KeyError, TypeError):
                self.trouble[HERE] = "the model saved for this computer could not be read"

    def _seat(self, profile, key):
        return hosted.seat(profile, key, network=self.network, timeout=self.timeout)

    def _save(self, label, body, key):
        known = {}
        if self.keys.exists():
            path, meta = hosted._plain_file(self.keys, "key file", private=True)
            known = hosted._read(path, meta, "key file")
        self.write(self.keys, json.dumps(known | {label: key}))
        self.write(self._path(label), json.dumps(body, indent=1) + "\n")

    # Models

    def split(self, model):
        """(label, the maker's own name or None) of a model named in the window."""
        if model and model.startswith("@"):
            label, _, name = model[1:].partition("/")
            return label, name or None
        return FIRST, model

    def joined(self, label, name):
        return name if label == FIRST else f"@{label}/{name}"

    def seat_for(self, model):
        """The provider that seats this model; a refusal in plain words when its API is not connected."""
        if model is None:
            model = self.default()
            if model is None:
                raise NotConnected("no API is connected yet; add one with the APIs button")
        label, name = self.split(model)
        base = self._bases.get(label)
        if base is None:
            raise NotConnected(f"the API called {label[:48]} is not connected; add it with the APIs button or pick another model")
        if name is None or name == base.model:
            return base
        if (label, name) not in self._seats:
            self._seats[label, name] = base.sibling(name)
        return self._seats[label, name]

    FIRST = FIRST

    def connected(self, label):
        """The seat of a connected API with its own first model, or None."""
        return self._bases.get(label)

    def default(self):
        """The model a new conversation starts with: the first connected API's own, or None."""
        label = next(iter(self._bases), None)
        return None if label is None else self.joined(label, self._bases[label].model)

    @property
    def model(self):
        return self.default()

    def _name(self, label):
        return HERE_NAME if label == HERE else self.presets[label]["name"] if label in self.presets else label

    def reserve(self, tool_bytes):
        """cli.build_runtime says how many bytes of a request the tools take, so a model on this computer,
        whose window is small, is given the history that still fits beside them."""
        if self.local is not None:
            self.local.reserved = tool_bytes

    def limits_for(self, model, limits):
        """The engine's budgets for a task on this model: as given, or fitted to this computer's own window."""
        label = self.split(model or self.default() or "")[0]
        return self.local.limits(limits) if self.local is not None and label == HERE else limits

    async def _list(self, label):
        return [row | {"id": self.joined(label, row["id"]), "api": self._name(label)}
                for row in self._usable(label, await self._bases[label].models())]

    def _usable(self, label, rows):
        """The listed models that can hold a conversation with tools, as far as the list says."""
        if label == HERE:
            return rows  # one that cannot use tools can still talk (local_models.LocalSeat); its row says so
        skip = self.presets.get(label, {}).get("skip")
        return [row for row in rows if row["tools"] is not False and not (skip and re.search(skip, row["id"], re.I))]

    async def models(self):
        """Every connected API's models. One that cannot be asked now still shows the model it starts with."""
        labels = list(self._bases)
        found = await asyncio.gather(*map(self._list, labels), return_exceptions=True)
        rows = []
        for label, part in zip(labels, found):
            if isinstance(part, BaseException) and not isinstance(part, (ValueError, OSError, TimeoutError)):
                raise part
            own = self.joined(label, self._bases[label].model)
            rows += part if type(part) is list and part else [
                {"id": own, "name": self._bases[label].model, "api": self._name(label), "tools": None, "prompt": None,
                 "completion": None, "context": None, "sees": None}]
        return rows

    # What the window's APIs screen does

    def listing(self):
        return [{"label": label, "name": self._name(label), "model": base.model, "here": label == HERE,
                 "host": base.where if label == HERE else base.profile.host} for label, base in self._bases.items()]

    def offers(self):
        here = [] if self.local is None else [{"label": HERE, "name": HERE_NAME, "about": HERE_ABOUT, "keys": None, "here": True}]
        return [{"label": label, "name": entry["name"], "about": entry["about"], "keys": entry["keys"]}
                for label, entry in self.presets.items()] + here

    async def _add_here(self, model):
        """Seat a model that is already on this computer. Nothing is downloaded here (local_models.begin)."""
        if self.local is None:
            raise ValueError("this window cannot run a model on this computer")
        async with self._lock:
            if HERE not in self._bases and len(self._bases) >= MAX_APIS:
                raise ValueError(f"{MAX_APIS} APIs are already connected")
            rows = await self.local.models()
            tools = {row["id"]: row["tools"] for row in rows}
            want = self.local.seat(model).model if model and model.strip() else self._first(rows)
            if want is None or want not in tools:
                raise ValueError((f"the model {want} is" if want else "no model is") +
                                 " not on this computer yet; add it first. Nothing was saved.")
            self._seat_here(want)
            return {"label": HERE, "name": HERE_NAME, "models": len(rows), "model": self.joined(HERE, want), "tools": tools[want]}

    @staticmethod
    def _first(rows):
        """The model a new conversation on this computer starts with: one that can use tools before one that only talks."""
        return next((row["id"] for row in sorted(rows, key=lambda row: not row["tools"])), None)

    def _seat_here(self, model):
        self.write(self.folder / HERE_FILE, json.dumps({"model": model}) + "\n")
        self._bases[HERE] = self.local.seat(model)
        self._seats = {pair: seat for pair, seat in self._seats.items() if pair[0] != HERE}
        self.trouble.pop(HERE, None)

    async def remove_model(self, model):
        """Take one model off this computer. If new conversations started with it, they start with another
        model that is here; when none is left, "On this computer" is no longer connected."""
        if self.local is None:
            raise ValueError("this window cannot run a model on this computer")
        async with self._lock:
            gone = await self.local.remove(model)
            rows = await self.local.models()
            base = self._bases.get(HERE)
            self._seats.pop((HERE, gone), None)
            if base is not None and base.model == gone:
                left = self._first(rows)
                if left is None:
                    (self.folder / HERE_FILE).unlink(missing_ok=True)
                    del self._bases[HERE]
                    self._seats = {pair: seat for pair, seat in self._seats.items() if pair[0] != HERE}
                else:
                    self._seat_here(left)
            return {"removed": gone, "left": [row["id"] for row in rows],
                    "model": self.joined(HERE, self._bases[HERE].model) if HERE in self._bases else None}

    async def add(self, label, key, *, name=None, address=None, model=None):
        """Test a key with the maker, then save the API (or its new key). Returns what the window says.
        Raises ValueError, in plain words and without the key, when it is not saved."""
        if label == HERE:
            return await self._add_here(model)
        key = "".join((key or "").split())
        if not hosted._KEY.fullmatch(key):
            raise ValueError("that does not look like an API key")
        entry = self.presets.get(label)
        if entry is not None:
            endpoint, protocol, start = entry["endpoint"], entry["protocol"], entry["model"]
        elif label in self._bases:  # a new key for a company added by its address
            endpoint, protocol, start = self._bases[label].profile.endpoint, self._bases[label].profile.protocol, None
        else:
            if not name or not _NAME.fullmatch(name.strip()) or not address:
                raise ValueError("give the company a short name and its API address")
            label = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
            if not label or label in self.presets or label == HERE:
                raise ValueError("give it a name of its own")
            (endpoint, protocol), start = endpoint_for(address), None
        async with self._lock:
            if label not in self._bases and len(self._bases) >= MAX_APIS:
                raise ValueError(f"{MAX_APIS} APIs are already connected")
            before = self._bases.get(label)
            start = (model or "").strip() or (before.model if before is not None else None) or start
            host, path = hosted.endpoint_parts(endpoint)

            def seat(first):
                return self._seat(hosted.HostedProfile(label, host, path, protocol, first, label, *CAPS.values()), key)
            said, listed = {"label": label, "name": self._name(label)}, []
            probe = seat(start or "unknown")
            try:
                if label == FIRST:
                    said |= await probe.allowance()
                listed = await probe.models()
            except ValueError as exc:
                # A company added by its address may simply have no list; a known one, a refused key or an
                # address that could not be reached is a real no.
                reached = getattr(exc, "sent", True) and not isinstance(exc, hosted.HostedRefused)
                if entry is not None or "refused the key" in str(exc) or not reached:
                    raise ValueError(f"{exc}. Nothing was saved.") from None
                said["note"] = "It does not say which models it has, so type a model's name in the picker."
            names = [row["id"] for row in self._usable(label, listed)]
            if not start:
                if not names:
                    raise ValueError("give the name of one of its models too; it does not list them. Nothing was saved.")
                start = names[0]
            elif names and start not in names and before is None and entry is not None:
                start = names[0]
            if not hosted._MODEL.fullmatch(start):
                raise ValueError("that model name has characters a model name cannot have")
            self._save(label, {"label": label, "endpoint": endpoint, "protocol": protocol, "model": start,
                               "key_name": label, "caps": dict(CAPS)}, key)
            self._bases[label] = seat(start)
            self._seats = {pair: seat_ for pair, seat_ in self._seats.items() if pair[0] != label}
            self.trouble.pop(label, None)
            return said | {"models": len(names), "model": self.joined(label, start)}

    async def remove(self, label):
        """Forget an API and its key. Its conversations stay and can go on with another model."""
        async with self._lock:
            if label not in self._bases:
                raise ValueError("that API is not connected")
            if label == HERE:  # the program and the models it fetched stay on this computer; only the seat goes
                (self.folder / HERE_FILE).unlink(missing_ok=True)
            else:
                path, meta = hosted._plain_file(self.keys, "key file", private=True)
                name = self._bases[label].profile.key_name
                known = {k: v for k, v in hosted._read(path, meta, "key file").items() if k != name}
                self.write(self.keys, json.dumps(known))
                self._path(label).unlink(missing_ok=True)
            del self._bases[label]
            self._seats = {pair: seat for pair, seat in self._seats.items() if pair[0] != label}
