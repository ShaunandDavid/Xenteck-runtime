"""Native Ollama adapter. Only an operator-configured local server is supported."""
import asyncio
import http.client
import json
import math
import re
import socket

from .models import (BYTES_PER_TOKEN, MAX_MODEL_SECONDS, MAX_WINDOW_TOKENS, MIN_WINDOW_TOKENS, ModelEvent,
                     ProviderLimit, ToolCall, reported_usage)

MAX_LINE = 262_144
MAX_RESPONSE = 1_048_576
MAX_FRAMES = 4096
# Local adapter token options are not the runtime UTF-8 byte ceilings.
_WIRE_CONTEXT_TOKENS = 8_000
_WIRE_PREDICTION_TOKENS = 2_000
_MAX_WIRE_CONTEXT_TOKENS = 131_072


def _wire_name(name):
    if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", name):
        raise ValueError("invalid tool name")
    return "xt_" + name.encode().hex()


def _object(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError("duplicate provider frame field")
        fields[key] = value
    return fields


def _constant(_):
    raise ValueError("nonfinite provider frame value")


def _number(raw):
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("nonfinite provider frame value")
    return value


def wire_options(settings):
    """Token windows grow with the trusted byte budget and never fall below the defaults."""
    context = max(_WIRE_CONTEXT_TOKENS, -(-(settings.context_units + settings.output_units) // 3))
    return {"num_ctx": min(context, _MAX_WIRE_CONTEXT_TOKENS),
            "num_predict": max(_WIRE_PREDICTION_TOKENS, settings.output_units // 4)}


def parse(lines, names, *, max_line=MAX_LINE):
    ended = False
    seen = 0
    for number, raw in enumerate(lines, start=1):
        if type(raw) not in {str, bytes} or len(raw) > max_line:
            raise ValueError("invalid provider frame size or type")
        if type(raw) is bytes:
            raw = raw.decode("utf-8")
        count = len(raw.encode("utf-8"))
        seen += count
        if ended or count > max_line or seen > MAX_RESPONSE or number > MAX_FRAMES:
            raise ValueError("invalid provider stream size or sequence")
        frame = json.loads(raw, object_pairs_hook=_object, parse_constant=_constant, parse_float=_number)
        if type(frame) is not dict or "error" in frame or type(frame.get("done")) is not bool:
            raise ValueError("provider returned an invalid frame")
        message = frame.get("message", {})
        if type(message) is not dict:
            raise ValueError("invalid provider message")
        content, calls = message.get("content", ""), message.get("tool_calls", [])
        if type(content) is not str or type(calls) is not list:
            raise ValueError("invalid provider message fields")
        if content:
            yield ModelEvent("text", content)
        for pair in calls:
            item = pair.get("function") if type(pair) is dict else None
            if (type(item) is not dict or type(item.get("name")) is not str
                    or type(item.get("arguments")) is not dict):
                raise ValueError("invalid provider tool call")
            yield ModelEvent("tool", call=ToolCall(names.get(item["name"], "unknown"), item["arguments"]))
        ended = frame["done"]
        if ended:
            # Ollama reports the reply's counts on its final frame; a prompt served from its
            # cache may come without prompt_eval_count. Missing or odd counts stay unknown.
            yield ModelEvent("done", usage=reported_usage(frame.get("prompt_eval_count"), frame.get("eval_count")))
    if not ended:
        raise ValueError("provider stream ended early")


class _LocalResponse(http.client.HTTPResponse):
    # Keep stdlib HTTP body handling, but reject chunk records whose lax
    # parsing could otherwise bypass the body cap or imply a complete reply.
    def _read_next_chunk_size(self):
        line = self.fp.readline(1025)
        count = line[:-2].split(b";", 1)[0]
        if (len(line) > 1024 or not line.endswith(b"\r\n")
                or not re.fullmatch(rb"[0-9a-fA-F]{1,16}", count)
                or int(count, 16) > MAX_RESPONSE):
            raise ValueError("invalid local inference chunk size")
        return int(count, 16)

    def _get_chunk_left(self):
        if self.chunk_left == 0:
            if self.fp.read(2) != b"\r\n":
                raise ValueError("incomplete local inference chunk delimiter")
            self.chunk_left = None
        return super()._get_chunk_left()

    def _read_and_discard_trailer(self):
        for _ in range(32):
            line = self.fp.readline(1025)
            if line == b"\r\n":
                return
            if len(line) > 1024 or not line.endswith(b"\r\n"):
                break
        raise ValueError("invalid local inference chunk trailer")


class OllamaProvider:
    PATH = "/api/chat"
    SERVER = "Ollama"
    wire_name = staticmethod(_wire_name)

    def names_of(self, tools):
        """The name each offered tool goes out under, back to the runtime's own name."""
        return {self.wire_name(tool["name"]): tool["name"] for tool in tools}

    def __init__(self, model, port=11434, timeout=10, transport=None, context_tokens=None):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}", model):
            raise ValueError("operator must configure an installed model label")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("invalid port")
        if type(timeout) not in {int, float} or not 0 < timeout <= MAX_MODEL_SECONDS:
            raise ValueError("invalid local inference timeout")
        if context_tokens is not None and (type(context_tokens) is not int
                                           or not MIN_WINDOW_TOKENS <= context_tokens <= MAX_WINDOW_TOKENS):
            raise ValueError("invalid model context window")
        self.model, self.port, self.timeout, self.transport = model, port, timeout, transport
        self.context_tokens = context_tokens

    def refused(self, response):
        """A reply that is not a 200. Its body is never read here: a seat that knows its server says more."""
        raise ValueError(f"local {self.SERVER} returned a non-200 response")

    def wire_extras(self):
        """Fields of the request a seat sets for its own server."""
        return {"think": False}

    def _read_chat(self, body, connected):
        # The socket is already connected to the one permitted address.
        # Disallow HTTPConnection's implicit reconnect path.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        conn.response_class = _LocalResponse
        conn.auto_open = False
        conn.sock = connected
        try:
            conn.request("POST", self.PATH, body=body,
                         headers={"Content-Type": "application/json", "Connection": "close",
                                  "Accept-Encoding": "identity"})
            with conn.getresponse() as response:
                if response.status != 200:
                    self.refused(response)
                transfer = response.headers.get_all("Transfer-Encoding") or []
                lengths = response.headers.get_all("Content-Length") or []
                encodings = response.headers.get_all("Content-Encoding") or []
                if (len(lengths) > 1 or (transfer and (lengths or len(transfer) != 1 or not response.chunked))
                        or (encodings and [v.lower() for v in encodings] != ["identity"])):
                    raise ValueError("unsupported local inference response framing")
                declared = None
                if lengths:
                    if not re.fullmatch(r"[0-9]{1,7}", lengths[0]) or int(lengths[0]) > MAX_RESPONSE:
                        raise ValueError("invalid local inference content length")
                    declared = int(lengths[0])
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE or (declared is not None and len(raw) != declared):
                    raise ValueError("incomplete or oversized local inference response")
                return raw
        finally:
            conn.close()

    async def _local_chat(self, body):
        # Await the one connect without an executor. A separate descriptor
        # can shut down the socket even after HTTPConnection has handed
        # its response a buffered reader and closed its own descriptor.
        encoded = json.dumps(body).encode("utf-8")
        async with asyncio.timeout(self.timeout):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connected:
                connected.setblocking(False)
                await asyncio.get_running_loop().sock_connect(connected, ("127.0.0.1", self.port))
                connected.settimeout(self.timeout)
                with connected.dup() as interrupter:
                    reader = asyncio.create_task(asyncio.to_thread(self._read_chat, encoded, connected))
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

    async def generate(self, messages, tools, settings):
        names = self.names_of(tools)
        history = []
        for message in messages:
            wire = {key: message[key] for key in ("role", "content")}
            calls = message.get("tool_calls") or ([message["tool_call"]] if message.get("tool_call") else [])
            if calls:
                wire["tool_calls"] = [{"type": "function", "function": {
                    "name": self.wire_name(call["name"]), "arguments": call["arguments"]}} for call in calls]
            if message["role"] == "tool":
                wire["tool_name"] = self.wire_name(message["name"])
            history.append(wire)
        options = wire_options(settings)
        cap = self.context_tokens
        if cap is not None:
            # The operator's window wins over the defaults, so the host never has to
            # allocate more than it was told it can hold.
            options = {"num_ctx": cap, "num_predict": min(options["num_predict"], cap // 4)}
        # A streamed reply is one frame per token, so past the default output
        # window the frame and size caps would cut it short. The reply is fully
        # buffered before parsing either way, so a large budget asks for it whole.
        streamed = options["num_predict"] <= _WIRE_PREDICTION_TOKENS
        body = {"model": self.model, "messages": history, "stream": streamed} | self.wire_extras() | {
                "tools": [{"type": "function", "function": tool | {"name": self.wire_name(tool["name"])}} for tool in tools],
                "options": options}
        if cap is not None:
            # Ollama silently cuts a prompt longer than its window, and the part it
            # drops can be the system prompt or tool definitions: refuse instead.
            need = math.ceil(len(json.dumps(body).encode("utf-8")) / BYTES_PER_TOKEN) + options["num_predict"]
            if need > cap:
                raise ProviderLimit(f"request needs about {need} tokens, over the {cap}-token model window")
        if self.transport is not None:
            lines = await asyncio.to_thread(self.transport, body)
        else:
            lines = (await self._local_chat(body)).split(b"\n", MAX_FRAMES)
            if not lines[-1]:
                lines.pop()
        for event in parse(lines, names, max_line=MAX_LINE if streamed else MAX_RESPONSE):
            yield event
