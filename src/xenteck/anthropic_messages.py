"""Anthropic's Messages API: the wire form of a hosted seat whose profile says "protocol": "anthropic"
(run plan v9, item 21, D3).

This module only turns the runtime's history and tools into a request body and the reply into the
runtime's model events. Everything about reaching the provider (the profile's host only, port 443, TLS
verified for that name, public addresses only, no redirect, the key only in its header, a reply holding
the key refused, the hold's last look before the request is written, a hold closing the call) is
hosted.py's shared transport, the same code the OpenAI-compatible protocol uses.

What the adapter was written from (Anthropic's documentation, read 2026-12-17; docs/DECISIONS.md names the
pages and what could not be read): POST /v1/messages; the key in the x-api-key header; the
anthropic-version header, whose documented value that day was 2026-10-21; the system prompt as the
top-level "system" field; turns of role user and assistant whose content is a list of blocks; a tool as
name, description and input_schema; the model's calls as tool_use blocks (id, name, input) with
stop_reason "tool_use"; each call answered by a tool_result block (tool_use_id, content) in the next user
turn, results first; usage as input_tokens, output_tokens and, when a prompt cache was used,
cache_creation_input_tokens and cache_read_input_tokens.

Strict like the other adapters: duplicate fields, non-finite numbers, a block type the runtime does not
know, tool calls that contradict the stop reason, or a stop reason it does not know are refused, never
half-used. A reply the provider stopped short (its output limit, its context window, a refusal, a paused
server-side loop) is never used: its tool calls do not run and its text is not taken as the answer; the
runtime names the reason and keeps the provider's counts for the record and the caps.
"""
import json
import re

from .models import ProviderRefused, ToolCall, ModelEvent, reported_count, reported_usage
from .ollama import MAX_RESPONSE, _wire_name
from .openai_compat import MAX_CALLS, _strict

VERSION = "2026-10-21"  # the anthropic-version the documentation showed on 2026-12-17; pinned, never from a task
MAX_BLOCKS = 256
EMPTY = "[no text]"  # the protocol refuses an empty text block; the runtime's own stand-in for one
_TOOL_NAME = re.compile(r"[a-zA-Z0-9_-]{1,128}")
FINISHED = {"end_turn", "stop_sequence"}
CALLING = "tool_use"
STOPPED = {
    "max_tokens": "the provider stopped the reply at its output limit",
    "model_context_window_exceeded": "the provider stopped the reply at the model's context window",
    "refusal": "the model declined to answer",
    "pause_turn": "the provider paused a server-side loop, which this runtime does not continue",
}
SKIPPED = {"thinking", "redacted_thinking"}  # the model's own reasoning blocks: not text, not a call
CUT_AT = "max_tokens"


class ReplyStopped(ProviderRefused):
    """A reply the provider stopped short; the message is runtime-written and names the stop reason."""


class ReplyCut(ReplyStopped):
    """A reply that ended at the output limit. `text` is what it had said; `cut` is (tool name, what arrived
    of its input) when it ended inside a call, else None. Nothing in it was run."""

    def __init__(self, message, *, text="", cut=None, **options):
        super().__init__(message, **options)
        self.text, self.cut = text, cut


def _text(content):
    if type(content) is not str:
        raise ValueError("invalid saved conversation text")
    return {"type": "text", "text": content if content.strip() else EMPTY}


def wire(messages, wire_name=_wire_name):
    """(system prompt, turns) in the Messages API's form.

    The runtime's history is its instructions, then user, assistant and tool messages. Each tool result
    answers the oldest open call, right after the call's turn; consecutive messages of one role become one
    turn, tool results first."""
    if not messages or messages[0].get("role") != "system" or type(messages[0].get("content")) is not str:
        raise ValueError("the history must start with the runtime's instructions")
    turns, waiting = [], []

    def add(role, blocks):
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"].extend(blocks)
        else:
            turns.append({"role": role, "content": list(blocks)})

    for index, message in enumerate(messages[1:], start=1):
        role = message.get("role")
        if role == "tool":
            if not waiting:
                raise ValueError("tool result has no matching call")
            if type(message.get("content")) is not str:
                raise ValueError("invalid saved tool result")
            add("user", [{"type": "tool_result", "tool_use_id": waiting.pop(0), "content": message["content"]}])
            continue
        if waiting:
            raise ValueError("a tool call has no result before the next turn")
        if role == "user":
            add("user", [{"type": "image", "source": {"type": "base64", "media_type": image["kind"], "data": image["data"]}}
                         for image in message.get("images") or ()] + [_text(message.get("content"))])
        elif role == "assistant":
            calls = message.get("tool_calls") or ([message["tool_call"]] if message.get("tool_call") else [])
            content = message.get("content")
            blocks = [_text(content)] if type(content) is not str or content.strip() or not calls else []
            ids = [f"toolu_xt{index}_{number}" for number in range(len(calls))]
            for ident, call in zip(ids, calls):
                if type(call.get("arguments")) is not dict:
                    raise ValueError("invalid saved tool call")
                blocks.append({"type": "tool_use", "id": ident, "name": wire_name(call["name"]),
                               "input": call["arguments"]})
            add("assistant", blocks)
            waiting.extend(ids)
        else:
            raise ValueError("the runtime's instructions come first and only once")
    if waiting:
        raise ValueError("a tool call has no result before the next turn")
    if not turns or turns[0]["role"] != "user":
        raise ValueError("the history must start with the task")
    if turns[-1]["role"] != "user":
        raise ValueError("the history ends with the model's own turn, which this protocol would continue")
    return messages[0]["content"], turns


def request(model, messages, tools, max_tokens, wire_name=_wire_name):
    """The request body for POST /v1/messages; asked for whole unless the caller adds "stream" (hosted.py)."""
    system, turns = wire(messages, wire_name)
    body = {"model": model, "max_tokens": max_tokens, "messages": turns}
    if system.strip():
        body["system"] = system
    if tools:
        body["tools"] = []
        for tool in tools:
            name = wire_name(tool["name"])
            if not _TOOL_NAME.fullmatch(name):
                raise ValueError("a tool name is too long for the Anthropic protocol")
            entry = {"name": name}
            if tool.get("description"):
                entry["description"] = tool["description"]
            entry["input_schema"] = tool["parameters"]
            body["tools"].append(entry)
    return body


def _usage(counts):
    """The provider's own counts: prompt = input + cache writes + cache reads, so a cap counts every input
    token the provider read; a count it did not report, or reported oddly, stays unknown."""
    if type(counts) is not dict:
        return None
    prompt = reported_count(counts.get("input_tokens"))
    for field in ("cache_creation_input_tokens", "cache_read_input_tokens"):
        if field in counts and counts[field] is not None:
            extra = reported_count(counts[field])
            prompt = None if prompt is None or extra is None else prompt + extra
    return reported_usage(prompt, counts.get("output_tokens"))


def parse(raw, names):
    """The reply's model events: its text, its tool calls, then done with the provider's counts."""
    if type(raw) not in {str, bytes} or len(raw) > MAX_RESPONSE:
        raise ValueError("invalid provider response size or type")
    reply = _strict(raw.decode("utf-8") if type(raw) is bytes else raw)
    if type(reply) is not dict or reply.get("type") != "message" or reply.get("role") != "assistant":
        raise ValueError("provider returned an invalid reply")
    content, stop = reply.get("content"), reply.get("stop_reason")
    if type(content) is not list or len(content) > MAX_BLOCKS or type(stop) is not str:
        raise ValueError("invalid provider reply fields")
    usage = _usage(reply.get("usage"))
    text, calls, cut = "", [], None
    for index, block in enumerate(content):
        kind = block.get("type") if type(block) is dict else None
        if kind == "text" and type(block.get("text")) is str:
            text += block["text"]
        elif kind == "tool_use" and type(block.get("id")) is str and type(block.get("name")) is str:
            if stop == CUT_AT and index == len(content) - 1:
                # The reply ended at the output limit inside this call. Whether its input is whole cannot be
                # known, so it is never run; what arrived is kept for the operator (hosted_stream.Messages.whole).
                given = block.get("cut") if type(block.get("cut")) is str else (
                    json.dumps(block["input"], ensure_ascii=False) if block.get("input") else "")
                cut = (names.get(block["name"], "unknown"), given)
                continue
            if type(block.get("input")) is not dict:
                raise ValueError("provider tool arguments are not an object")
            calls.append(ToolCall(names.get(block["name"], "unknown"), block["input"]))
        elif kind not in SKIPPED:
            raise ValueError("unsupported provider reply block")
    if stop == CUT_AT:
        raise ReplyCut(f"{STOPPED[stop]} (stop_reason {stop})", text=text, cut=cut, usage=usage)
    if stop in STOPPED:
        raise ReplyStopped(f"{STOPPED[stop]} (stop_reason {stop}); it was not used", usage=usage)
    if stop == CALLING:
        if not calls:
            raise ValueError("provider stopped for a tool call without one")
    elif stop not in FINISHED or calls:
        raise ValueError("provider stop reason does not match its reply")
    if len(calls) > MAX_CALLS:
        raise ValueError("too many provider tool calls")
    if text:
        yield ModelEvent("text", text)
    for call in calls:
        yield ModelEvent("tool", call=call)
    yield ModelEvent("done", usage=usage)
