"""Native Ollama adapter. Only an operator-configured local server is supported."""
import asyncio
import http.client
import json
import re

from .models import ModelEvent, ToolCall

MAX_LINE = 262_144
MAX_RESPONSE = 1_048_576


def _wire_name(name):
    if not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", name):
        raise ValueError("invalid tool name")
    return "xt_" + name.encode().hex()


def parse(lines, names):
    ended = False
    seen = 0
    for raw in lines:
        seen += len(raw)
        if ended or len(raw) > MAX_LINE or seen > MAX_RESPONSE:
            raise ValueError("invalid provider stream size or sequence")
        frame = json.loads(raw)
        if frame.get("error") or not isinstance(frame.get("done"), bool):
            raise ValueError("provider returned an invalid frame")
        message = frame.get("message", {})
        if message.get("content"):
            if not isinstance(message["content"], str):
                raise ValueError("invalid provider text")
            yield ModelEvent("text", message["content"])
        for pair in message.get("tool_calls", []):
            item = pair["function"]
            name = names.get(item["name"], "unknown")
            if not isinstance(item["arguments"], dict):
                raise ValueError("invalid provider tool arguments")
            yield ModelEvent("tool", call=ToolCall(name, item["arguments"]))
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
                if len(lines) > 4096:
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
