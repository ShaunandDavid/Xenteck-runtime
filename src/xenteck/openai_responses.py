"""The Responses API: the wire form of a hosted seat whose profile says "protocol": "responses".

OpenAI's newest models call tools only here, and xAI calls its older chat address deprecated (both
makers' documentation, read 2026-12-24; docs/DECISIONS.md names the pages). This module only turns the
runtime's history and tools into a request body and the reply into model events; reaching the provider
is hosted.py's shared transport, with every rule it holds.

What it was written from: POST .../responses with `model`, `instructions`, `input` (messages,
`function_call` and `function_call_output` items linked by `call_id`), `tools` with `strict` false,
`max_output_tokens`, and `store` false so the provider keeps no copy for us; a reply whose `output` holds
`reasoning`, `message` and `function_call` items; `status` completed, incomplete or failed; `usage` with
input_tokens and output_tokens.

A model's reasoning items must go back with the results of the calls they led to. They are encrypted and
mean nothing to the runtime, so they are not recorded: Memory keeps the newest replies of this process,
and a request replays those as they came. After a restart the older calls go back without them, which the
documentation does not promise will work. Unverified against a real provider.
"""
from collections import OrderedDict
from hashlib import sha256
import json

from .models import ModelEvent, ToolCall, reported_usage
from .openai_compat import MAX_CALLS, _strict, data_url

MAX_ITEMS = 512
KEPT = 400


class Memory:
    """The newest replies' own output items, by what the runtime recorded of them."""

    def __init__(self):
        self._kept = OrderedDict()

    @staticmethod
    def _name(text, calls):
        return sha256(json.dumps([text, calls], sort_keys=True).encode()).hexdigest()

    def keep(self, text, calls, items):
        self._kept[self._name(text, calls)] = items
        while len(self._kept) > KEPT:
            self._kept.popitem(last=False)

    def find(self, text, calls):
        return self._kept.get(self._name(text, calls))


def _calls(message):
    return message.get("tool_calls") or ([message["tool_call"]] if message.get("tool_call") else [])


def request(model, messages, tools, max_tokens, wire_name, memory):
    instructions, items, waiting = "", [], []
    for index, message in enumerate(messages):
        role, content = message["role"], message["content"]
        if role == "system" and index == 0:
            instructions = content
        elif role == "tool":
            if not waiting:
                raise ValueError("tool result has no matching call")
            items.append({"type": "function_call_output", "call_id": waiting.pop(0), "output": content})
        elif role == "assistant":
            calls = _calls(message)
            plain = [{"name": call["name"], "arguments": call["arguments"]} for call in calls]
            kept = memory.find(content, plain)
            if kept is not None:
                items.extend(kept)
                waiting.extend(item["call_id"] for item in kept if item.get("type") == "function_call")
                continue
            if content.strip() or not calls:
                items.append({"role": "assistant", "content": content if content.strip() else "(empty answer)"})
            for number, call in enumerate(calls):
                ident = f"call_xt{index}_{number}"
                items.append({"type": "function_call", "call_id": ident, "name": wire_name(call["name"]),
                              "arguments": json.dumps(call["arguments"], ensure_ascii=False)})
                waiting.append(ident)
        else:
            items.append({"role": "user", "content": content if not message.get("images") else [
                {"type": "input_text", "text": content}, *({"type": "input_image", "image_url": data_url(image)}
                                                           for image in message["images"])]})
    body = {"model": model, "input": items, "max_output_tokens": max_tokens, "store": False,
            "include": ["reasoning.encrypted_content"]}
    if instructions.strip():
        body["instructions"] = instructions
    if tools:
        body["tools"] = [{"type": "function", "name": wire_name(tool["name"]), "description": tool.get("description", ""),
                          "parameters": tool["parameters"], "strict": False} for tool in tools]
    return body


def parse(raw, names, memory):
    """(events, why it stopped short or None, usage, the provider's error or None). A call whose
    arguments are not a JSON object goes on with none, so the tool says what is missing."""
    reply = _strict(raw.decode("utf-8") if type(raw) is bytes else raw)
    if type(reply) is not dict or type(reply.get("status")) is not str:
        raise ValueError("invalid provider reply")
    counts = reply.get("usage") if type(reply.get("usage")) is dict else {}
    usage = reported_usage(counts.get("input_tokens"), counts.get("output_tokens"), counts.get("cost"))
    output = reply.get("output") if type(reply.get("output")) is list else []
    if len(output) > MAX_ITEMS:
        raise ValueError("invalid provider reply")
    text, calls = "", []
    for item in output:
        kind = item.get("type") if type(item) is dict else None
        if kind == "message" and type(item.get("content")) is list:
            for part in item["content"]:
                if type(part) is dict and part.get("type") == "output_text" and type(part.get("text")) is str:
                    text += part["text"]
                elif type(part) is dict and part.get("type") == "refusal" and type(part.get("refusal")) is str:
                    text += part["refusal"]
        elif kind == "function_call":
            if not all(type(item.get(field)) is str for field in ("call_id", "name", "arguments")):
                raise ValueError("invalid provider tool call")
            try:
                arguments = _strict(item["arguments"]) if item["arguments"].strip() else {}
            except (ValueError, RecursionError):
                arguments = {}
            calls.append(ToolCall(names.get(item["name"], "unknown"), arguments if type(arguments) is dict else {}))
    if len(calls) > MAX_CALLS:
        raise ValueError("too many provider tool calls")
    short = None
    if reply["status"] != "completed":
        details = reply.get("incomplete_details")
        short = details.get("reason") if type(details) is dict and type(details.get("reason")) is str else reply["status"]
    if short is None:
        memory.keep(text, [{"name": call.name, "arguments": call.arguments} for call in calls],
                    [{key: value for key, value in item.items() if value is not None} for item in output
                     if type(item) is dict and item.get("type") in {"reasoning", "message", "function_call"}])
    return text, calls, short, usage, reply.get("error")


def events(text, calls, usage):
    if text:
        yield ModelEvent("text", text)
    for call in calls:
        yield ModelEvent("tool", call=call)
    yield ModelEvent("done", usage=usage)
