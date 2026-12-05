"""Native Ollama adapter. Only an operator-configured local server is supported."""
import asyncio
import http.client
import json
import math
import re

from .models import ModelEvent, ToolCall

MAX_LINE = 262_144
MAX_RESPONSE = 1_048_576
MAX_FRAMES = 4096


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


def parse(lines, names):
    ended = False
    seen = 0
    for number, raw in enumerate(lines, start=1):
        if type(raw) not in {str, bytes} or len(raw) > MAX_LINE:
            raise ValueError("invalid provider frame size or type")
        if type(raw) is bytes:
            raw = raw.decode("utf-8")
        count = len(raw.encode("utf-8"))
        seen += count
        if ended or count > MAX_LINE or seen > MAX_RESPONSE or number > MAX_FRAMES:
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
            yield ModelEvent("done")
    if not ended:
        raise ValueError("provider stream ended early")


class OllamaProvider:
    def __init__(self, model, port=11434, timeout=10, transport=None):
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}", model):
            raise ValueError("operator must configure an installed model label")
        if not 1 <= port <= 65535:
            raise ValueError("invalid port")
        self.model, self.port, self.timeout = model, port, timeout
        self.transport = transport or self._local_chat

    def _local_chat(self, body):
        # No URL, redirects, credential forwarding, proxy lookup or model pulling.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)
        try:
            conn.request("POST", "/api/chat", body=json.dumps(body), headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError("local Ollama returned a non-200 response")
            lines, total = [], 0
            while raw := response.readline(MAX_LINE + 1):
                total += len(raw)
                if len(raw) > MAX_LINE or total > MAX_RESPONSE:
                    raise ValueError("provider stream exceeded limits")
                lines.append(raw)
                if len(lines) > MAX_FRAMES:
                    raise ValueError("too many provider frames")
            return lines
        finally:
            conn.close()

    async def generate(self, messages, tools, settings):
        names = {_wire_name(tool["name"]): tool["name"] for tool in tools}
        history = []
        for message in messages:
            wire = {key: message[key] for key in ("role", "content")}
            if message.get("tool_call"):
                call = message["tool_call"]
                wire["tool_calls"] = [{"type": "function", "function": {
                    "name": _wire_name(call["name"]), "arguments": call["arguments"]}}]
            if message["role"] == "tool":
                wire["tool_name"] = _wire_name(message["name"])
            history.append(wire)
        body = {"model": self.model, "messages": history, "stream": True, "think": False,
                "tools": [{"type": "function", "function": tool | {"name": _wire_name(tool["name"])}} for tool in tools],
                "options": {"num_ctx": settings.context_units, "num_predict": settings.output_units}}
        for event in parse(await asyncio.to_thread(self.transport, body), names):
            yield event
