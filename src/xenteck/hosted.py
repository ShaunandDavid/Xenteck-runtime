"""Hosted seats: a seat whose model is reached over HTTPS with a key (run plan v9, items 19 to 22).

Grandpa's word of 2026-12-17 (decision runtime_hosted_seats_word_20261217): "I have apis and api
money, can you make it so we can add more api?" The pinned rules are H1 to H8 of the run plan.

H1, the default. Nothing here runs unless the operator chooses a hosted profile AND passes the
explicit --hosted flag (cli.add_seat_options). Without both, the runtime seats only a model server
on the bench's loopback, exactly as before.

H2, the profile: a JSON file of the operator's, outside every workspace, with exactly these fields:

    {"label": "openai-main", "endpoint": "https://api.example.com/v1/chat/completions",
     "protocol": "openai", "model": "model-name", "key_name": "openai-main",
     "caps": {"tokens_per_task": 200000, "tokens_per_day": 1000000}}

Providers are settings, not code; the standard library only, no vendor SDK.

H6, money: every hosted profile carries two caps, counted only from the provider's own reported
token counts (the model_usage records). Before each model call of a hosted task the engine asks
`cap_reached`: a task at or past its own cap, a provider at or past its cap for the UTC day across
all tasks, or a task whose last answered call reported no counts (the cap cannot be kept without
them) stops in the named state CAPPED with a CAP_EVENT saying which cap, how much was used and the
limit. It goes on only when the cap allows it again: the operator raised the task's cap
(`xenteck raise-cap TASK TOKENS`, a RAISE_EVENT) or the profile's caps (recorded as a new seat
mark), or a new UTC day began. One call may pass a cap by its own size; the next does not start.

A provider in trouble (plan v11 item 37). A provider that turned a request away before working on it is
asked again a few times inside the call (HostedBusy). When it stays busy, breaks off, cannot be reached or
refuses, a task outside a conversation stops in the named state STOPPED with a STOP_EVENT (`trouble`), and
the operator's resume continues it (GO_EVENT). A call that may already have been billed is never sent again
by the runtime itself: only that resume asks the model again.

H3, keys. The key file is ONE JSON object of key names to keys, made by the operator on their own
machine: a plain file of the operator's own, readable by nobody else, outside every workspace. The
runtime reads the one key the profile names, at start, and keeps it in this process only: it goes
into the Authorization header of requests to the profile's host and nowhere else. It is never on
a command line or in an environment, and no message this module raises contains it. A reply that
contains it is refused, so it cannot reach the record through the model's answer.

H4, where the bench may call: exactly the profile's host, port 443, TLS verified for that name,
every address the name resolves to public (web fetch's rule, seat_web.checked_address), the
connection made to that checked address. A redirect is refused, never followed.

H5, data leaving: the task's record gets a SEAT_EVENT naming the provider and model before the
first call of each run (engine._mark_seat); `status` shows it as "seat"; the seat's brief says it.

H7, the hold: the engine's admit check runs once more just before the request is written
(models.ADMIT), and a hold that lands during the call shuts the connection (the same shield and
shutdown as the loopback adapter).

Protocols (item 21): "openai", the OpenAI-compatible chat completions with the key as a bearer token,
and "anthropic", Anthropic's Messages API (anthropic_messages.py) with the key in x-api-key. Both are
HostedProvider: one transport, so every rule above holds for each in the same code.
"""
import asyncio
from dataclasses import dataclass, replace
from hashlib import sha256
import http.client
import json
import math
import os
from pathlib import Path
import re
import socket
import ssl
import stat
from urllib.parse import urlsplit

from . import anthropic_messages, hosted_stream, openai_responses
from .models import ADMIT, BYTES_PER_TOKEN, LIVE, ModelEvent, ProviderLimit, ProviderRefused, reported_usage
from .ollama import MAX_RESPONSE, OllamaProvider, _LocalResponse, _wire_name, wire_options
from .openai_compat import OpenAICompatProvider, _strict, parse, weight

PROFILE = "hosted"  # the task profile a hosted seat's tasks carry
SEAT_EVENT = "hosted_seat"
CAPPED = "CAP_REACHED"  # the named task state of a hosted task stopped at a cap (H6)
CAP_EVENT = "hosted_cap_reached"
RAISE_EVENT = "hosted_cap_raised"
RESUME_EVENT = "hosted_cap_cleared"
STOPPED = "PROVIDER_STOPPED"  # the named task state of a hosted task whose provider was in trouble
STOP_EVENT = "hosted_provider_stopped"
GO_EVENT = "hosted_provider_resumed"
USAGE_KIND = "model_usage"  # model_usage.KIND, the provider's own counts per call
PROTOCOLS = ("openai", "anthropic", "responses")
# Where each protocol's address keeps its list of models, beside the endpoint.
_LISTS = {"openai": ("chat/completions", "models"), "responses": ("responses", "models"),
          "anthropic": ("messages", "models?limit=1000")}
DEFAULT_KEYS = "~/.config/xenteck/hosted-keys.json"
MAX_FILE = 65_536
MAX_CAP = 10 ** 10
_LABEL = re.compile(r"[a-z0-9][a-z0-9._-]{0,47}")
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}")
_HOST = re.compile(r"(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_PATH = re.compile(r"/[A-Za-z0-9/._~-]{0,255}")
_KEY = re.compile(r"[\x21-\x7e]{8,4096}")
_FIELDS = {"label", "endpoint", "protocol", "model", "key_name", "caps"}
_CAPS = {"tokens_per_task", "tokens_per_day"}
_REDIRECTS = {301, 302, 303, 307, 308}


class HostedRefused(ProviderRefused):
    """A hosted call refused by the runtime's own rules (H3, H4); the message is runtime-written."""


class HostedFailed(ProviderRefused):
    """A hosted call that failed; the message is runtime-written and never holds provider text. `detail`
    is the provider's own short sentence with anything that could be a key taken out: a conversation
    shows it to the operator, and it never reaches the model. `http` is the status the provider answered
    with and `code` its own short error code (_code), or the runtime's word for what broke."""
    detail = None

    def __init__(self, message, *, http=None, code=None, **options):
        super().__init__(message, **options)
        self.http, self.code = http, code


class HostedCut(HostedFailed):
    """A reply the provider stopped short (its length limit in the middle of a step, a content filter). It
    is what this request got, not trouble at the provider: asking the same again may well get the same."""


class StepCut(HostedCut):
    """A step that ran into the length limit for one step. `text` is what the model had said, `tool` the call
    it was in the middle of (None when it was in none), `arrived` what had come of that call's input, as it
    came, and `limit` the limit in tokens. The call was not run. In a conversation the engine keeps what
    arrived for the operator and tells the model to go on in smaller pieces (conversation.step_cut)."""

    def __init__(self, message, *, text="", tool=None, arrived="", limit=None, **options):
        super().__init__(message, **options)
        self.text, self.tool, self.arrived, self.limit = text, tool, arrived, limit


class HostedBusy(HostedFailed):
    """The provider turned the request away before doing any work (HTTP 429, 503, 529): nothing was
    billed, so it may be sent again after `wait` seconds (None: the runtime's own pause)."""
    wait = None


LONG_STEP = ("the model hit its length limit in the middle of a step, so the step was not run; ask it to go on in "
             "smaller steps")
CUT = "\n\n*(Cut off here at the length limit. Say \"go on\" for the rest.)*"
BUSY = {429, 503, 529}
BUSY_PAUSES = (2, 5, 10, 20)  # between tries inside one call, when the provider names no time
MAX_PAUSE = 60
MAX_CATALOG = 16 * 1024 * 1024
MAX_WIRE_NAME = 64  # the strictest provider limit on a tool name
# A 429 that means "out of money", not "busy": waiting does not help.
_SPENT = re.compile(r"quota|credit|spend|billing", re.I)
_TOKENISH = re.compile(r"[A-Za-z0-9_+/=*.-]{16,}")


def plain_name(name):
    """A tool's name as a hosted model sees it: shell.run goes out as shell_run, at most 64 characters."""
    _wire_name(name)  # the same rule on what a tool name may be
    plain = name.replace(".", "_")
    if len(plain) > MAX_WIRE_NAME:
        plain = plain[:MAX_WIRE_NAME - 9] + "_" + sha256(name.encode()).hexdigest()[:8]
    return plain


def one_name_each(names):
    """{plain name: the tool's own name}. Two tools a hosted model would see under one name are refused, by
    name: cli.build_runtime asks at the start, and names_of asks again before every request."""
    plain = {}
    for name in names:
        other = plain.setdefault(plain_name(name), name)
        if other != name:
            raise HostedRefused(f"the tools {other} and {name} would reach the model under one name; nothing was sent",
                                sent=False)
    return plain


def _detail(raw, secret, model=None):
    """The provider's own error sentence, made safe to show the operator, or None. A provider that passes
    on another's refusal says only "Provider returned error" and puts the reason in metadata.raw."""
    def sentence(raw):
        try:
            body = json.loads(raw) if type(raw) in {str, bytes} else raw
        except (ValueError, RecursionError):
            return raw if type(raw) is str else None
        error = body.get("error", body) if type(body) is dict else body
        if type(error) is not dict:
            return error
        more = error.get("metadata")
        inner = sentence(more["raw"]) if type(more) is dict and type(more.get("raw")) is str else None
        return inner if type(inner) is str and inner.strip() else error.get("message")
    try:
        text = sentence(raw)
    except RecursionError:
        return None
    if type(text) is not str or secret in text:
        return None
    if model:
        text = text.replace(model, "this model")
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return _TOKENISH.sub(lambda m: m.group() if m.group().isalpha() and len(m.group()) < 24 else "[...]", text)[:300] or None


def _code(raw, secret):
    """The provider's own short error code with only its letters and digits kept, or None: never a sentence
    of its, and never a piece of the key. A word says more than a number: OpenAI puts it in error.code,
    Anthropic in error.type, OpenRouter in error.metadata.error_type beside a numeric code (their error
    pages, read 2026-12-25; docs/HOSTED_SEATS.md)."""
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    error = body.get("error", body) if type(body) is dict else None
    if type(error) is not dict:
        return None
    more = error.get("metadata")
    given = [error.get("code"), error.get("type"), more.get("error_type") if type(more) is dict else None]
    value = next((v for v in given if type(v) is str), None) or next((str(v) for v in given if type(v) is int), "")
    code = re.sub(r"[^A-Za-z0-9]", "", value)
    key = re.sub(r"[^A-Za-z0-9]", "", secret)
    if (not code or len(value) > 48 or not re.fullmatch(r"[A-Za-z0-9._-]+", value)
            or any(code[i:i + 6] in key for i in range(len(code) - 5))):
        return None
    return code


def trouble(profile, exc):
    """Why a hosted task stops in STOPPED after this failed call (a STOP_EVENT payload), or None when the
    failure is not the provider's: the runtime's own refusals (H3, H4), a reply stopped short, a request
    over the model's window. `may_be_billed` is False only when nothing was sent or the provider turned
    the request away; a 408 or a 5xx may come after work was done."""
    if isinstance(exc, TimeoutError):
        exc = HostedFailed(f"the provider at {profile.host} did not answer in time", code="timeout")
    if not isinstance(exc, HostedFailed) or isinstance(exc, HostedCut):
        return None
    kind = ("unreached" if not exc.sent else "busy" if isinstance(exc, HostedBusy) else
            "refused" if exc.http is not None and 400 <= exc.http < 500 and exc.http != 408 else "broke")
    return {"provider": profile.label, "model": profile.model, "kind": kind, "http": exc.http,
            "code": exc.code or (str(exc.http) if exc.http is not None else kind), "reason": str(exc),
            "may_be_billed": kind == "broke"}


@dataclass(frozen=True)
class HostedProfile:
    label: str
    host: str
    path: str
    protocol: str
    model: str
    key_name: str
    tokens_per_task: int
    tokens_per_day: int

    @property
    def endpoint(self):
        return f"https://{self.host}{self.path}"

    def mark(self):
        """What the task's record and status say about this seat (H5, H6); no key, ever."""
        return {"seat": "HOSTED", "provider": self.label, "model": self.model, "protocol": self.protocol,
                "host": self.host, "caps": {"tokens_per_task": self.tokens_per_task,
                                            "tokens_per_day": self.tokens_per_day}}


def _plain_file(path, what, *, private, inside=()):
    """The operator's own plain file outside every given root: (path, its lstat)."""
    path = Path(path).expanduser()
    if not path.is_absolute():
        raise ValueError(f"the hosted {what} must be an absolute path")
    try:
        meta = path.lstat()
    except OSError:
        raise ValueError(f"the hosted {what} does not exist") from None
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_nlink != 1:
        raise ValueError(f"the hosted {what} must be a plain file of the operator's own (not a link)")
    if meta.st_mode & (0o077 if private else 0o022):
        raise ValueError(f"the hosted {what} must not be {'readable' if private else 'writable'} by others")
    resolved = path.resolve()
    for root in inside:
        if root is not None and resolved.is_relative_to(Path(root).resolve()):
            raise ValueError(f"the hosted {what} must sit outside the workspace")
    return path, meta


def _read(path, meta, what):
    """Read the file through a descriptor that refuses links, checking it is the file looked at."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        raise ValueError(f"the hosted {what} could not be opened") from None
    with os.fdopen(fd, "rb") as file:
        if not os.path.samestat(os.fstat(file.fileno()), meta):
            raise ValueError(f"the hosted {what} changed while it was read")
        data = file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError(f"the hosted {what} is too large")
    try:
        body = json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError(f"the hosted {what} is not valid JSON") from None
    if type(body) is not dict:
        raise ValueError(f"the hosted {what} must be one JSON object")
    return body


def endpoint_parts(endpoint):
    """(host, path) of an https endpoint on the default port, named by a DNS name (H4)."""
    if type(endpoint) is not str or len(endpoint) > 512 or any(ord(c) < 33 or ord(c) > 126 for c in endpoint):
        raise ValueError("the hosted endpoint must be one https:// URL")
    try:
        parts = urlsplit(endpoint)
        port = parts.port
    except ValueError:
        raise ValueError("the hosted endpoint could not be read") from None
    if parts.scheme != "https":
        raise ValueError("the hosted endpoint must use https://; plain http is refused")
    if parts.username is not None or parts.password is not None:
        raise ValueError("the hosted endpoint must not carry a user name or password; the key goes in the key file")
    if port not in (None, 443):
        raise ValueError("the hosted endpoint must use the default https port 443")
    if parts.query or parts.fragment or endpoint.endswith(("?", "#")):
        raise ValueError("the hosted endpoint must not carry a query or fragment")
    host = (parts.hostname or "").rstrip(".")
    if not _HOST.fullmatch(host) or host == "localhost" or host.endswith(".localhost") or host.split(".")[-1].isdigit():
        raise ValueError("the hosted endpoint must name the provider's host by its DNS name (no address, no localhost)")
    if not _PATH.fullmatch(parts.path or "") or "/../" in parts.path + "/" or "/./" in parts.path + "/":
        raise ValueError("the hosted endpoint needs a plain path, such as /v1/chat/completions")
    return host, parts.path


def load_profile(path, *, inside=()):
    """Read and check the operator's hosted profile (H2). Contacts nothing."""
    path, meta = _plain_file(path, "profile", private=False, inside=inside)
    body = _read(path, meta, "profile")
    if set(body) != _FIELDS:
        raise ValueError("the hosted profile needs exactly these fields: " + ", ".join(sorted(_FIELDS)))
    label, protocol, model, key_name, caps = (body[k] for k in ("label", "protocol", "model", "key_name", "caps"))
    if type(label) is not str or not _LABEL.fullmatch(label):
        raise ValueError("the hosted label is 1 to 48 lowercase letters, digits, dots, dashes or underscores")
    if protocol not in PROTOCOLS:
        raise ValueError("the hosted protocol must be one of: " + ", ".join(PROTOCOLS))
    if type(model) is not str or not _MODEL.fullmatch(model):
        raise ValueError("the hosted model must be the provider's model name (letters, digits and _ . / : -)")
    if type(key_name) is not str or not _LABEL.fullmatch(key_name):
        raise ValueError("the hosted key_name is 1 to 48 lowercase letters, digits, dots, dashes or underscores")
    if type(caps) is not dict or set(caps) != _CAPS or any(
            type(caps[k]) is not int or not 1 <= caps[k] <= MAX_CAP for k in _CAPS):
        raise ValueError("a hosted profile needs caps: tokens_per_task and tokens_per_day, each a whole number "
                         f"from 1 to {MAX_CAP}")
    if caps["tokens_per_task"] > caps["tokens_per_day"]:
        raise ValueError("the hosted tokens_per_task cap cannot be above tokens_per_day")
    host, endpoint_path = endpoint_parts(body["endpoint"])
    return HostedProfile(label, host, endpoint_path, protocol, model, key_name,
                         caps["tokens_per_task"], caps["tokens_per_day"])


def read_key(path, name, *, inside=()):
    """The one key the profile names, from the operator's private key file (H3).

    No message raised here contains a key: a key that is missing or malformed is named only by the
    name the profile gives it."""
    path, meta = _plain_file(path, "key file", private=True, inside=inside)
    keys = _read(path, meta, "key file")
    if name not in keys:
        raise ValueError(f"the hosted key file has no key named {name}")
    key = keys[name]
    if type(key) is not str or not _KEY.fullmatch(key):
        raise ValueError(f"the key named {name} must be 8 to 4096 visible ASCII characters with no spaces")
    return key


async def _default_resolver(host):
    from .seat_web import resolve
    return await resolve(host)


@dataclass(frozen=True)
class Network:
    """How the bench reaches a hosted provider. The defaults are the only production values: the
    system resolver, the checked address on port 443, the system's trusted certificates. Tests point
    `dial` at a stand-in on loopback and `cafile` at the stand-in's own certificate."""
    resolver: object = _default_resolver
    dial: object = None
    cafile: str | None = None


class HostedProvider(OllamaProvider):
    """A hosted seat's transport under H3, H4 and H7, shared by every protocol: the profile's host,
    port 443, TLS verified for that name, public addresses only, the key only in the protocol's own
    header, redirects refused, a reply holding the key refused, the hold's last look before the
    request is written, a hold shutting the call. A protocol adds its PROTOCOL, its key header and
    its generate()."""
    SERVER = "hosted provider"
    PROTOCOL = None
    NAME = None
    wire_name = staticmethod(plain_name)

    def __init__(self, profile, key, *, network=Network(), **options):
        super().__init__(profile.model, port=443, **options)
        if type(profile) is not HostedProfile or profile.protocol != self.PROTOCOL:
            raise ValueError(f"{self.NAME} hosted seat needs {'an' if self.PROTOCOL[0] in 'aeiou' else 'a'} "
                             f"{self.PROTOCOL} hosted profile")
        if type(key) is not str or not _KEY.fullmatch(key):
            raise ValueError("the hosted key is not usable")
        self.profile, self.network = profile, network
        self.PATH = profile.path
        self._secret = key
        self.seat_mark = profile.mark()
        self.pauses = BUSY_PAUSES
        self.busy = None  # while waiting to ask a busy provider again: what the chat window says

    def names_of(self, tools):
        plain = one_name_each(tool["name"] for tool in tools)
        if len(plain) != len(tools):
            raise HostedRefused("one tool is on the model's list twice; nothing was sent", sent=False)
        # An older record's coded names still lead back to their tools, and so do granted tools that are not
        # shown (policy.Offered); a shown tool's name always wins.
        also = {self.wire_name(name): name for name in getattr(tools, "also", ())}
        return also | {_wire_name(tool["name"]): tool["name"] for tool in tools} | plain

    def sibling(self, model):
        """The same provider, key, caps and rules with another of its models in the seat."""
        if type(model) is not str or not _MODEL.fullmatch(model):
            raise ValueError("the hosted model must be the provider's model name (letters, digits and _ . / : -)")
        other = type(self)(replace(self.profile, model=model), self._secret, network=self.network, timeout=self.timeout,
                           context_tokens=self.context_tokens)
        other.pauses = self.pauses
        return other

    def __repr__(self):
        return f"{type(self).__name__}({self.profile.label!r}, {self.profile.model!r})"

    def brief_line(self):
        return hosted_brief(self.profile)

    def _headers(self):
        raise NotImplementedError

    async def _address(self):
        from .seat_web import public
        try:
            addresses = await self.network.resolver(self.profile.host)
        except Exception:
            raise HostedFailed(f"the provider's host {self.profile.host} did not resolve", sent=False,
                               code="unresolved") from None
        if (type(addresses) not in {list, tuple} or not addresses
                or not all(type(a) is str and public(a) for a in addresses)):
            raise HostedRefused(f"the provider's host {self.profile.host} resolves to an address that is not public; "
                                "nothing was sent", sent=False)
        return addresses[0]

    async def _local_chat(self, body):
        """Send one request. A provider that is only busy is asked again, a few times, after the pause it
        names or the runtime's own growing one, whichever is longer (Grandpa's first call, 2026-12-24: a
        full free model named a short pause and five tries went by in six seconds); anything that may
        already have been billed is never sent twice."""
        for tried, pause in enumerate((*self.pauses, None), start=1):
            try:
                return await self._send(body)
            except HostedBusy as exc:
                if pause is None:
                    exc.args = (f"{exc}, and stayed busy after {len(self.pauses) + 1} tries" + (
                        "; free models are often full, so pick another model or try again in a minute"
                        if self.model.endswith(":free") else ""),)
                    raise
                wait = min(max(pause, exc.wait or 0), MAX_PAUSE)
                self.busy = f"{self.model} is full right now. Trying again in {wait:g}s (try {tried + 1} of {len(self.pauses) + 1})"
                try:
                    await asyncio.sleep(wait)
                finally:
                    self.busy = None

    async def models(self):
        """The provider's own list of its models (GET .../models beside the endpoint, same host, same
        rules): [{"id", "name", "context", "prompt", "completion", "tools"}], prices per token."""
        tail, listing = _LISTS[self.PROTOCOL]
        if not self.PATH.endswith("/" + tail):
            raise ValueError("this provider's model list is not read by the runtime")
        raw = await self._send(None, path=self.PATH[:-len(tail)] + listing)
        return model_list(raw)

    async def allowance(self):
        """OpenRouter only: what is left on this key's own limit, in dollars: {"limit", "left"}, both None
        when the key has no limit. Its list of models answers anyone, so this is also the key's test."""
        raw = await self._send(None, path="/api/v1/key")
        try:
            data = json.loads(raw)["data"]
            limit, left = data.get("limit"), data.get("limit_remaining")
        except (ValueError, RecursionError, KeyError, TypeError, AttributeError):
            raise HostedFailed(f"{self.profile.host} answered about the key in a way this runtime cannot read") from None
        plain = [value if type(value) in {int, float} and math.isfinite(value) else None for value in (limit, left)]
        return {"limit": plain[0], "left": plain[1]}

    async def _send(self, body, path=None, most=None, ok=(200,)):
        # Same shape as the loopback adapter: one connect awaited here, the blocking exchange in a
        # thread, and a duplicate descriptor that shuts the socket if the call is cancelled (a hold,
        # a cancel or a timeout), so the provider sees the connection close.
        encoded = None if body is None else json.dumps(body).encode("utf-8")
        async with asyncio.timeout(self.timeout):
            address = await self._address()
            target = (address, 443) if self.network.dial is None else self.network.dial(address, 443)
            family = socket.AF_INET6 if ":" in target[0] else socket.AF_INET
            with socket.socket(family, socket.SOCK_STREAM) as connected:
                connected.setblocking(False)
                try:
                    await asyncio.get_running_loop().sock_connect(connected, target)
                except OSError:
                    raise HostedFailed(f"could not connect to the provider's host {self.profile.host}", sent=False,
                                       code="unreachable") from None
                connected.settimeout(self.timeout)
                with connected.dup() as interrupter:
                    reader = asyncio.create_task(asyncio.to_thread(self._exchange, encoded, connected, path, most, ok))
                    try:
                        return await asyncio.shield(reader)
                    finally:
                        if not reader.done():
                            try:
                                interrupter.shutdown(socket.SHUT_RDWR)
                            except OSError:
                                pass  # It may already have closed on the other side.
                            reader.cancel()
                        await asyncio.gather(reader, return_exceptions=True)

    def _context(self):
        context = ssl.create_default_context(cafile=self.network.cafile)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        return context  # verifies the certificate chain and the host name

    def _exchange(self, encoded, connected, path=None, most=None, ok=(200,)):
        host = self.profile.host
        try:
            tls = self._context().wrap_socket(connected, server_hostname=host)
        except ssl.SSLCertVerificationError:
            raise HostedRefused(f"the server is not {host}: its certificate is not valid for that name; "
                                "nothing was sent", sent=False) from None
        except (ssl.SSLError, OSError):
            raise HostedFailed(f"the TLS connection to {host} failed; nothing was sent", sent=False, code="tls") from None
        # HTTPSConnection only for its default port, so the Host header is the bare name; the socket
        # is the one connected and verified above, and the connection never opens another.
        conn = http.client.HTTPSConnection(host, 443, timeout=self.timeout)
        conn.response_class = _LocalResponse
        conn.auto_open = False
        conn.sock = tls
        try:
            check = ADMIT.get()
            if check is not None:
                check()  # H7: a hold that committed since the engine's last look stops the call here
            try:
                conn.request("GET" if encoded is None else "POST", path or self.PATH, body=encoded, headers={
                    **self._headers(), **({"Content-Type": "application/json"} if encoded is not None else {}), "Accept": "application/json",
                    "Connection": "close", "Accept-Encoding": "identity", "User-Agent": _agent()})
                with conn.getresponse() as response:
                    if response.status in _REDIRECTS:
                        raise HostedRefused(f"the provider at {host} answered with a redirect, which is never "
                                            "followed; nothing was sent anywhere else")
                    if response.status in {401, 403}:
                        raise HostedFailed(f"the provider at {host} refused the key (HTTP {response.status})",
                                           http=response.status, code=_code(_peek(response), self._secret))
                    if response.status not in ok:  # a job taken on to be finished later answers 202 (picture_maker.py, video)
                        raise self._failure(response)
                    show = LIVE.get() if encoded is not None else None
                    if show is not None and response.headers.get_content_type() == "text/event-stream":
                        raw = self._written(response, show)
                    else:
                        raw = _body(response, most or (MAX_RESPONSE if encoded is not None else MAX_CATALOG))
            except ProviderRefused:
                raise
            except ValueError:
                raise HostedFailed(f"the reply from {host} was malformed", code="malformed") from None
            except (http.client.HTTPException, ssl.SSLError, OSError) as exc:
                raise HostedFailed(f"the exchange with {host} failed (connection, TLS or timeout)", code="timeout"
                                   if isinstance(exc, TimeoutError) else "connection") from None
            if self._secret.encode("ascii") in raw:
                raise HostedRefused(f"the reply from {host} contained the key; it was not recorded")
            return raw
        finally:
            conn.close()


    def _written(self, response, show):
        """A reply read as it is written (hosted_stream.py), put back together as the whole reply."""
        host = self.profile.host
        if (response.headers.get_all("Content-Encoding") or ["identity"]) != ["identity"]:
            raise ValueError("unsupported framing")
        try:
            raw = hosted_stream.read(self.PROTOCOL, response.readline, show, self._secret)
        except hosted_stream.Broken:
            raise HostedFailed(f"the provider at {host} broke off while answering", code="connection") from None
        if raw is None:
            raise HostedRefused(f"the reply from {host} contained the key; it was not recorded")
        if len(raw) > MAX_RESPONSE:
            raise ValueError("oversized reply")
        return raw

    def _live(self):
        """The request fields that ask for the reply as it is written: only for a conversation."""
        return {"stream": True} if LIVE.get() is not None and self.transport is None else {}

    def _failure(self, response):
        """The refusal for an HTTP status other than 200, with the provider's sentence as its detail."""
        host, status = self.profile.host, response.status
        raw = _peek(response)
        detail = _detail(raw, self._secret, self.model)
        busy = status in BUSY and not (detail and _SPENT.search(detail))
        words = {402: "has no credit left for this key", 404: "does not have that model or address",
                 429: "is busy" if busy else "says this key's limit or credit is used up",
                 503: "is busy", 529: "is busy"}.get(status)
        exc = (HostedBusy if busy else HostedFailed)(
            f"the provider at {host} {words} (HTTP {status})" if words else
            f"the provider at {host} answered HTTP {status}", http=status, code=_code(raw, self._secret))
        exc.detail = detail
        if busy:
            wait = response.headers.get("Retry-After", "")
            exc.wait = int(wait) if re.fullmatch(r"[0-9]{1,5}", wait) else None
        return exc


def model_list(raw):
    """The models a provider lists, bounded and checked field by field; what is odd is left out."""
    try:
        rows = json.loads(raw)["data"]
    except (ValueError, RecursionError, KeyError, TypeError):
        raise ValueError("the provider's model list could not be read") from None

    def price(value):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) and number >= 0 else None

    found = []
    for row in rows if type(rows) is list else []:
        if type(row) is not dict or type(row.get("id")) is not str or not _MODEL.fullmatch(row["id"]):
            continue
        prices = row["pricing"] if type(row.get("pricing")) is dict else {}
        name = next((row[key] for key in ("name", "display_name") if type(row.get(key)) is str and row[key].strip()
                     and row[key].isprintable()), row["id"])
        supported = row.get("supported_parameters")
        shape = row["architecture"] if type(row.get("architecture")) is dict else {}
        modes = shape.get("input_modalities")
        found.append({"id": row["id"], "name": name[:120],
                      "context": row["context_length"] if type(row.get("context_length")) is int else None,
                      "prompt": price(prices.get("prompt")), "completion": price(prices.get("completion")),
                      "tools": "tools" in supported if type(supported) is list else None,
                      "sees": "image" in modes if type(modes) is list else None})
        if len(found) == 5_000:
            break
    return found


class HostedOpenAIProvider(HostedProvider, OpenAICompatProvider):
    """The OpenAI-compatible protocol over HTTPS with the key as a bearer token."""
    PROTOCOL = "openai"
    NAME = "an OpenAI-compatible"

    def _headers(self):
        return {"Authorization": "Bearer " + self._secret}

    def wire_extras(self):
        # OpenRouter's prompt caching guide, read 2026-12-24: Claude models reuse the part of a
        # conversation they already read (at a fraction of the price) only when asked with this field;
        # the other makers' models do it by themselves.
        extras = self._live()
        if extras:
            extras["stream_options"] = {"include_usage": True}  # else no counts come, and the caps need them
        if self.profile.host == "openrouter.ai" and self.model.startswith("anthropic/"):
            extras["cache_control"] = {"type": "ephemeral"}
        return extras

    def wire_history(self, messages):
        # Some makers refuse a message with blank text: a turn that is only tool calls sends null, and an
        # answer that came back empty is said so.
        history = super().wire_history(messages)
        for message in history:
            if message["role"] == "assistant" and not message["content"].strip():
                message["content"] = None if message.get("tool_calls") else "(empty answer)"
        return history

    def read(self, raw, names):
        """The reply's events. A provider that serves every maker's models also sends an error inside a 200,
        a reply cut at its length limit, and tool calls whose arguments are not JSON: each is named here."""
        host = self.profile.host
        try:
            reply = _strict(raw.decode("utf-8") if type(raw) is bytes else raw)
            choices = reply.get("choices")
            choice = choices[0] if choices else {}
            message = choice.get("message") or {}
            calls = message.get("tool_calls") or []
            counts = reply.get("usage") or {}
            usage = reported_usage(counts.get("prompt_tokens"), counts.get("completion_tokens"), counts.get("cost"))
            stop, error = choice.get("finish_reason"), reply.get("error") or choice.get("error")
        except (ValueError, RecursionError, AttributeError, TypeError, KeyError, IndexError):
            raise HostedFailed(f"the provider at {host} sent a reply this runtime cannot read", code="unreadable") from None
        if error or stop == "error":
            exc = HostedFailed(f"the provider at {host} broke off while answering", usage=usage,
                               code=_code(json.dumps({"error": error}), self._secret))
            exc.detail = _detail(json.dumps({"error": error}), self._secret, self.model)
            raise exc
        if stop == "length" and calls:
            last = calls[-1].get("function") if type(calls[-1]) is dict else None
            last = last if type(last) is dict else {}
            raise StepCut(LONG_STEP, usage=usage, text=message.get("content") if type(message.get("content")) is str else "",
                          tool=names.get(last.get("name"), "unknown") if type(last.get("name")) is str else None,
                          arrived=last.get("arguments") if type(last.get("arguments")) is str else "")
        if stop == "content_filter" and not calls and not (message.get("content") or "").strip():
            raise HostedCut(f"the content filter at {host} stopped the reply", usage=usage)
        for call in calls if type(calls) is list else []:
            item = call.get("function") if type(call) is dict else None
            if type(item) is dict and type(item.get("arguments")) is str:
                try:
                    fine = not item["arguments"].strip() or type(_strict(item["arguments"])) is dict
                except (ValueError, RecursionError):
                    fine = False
                if not fine:
                    item["arguments"] = "{}"  # the tool then says which argument is missing, and the model tries again
        if stop == "length" and type(message.get("content")) is str and message["content"].strip():
            message["content"] += CUT
        try:
            events = list(parse(json.dumps(reply), names | {name: name for name in names.values()}))
        except ValueError:
            raise HostedFailed(f"the provider at {host} sent a reply this runtime cannot read", usage=usage,
                               code="unreadable") from None
        yield from events


class HostedResponsesProvider(HostedProvider):
    """The Responses API over HTTPS with the key as a bearer token (openai_responses.py)."""
    PROTOCOL = "responses"
    NAME = "a Responses API"

    def __init__(self, *args, **options):
        super().__init__(*args, **options)
        self.memory = openai_responses.Memory()

    def _headers(self):
        return {"Authorization": "Bearer " + self._secret}

    async def generate(self, messages, tools, settings):
        names, host = self.names_of(tools), self.profile.host
        predict, cap = wire_options(settings)["num_predict"], self.context_tokens
        if cap is not None:
            predict = min(predict, cap // 4)
        body = openai_responses.request(self.model, messages, tools, predict, self.wire_name, self.memory) | self._live()
        if cap is not None:
            need = math.ceil(weight(body, messages) / BYTES_PER_TOKEN) + predict
            if need > cap:
                raise ProviderLimit(f"request needs about {need} tokens, over the {cap}-token model window")
        raw = await (asyncio.to_thread(self.transport, body) if self.transport is not None else self._local_chat(body))
        try:
            text, calls, short, usage, error = openai_responses.parse(raw, names, self.memory)
        except (ValueError, RecursionError):
            raise HostedFailed(f"the provider at {host} sent a reply this runtime cannot read", code="unreadable") from None
        if short == "max_output_tokens" and text.strip() and not calls:
            text += CUT
        elif short == "max_output_tokens":
            raise StepCut(LONG_STEP, usage=usage, text=text, tool=calls[-1].name if calls else None,
                          arrived=json.dumps(calls[-1].arguments, ensure_ascii=False) if calls else "", limit=predict)
        elif short == "content_filter":
            raise HostedCut(f"the content filter at {host} stopped the reply", usage=usage)
        elif short is not None:
            exc = HostedFailed(f"the provider at {host} broke off while answering", usage=usage,
                               code=_code(json.dumps({"error": error}), self._secret))
            exc.detail = _detail(json.dumps({"error": error}), self._secret, self.model)
            raise exc
        for event in openai_responses.events(text, calls, usage):
            yield event


class HostedAnthropicProvider(HostedProvider):
    """Anthropic's Messages API over HTTPS with the key in x-api-key (anthropic_messages.py)."""
    PROTOCOL = "anthropic"
    NAME = "an Anthropic"

    def _headers(self):
        return {"x-api-key": self._secret, "anthropic-version": anthropic_messages.VERSION}

    async def generate(self, messages, tools, settings):
        names = self.names_of(tools)
        predict = wire_options(settings)["num_predict"]
        cap = self.context_tokens
        if cap is not None:
            predict = min(predict, cap // 4)
        body = anthropic_messages.request(self.model, messages, tools, predict, self.wire_name) | self._live()
        if self.profile.host == "api.anthropic.com":
            body["cache_control"] = {"type": "ephemeral"}  # reuse what this conversation already read, far cheaper
        if cap is not None:
            need = math.ceil(weight(body, messages) / BYTES_PER_TOKEN) + predict
            if need > cap:
                raise ProviderLimit(f"request needs about {need} tokens, over the {cap}-token model window")
        if self.transport is not None:
            raw = await asyncio.to_thread(self.transport, body)
        else:
            raw = await self._local_chat(body)
        broke = _error_inside(raw)
        if broke is not None:
            exc = HostedFailed(f"the provider at {self.profile.host} broke off while answering",
                               code=_code(broke, self._secret))
            exc.detail = _detail(broke, self._secret, self.model)
            raise exc
        try:
            events = list(anthropic_messages.parse(raw, names))
        except anthropic_messages.ReplyCut as cut:
            if cut.cut is None and cut.text.strip():
                # Plain words cut at the limit are kept and marked, as for the other makers.
                events = [ModelEvent("text", cut.text + CUT), ModelEvent("done", usage=cut.usage)]
            else:
                # Cut in the middle of a call (or before a word): never "malformed", never thrown away unseen.
                raise StepCut(LONG_STEP, usage=cut.usage, text=cut.text, tool=cut.cut[0] if cut.cut else None,
                              arrived=cut.cut[1] if cut.cut else "", limit=predict) from None
        except ProviderRefused:
            raise
        except ValueError:
            raise HostedFailed(f"the provider at {self.profile.host} sent a reply this runtime cannot read",
                               code="unreadable") from None
        for event in events:
            yield event


def _error_inside(raw):
    """Anthropic's error reply when it came after a 200 (an error event in a stream), as JSON, or None."""
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return json.dumps(body) if type(body) is dict and body.get("type") == "error" else None


def _peek(response):
    """The start of an error reply, for its code and its sentence; nothing when it cannot be read."""
    try:
        return response.read(65_536)
    except (OSError, http.client.HTTPException, ValueError):
        return b""


def _body(response, limit=MAX_RESPONSE):
    transfer = response.headers.get_all("Transfer-Encoding") or []
    lengths = response.headers.get_all("Content-Length") or []
    encodings = response.headers.get_all("Content-Encoding") or []
    if (len(lengths) > 1 or (transfer and (lengths or len(transfer) != 1 or not response.chunked))
            or (encodings and [v.lower() for v in encodings] != ["identity"])):
        raise ValueError("unsupported framing")
    declared = None
    if lengths:
        if not re.fullmatch(r"[0-9]{1,8}", lengths[0]) or int(lengths[0]) > limit:
            raise ValueError("invalid content length")
        declared = int(lengths[0])
    raw = response.read(limit + 1)
    if len(raw) > limit or (declared is not None and len(raw) != declared):
        raise ValueError("incomplete or oversized reply")
    return raw


def hosted_brief(profile):
    """The brief's line for a hosted seat (H5)."""
    return (f"Model: hosted. You are {profile.model} at the provider {profile.label}, reached over the internet: "
            "this task's instructions, the files you read and your tool results are sent to that provider.")


def provider(profile_path, keys_path, *, inside=(), network=None, **options):
    """The hosted seat's provider from the operator's profile and key file (H2, H3)."""
    profile = load_profile(profile_path, inside=inside)
    key = read_key(keys_path, profile.key_name, inside=inside)
    return seat(profile, key, network=network, **options)


def seat(profile, key, *, network=None, **options):
    """The adapter for a checked profile and its key."""
    adapter = {"openai": HostedOpenAIProvider, "anthropic": HostedAnthropicProvider,
               "responses": HostedResponsesProvider}[profile.protocol]
    return adapter(profile, key, network=network or Network(), **options)


def seat_of(events):
    """The newest hosted-seat mark in a task's record, or None."""
    return next((dict(e["payload"]) for e in reversed(events)
                 if e["kind"] == SEAT_EVENT and type(e["payload"]) is dict), None)


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _tokens(payload):
    """A call's reported prompt plus output tokens, or None when either count was not reported."""
    prompt, output = _count(payload.get("prompt_tokens")), _count(payload.get("output_tokens"))
    return None if prompt is None or output is None else prompt + output


def task_cap(events):
    """The task's own cap in force: the newest of the operator's raise and the seat mark's cap."""
    for event in reversed(events):
        payload = event["payload"] if type(event["payload"]) is dict else {}
        if event["kind"] == RAISE_EVENT and type(payload.get("tokens_per_task")) is int:
            return payload["tokens_per_task"]
        if event["kind"] == SEAT_EVENT and type(payload.get("caps")) is dict:
            value = payload["caps"].get("tokens_per_task")
            if type(value) is int:
                return value
    return None


def _free(mark):
    """True for a seat mark that names one of OpenRouter's free models: its calls cost nothing."""
    return mark.get("host") == "openrouter.ai" and str(mark.get("model")).endswith(":free")


def task_usage(events):
    """(tokens the provider reported for this task's calls, whether its last answered call reported
    none since the operator's last raise). Calls to a free model spend nothing and are left out."""
    used, unreported, seat_mark = 0, False, {}
    for event in events:
        payload = event["payload"] if type(event["payload"]) is dict else {}
        if event["kind"] == SEAT_EVENT:
            seat_mark = payload
        elif _free(seat_mark):
            continue
        elif event["kind"] == RAISE_EVENT:
            unreported = False  # the operator looked and let it go on
        elif event["kind"] == USAGE_KIND:
            tokens = _tokens(payload)
            used += tokens or 0
            if payload.get("outcome") == "answered":
                unreported = tokens is None
    return used, unreported


def day_start(now):
    """The start of the UTC day holding `now` (seconds since the epoch)."""
    return now - now % 86_400


def day_tokens(ledger, label, now):
    """Tokens the provider reported today (UTC) for every task seated on this provider label; calls to
    its free models are left out, as they spend nothing."""
    since, total, seats = day_start(now), 0, {}
    with ledger.transaction() as db:
        for row in db.execute("SELECT task_id, kind, payload, created FROM event WHERE kind IN (?,?) ORDER BY task_id, seq",
                              (SEAT_EVENT, USAGE_KIND)):
            payload = json.loads(row["payload"])
            if row["kind"] == SEAT_EVENT:
                seats[row["task_id"]] = payload
            elif row["created"] >= since:
                seat_mark = seats.get(row["task_id"]) or {}
                if seat_mark.get("provider") == label and not _free(seat_mark):
                    total += _tokens(payload) or 0
    return total


def cap_reached(profile, events, ledger, now):
    """Why this hosted task may not make another model call now (a CAP_EVENT payload), or None."""
    if _free(profile.mark()):
        return None  # nothing is spent, so nothing is capped (Grandpa, 2026-12-24)
    used, unreported = task_usage(events)
    base = {"provider": profile.label, "model": profile.model}
    if unreported:
        return base | {"cap": "unreported", "used": used,
                       "note": "the provider reported no token counts for the last call, so the cap cannot be kept"}
    limit = task_cap(events) or profile.tokens_per_task
    if used >= limit:
        return base | {"cap": "task", "used": used, "limit": limit}
    today = day_tokens(ledger, profile.label, now)
    if today >= profile.tokens_per_day:
        return base | {"cap": "day", "used": today, "limit": profile.tokens_per_day}
    return None


def seat_view(events):
    """The task's hosted seat as status shows it: the newest mark with the task cap in force."""
    seat = seat_of(events)
    if seat is None:
        return None
    caps = dict(seat.get("caps") or {})
    cap = task_cap(events)
    if cap is not None:
        caps["tokens_per_task"] = cap
    return seat | {"caps": caps}


def raise_cap(ledger, task_id, tokens, by):
    """The operator's raise of one hosted task's own cap; refused unless it lets the task go further."""
    if type(tokens) is not int or not 1 <= tokens <= MAX_CAP:
        raise ValueError(f"give the new cap as a whole number of tokens from 1 to {MAX_CAP}")
    row = ledger.get(task_id)
    events = ledger.events(task_id)
    current = task_cap(events)
    if row["profile"].partition(":")[0] != PROFILE or current is None:
        raise ValueError("raise-cap is for a hosted task that has run on its hosted seat")
    used, _ = task_usage(events)
    if tokens <= max(current, used):
        raise ValueError(f"the new cap must be above the task's current cap ({current}) and what it has used ({used})")
    return ledger.change(row, records=[(RAISE_EVENT, {"tokens_per_task": tokens, "was": current, "used": used,
                                                      "by": by})])


def _agent():
    """What a call to a maker says it comes from: no name of ours. The same words the runtime's other requests
    carry (seat_web.agent) where that library is installed, and this language's own name where it is not."""
    try:
        from .seat_web import agent
        return agent()
    except ImportError:
        import sys
        return f"Python/{sys.version_info[0]}.{sys.version_info[1]}"


CHECK_SYSTEM = ("The operator of this runtime is checking that you answer and that you can use a tool. Nothing here "
                "is real work.")
CHECK_ITEM = "lamp"
CHECK_PROMPT = (f"Call the tool check_lookup once, with the item {CHECK_ITEM}. Then answer in one short sentence that "
                "contains the code word it gives you.")
CHECK_TOOL = {"name": "check.lookup", "description": "Look up the code word of one item. It belongs to the operator's "
              "check: it reads nothing and changes nothing.", "parameters": {
                  "type": "object", "properties": {"item": {"type": "string", "description": "the item to look up"}},
                  "required": ["item"], "additionalProperties": False}}
CHECK_WORDS = ("amber", "birch", "cedar", "coral", "ember", "maple", "olive", "pearl", "raven", "slate")
CHECK_AGAIN = "Run the check once more, and if it says the same, pick another model for work."


def check(profile_path, keys_path, *, network=None, seconds=60, out=print):
    """Grandpa's check (plan v9 item 22, v11 item 36), run by the operator by hand: does the model answer, and
    can it use a tool? The first request offers one made-up tool of the check's own; the second gives back what
    the tool said, a code word made up for this run, and the model's answer has to hold it. Never more than two
    requests: when the first is refused outright (HTTP 400, 404, 422) the second asks for a plain answer with no
    tool, which tells a model that cannot use tools from one that is not there. (A provider that is only busy is
    asked again as always, HostedBusy.) Prints what happened and the usage the provider reported; never the key.
    Returns 0 when the model answered and used the tool, 1 when it did not or a call failed, 2 when the profile
    or key file was refused before anything was sent."""
    import secrets
    from .models import Settings
    try:
        profile = load_profile(profile_path)
        # A quarter of the window is the reply's: 4,096 tokens, room for a model that thinks before it writes.
        seat = provider(profile_path, keys_path, network=network, timeout=seconds, context_tokens=16_384)
    except ValueError as exc:
        out(f"The check did not start, nothing was sent: {exc}")
        return 2
    out(f"Sending two small requests to {profile.host} ({profile.label}, model {profile.model}). The provider "
        "bills them as a few tokens; nothing from any workspace is sent.")
    history = [{"role": "system", "content": CHECK_SYSTEM}, {"role": "user", "content": CHECK_PROMPT}]
    word = f"{secrets.choice(CHECK_WORDS)}-{secrets.randbelow(9_000) + 1_000}"
    counted = []  # each answered request's Usage, or None where the provider reported none

    def ask(messages, tools):
        """(the model's text as one printable line, its tool calls)."""
        async def run():
            settings = Settings(profile=PROFILE, context_units=8_000, output_units=16_384)
            return [event async for event in seat.generate(messages, tools, settings)]
        try:
            events = asyncio.run(run())
        except TimeoutError:
            raise HostedFailed(f"the provider at {profile.host} did not answer in time", code="timeout") from None
        except ProviderRefused:
            raise
        except ValueError:
            raise HostedFailed(f"the reply from {profile.host} was not a chat answer this runtime can read",
                               code="unreadable") from None
        counted.append(next((event.usage for event in events if event.kind == "done"), None))
        text = "".join(event.text for event in events if event.kind == "text")
        return (" ".join("".join(c if c.isprintable() else " " for c in text).split()),
                [event.call for event in events if event.kind == "tool"])

    def failed(exc, when=""):
        message = str(exc)
        if "refused the key" in message:
            out(f"The provider refused the key named {profile.key_name}: {message}. Check that key in your key "
                "file; it was not printed.")
        else:
            out(f"The check failed{when}: {message}")
        return 1

    def verdict(text, words, code=1):
        if text:
            out(f"The model answered: {text[:300]}")
        out(words)
        if any(usage is None or usage.prompt_tokens is None and usage.output_tokens is None for usage in counted):
            out("Usage the provider reported: none (a hosted task on this provider would stop at once: its caps "
                "need the provider's counts)")
        else:
            def total(values):
                values = list(values)
                return "not reported" if None in values else f"{sum(values):,}"
            out(f"Usage the provider reported: {total(usage.prompt_tokens for usage in counted)} prompt tokens, "
                f"{total(usage.output_tokens for usage in counted)} output tokens")
        return code

    try:
        text, calls = ask(history, [CHECK_TOOL])
    except ProviderRefused as exc:
        status = getattr(exc, "http", None)
        if status not in {400, 404, 422}:
            return failed(exc)
        try:
            text, _ = ask([history[0], {"role": "user", "content": "Say hello in one short sentence."}], [])
        except ProviderRefused as again:
            return failed(again)
        return verdict(text, f"No tool call: the provider refused the same request with a tool in it (HTTP {status}). "
                             "It can talk, but it cannot do a job here. Pick another model for work.")
    if not calls:
        return verdict(text, "No tool call: the model answered in words instead of calling the check's tool. It can "
                             f"talk, but this check does not show that it can do a job. {CHECK_AGAIN}")
    right = [call.name == CHECK_TOOL["name"] and CHECK_ITEM in str(call.arguments.get("item")).lower() for call in calls]
    if not any(right):
        return verdict(text, "No tool call: the model called something other than the check's tool, or left out what "
                             f"the tool asks for. {CHECK_AGAIN}")
    history.append({"role": "assistant", "content": text, "tool_calls": [
        {"name": call.name if fine else CHECK_TOOL["name"], "arguments": call.arguments} for call, fine in zip(calls, right)]})
    history.extend({"role": "tool", "name": CHECK_TOOL["name"], "content": json.dumps(
        {"status": "ok", "content": word} if fine else {"status": "error", "content": "no such item"})} for fine in right)
    try:
        text, _ = ask(history, [CHECK_TOOL])
    except ProviderRefused as exc:
        return failed(exc, " when it gave the tool's answer back")

    def bare(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())
    if bare(word) not in bare(text):
        return verdict(text, "Half a tool call: the model called the check's tool, but its answer does not use what the "
                             f"tool gave back. {CHECK_AGAIN}")
    return verdict(text, "A tool call works: the model called the check's own harmless tool and used what it gave back.", 0)


def main(argv=None, *, network=None):
    """`xenteck hosted check PROFILE [--hosted-keys FILE]`: the operator's own check of one provider."""
    import argparse
    import sys
    parser = argparse.ArgumentParser(prog="xenteck hosted")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("check", help="Send two small requests to the profile's provider and say whether the model "
                                       "answered, whether it can use a tool, and what usage was reported (the key is "
                                       "never printed)")
    one.add_argument("profile")
    one.add_argument("--hosted-keys", metavar="FILE", default=DEFAULT_KEYS,
                     help=f"Your private key file (default {DEFAULT_KEYS})")
    one.add_argument("--seconds", type=int, default=60, help="Time allowed for each request (default 60)")
    keep = sub.add_parser("key", help="Save one key in your private key file: it is asked for with nothing shown, "
                                      "and never printed (run it yourself, in your own terminal)")
    keep.add_argument("name", help="The key_name your profile uses, such as openrouter")
    keep.add_argument("--hosted-keys", metavar="FILE", default=DEFAULT_KEYS,
                      help=f"Your private key file (default {DEFAULT_KEYS})")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "key":
        from .tryout import save_key
        try:
            return 0 if save_key(args.name, path=args.hosted_keys) else 2
        except ValueError as exc:
            print(f"Nothing was saved: {exc}", file=sys.stderr)
            return 2
    if not 1 <= args.seconds <= 600:
        parser.error("--seconds must be 1 to 600")
    return check(args.profile, args.hosted_keys, network=network, seconds=args.seconds)
