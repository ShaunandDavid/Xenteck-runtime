"""OpenAI-compatible chat completions adapter for local model servers.

llama.cpp's server, vLLM, LM Studio and others speak POST /v1/chat/completions. Only an
operator-configured server on literal loopback is supported, with no API key: the same
one-address transport and response-framing checks as the Ollama adapter. The reply is
asked for whole (no streaming) and parsed strictly; tool arguments arrive as a JSON string
that must decode to one object.
"""
import asyncio
import json
import math

from .models import BYTES_PER_TOKEN, ModelEvent, ProviderLimit, ToolCall, reported_usage
from .ollama import MAX_RESPONSE, OllamaProvider, _constant, _number, _object, _wire_name, wire_options

DEFAULT_PORT = 8080  # llama.cpp's server; vLLM uses 8000 and LM Studio 1234: pass --model-port
MAX_CALLS = 64


def _strict(raw):
    return json.loads(raw, object_pairs_hook=_object, parse_constant=_constant, parse_float=_number)


def parse(raw, names):
    if type(raw) not in {str, bytes} or len(raw) > MAX_RESPONSE:
        raise ValueError("invalid provider response size or type")
    reply = _strict(raw.decode("utf-8") if type(raw) is bytes else raw)
    if type(reply) is not dict or "error" in reply or type(reply.get("choices")) is not list or not reply["choices"]:
        raise ValueError("provider returned an invalid reply")
    choice = reply["choices"][0]
    message = choice.get("message") if type(choice) is dict else None
    if type(message) is not dict:
        raise ValueError("invalid provider message")
    content, calls = message.get("content"), message.get("tool_calls")
    if content is None:
        content = ""
    if calls is None:
        calls = []
    if type(content) is not str or type(calls) is not list or len(calls) > MAX_CALLS:
        raise ValueError("invalid provider message fields")
    if content:
        yield ModelEvent("text", content)
    for pair in calls:
        item = pair.get("function") if type(pair) is dict else None
        if type(item) is not dict or type(item.get("name")) is not str or type(item.get("arguments")) is not str:
            raise ValueError("invalid provider tool call")
        arguments = _strict(item["arguments"]) if item["arguments"].strip() else {}
        if type(arguments) is not dict:
            raise ValueError("provider tool arguments are not an object")
        yield ModelEvent("tool", call=ToolCall(names.get(item["name"], "unknown"), arguments))
    # The usage block is optional in the protocol; missing or odd counts stay unknown.
    counts = reply.get("usage")
    if type(counts) is not dict:
        counts = {}
    yield ModelEvent("done", usage=reported_usage(counts.get("prompt_tokens"), counts.get("completion_tokens"),
                                                  counts.get("cost")))


PICTURE_BYTES = 5_000  # what one picture is counted as in the window check: about 2,000 tokens


def data_url(image):
    return f"data:{image['kind']};base64,{image['data']}"


def weight(body, messages):
    """The request's size in bytes for the window check, a picture counted as a picture and not as text."""
    images = [image for message in messages for image in message.get("images") or ()]
    return len(json.dumps(body).encode("utf-8")) - sum(len(image["data"]) for image in images) + PICTURE_BYTES * len(images)


def wire_messages(messages, wire_name=_wire_name):
    """Runtime history in chat-completions form; each tool result answers the oldest open call."""
    history, waiting = [], []
    for index, message in enumerate(messages):
        calls = message.get("tool_calls") or ([message["tool_call"]] if message.get("tool_call") else [])
        if message["role"] == "tool":
            if not waiting:
                raise ValueError("tool result has no matching call")
            history.append({"role": "tool", "tool_call_id": waiting.pop(0), "content": message["content"]})
            continue
        wire = {"role": message["role"], "content": message["content"]}
        if message.get("images"):
            wire["content"] = [{"type": "text", "text": message["content"]}] + [
                {"type": "image_url", "image_url": {"url": data_url(image)}} for image in message["images"]]
        if calls:
            ids = [f"call_{index}_{number}" for number in range(len(calls))]
            wire["tool_calls"] = [{"id": ident, "type": "function", "function": {
                "name": wire_name(call["name"]), "arguments": json.dumps(call["arguments"], ensure_ascii=False)}}
                for ident, call in zip(ids, calls)]
            waiting.extend(ids)
        history.append(wire)
    return history


class OpenAICompatProvider(OllamaProvider):
    PATH = "/v1/chat/completions"
    SERVER = "OpenAI-compatible server"

    def __init__(self, model, port=DEFAULT_PORT, **options):
        super().__init__(model, port=port, **options)

    async def generate(self, messages, tools, settings):
        names = self.names_of(tools)
        predict = wire_options(settings)["num_predict"]
        cap = self.context_tokens
        if cap is not None:
            predict = min(predict, cap // 4)
        body = {"model": self.model, "messages": self.wire_history(messages), "stream": False, "max_tokens": predict,
                "tools": [{"type": "function", "function": tool | {"name": self.wire_name(tool["name"])}}
                          for tool in tools]}
        if not tools:
            del body["tools"]
        body |= self.wire_extras()
        if cap is not None:
            need = math.ceil(weight(body, messages) / BYTES_PER_TOKEN) + predict
            if need > cap:
                raise ProviderLimit(f"request needs about {need} tokens, over the {cap}-token model window")
        raw = await (self._transported(body) if self.transport is not None else self._local_chat(body))
        for event in self.read(raw, names):
            yield event

    def read(self, raw, names):
        return parse(raw, names)

    def wire_history(self, messages):
        return wire_messages(messages, self.wire_name)

    def wire_extras(self):
        """Fields only one provider understands (hosted.py); a local server gets none."""
        return {}

    async def _transported(self, body):
        return await asyncio.to_thread(self.transport, body)
