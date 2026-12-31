"""A hosted reply as it is written (run plan v11 item 39: "the reply appearing as it is written").

Only a conversation asks for its replies this way (models.LIVE is set while its model call runs); every
other hosted task still asks for them whole. Each protocol sends a reply as server-sent events in its own
pieces. This module puts the pieces back together into the very body the same protocol sends when asked
for it whole, so every check, count and record after it is the one that was there before: nothing is
decided from a piece. What a piece does do is show the text so far to the operator's own window.

Written from the makers' documentation, read 2026-12-25 (docs/DECISIONS.md names the pages): OpenAI's chat
completions chunks (choices[0].delta with content and tool_calls pieces by index, usage in a last chunk),
OpenRouter's (the same, comment lines to skip, an error inside a chunk), OpenAI's Responses events (the
whole response inside response.completed, response.incomplete or response.failed) and Anthropic's Messages
events (message_start, content blocks by index, message_delta with the final counts, message_stop). An
event this module does not know is skipped, as those pages ask.
"""
import http.client
import json

from .openai_compat import MAX_CALLS, _strict

MAX_STREAM = 64 * 1024 * 1024   # the pieces carry far more framing than text
MAX_LINE = 4 * 1024 * 1024      # one event may hold the whole reply (Responses)
MAX_BLOCKS = 512


class Broken(Exception):
    """The stream ended or failed before the reply did."""


def data(readline):
    """The JSON of each event, in order, until the stream ends; `[DONE]` comes as None."""
    seen, held = 0, []
    while True:
        try:
            line = readline(MAX_LINE + 1)
        except TimeoutError:
            raise
        except (OSError, ValueError, http.client.HTTPException):
            raise Broken from None
        seen += len(line)
        if len(line) > MAX_LINE or seen > MAX_STREAM:
            raise ValueError("invalid provider stream size")
        text = line.decode("utf-8").rstrip("\r\n")
        if text.startswith("data:"):
            held.append(text[5:].removeprefix(" "))
        elif not text and held:  # a blank line ends an event; other fields and comments say nothing here
            whole, held = "\n".join(held), []
            yield None if whole.strip() == "[DONE]" else _object(whole)
        if not line:
            if held:  # some servers leave out the last blank line
                whole = "\n".join(held)
                yield None if whole.strip() == "[DONE]" else _object(whole)
            return


def _object(text):
    value = _strict(text)
    if type(value) is not dict:
        raise ValueError("invalid provider stream event")
    return value


class Chat:
    """OpenAI-compatible chat completions."""

    def __init__(self):
        self.text, self.calls, self.stop, self.usage, self.error, self.over = "", {}, None, None, None, False

    def feed(self, event):
        if event is None:
            self.over = True
            return
        if event.get("error"):
            self.error = event["error"]
        if type(event.get("usage")) is dict:
            self.usage = event["usage"]
        choices = event.get("choices")
        choice = choices[0] if type(choices) is list and choices else {}
        delta = (choice.get("delta") if type(choice) is dict else None) or {}
        if type(delta) is not dict:
            raise ValueError("invalid provider stream event")
        if type(delta.get("content")) is str:
            self.text += delta["content"]
        for place, piece in enumerate(delta.get("tool_calls") or []):
            at = piece.get("index") if type(piece.get("index")) is int else place
            if at not in self.calls and len(self.calls) == MAX_CALLS:
                raise ValueError("too many provider tool calls")
            call = self.calls.setdefault(at, {"id": None, "type": "function", "function": {"name": "", "arguments": ""}})
            call["id"] = call["id"] or piece.get("id")
            made = piece.get("function") or {}
            call["function"]["name"] = call["function"]["name"] or made.get("name") or ""
            call["function"]["arguments"] += made.get("arguments") or ""
        self.stop = choice.get("finish_reason") or self.stop
        self.over = self.over or self.stop is not None or self.error is not None

    def whole(self):
        message = {"role": "assistant", "content": self.text or None}
        if self.calls:
            message["tool_calls"] = [self.calls[at] for at in sorted(self.calls)]
        return ({"choices": [{"index": 0, "message": message, "finish_reason": self.stop}]}
                | ({"usage": self.usage} if self.usage is not None else {})
                | ({"error": self.error} if self.error is not None else {}))


class Responses:
    """The Responses API: the last event holds the whole reply; what it leaves out is taken from the
    pieces that were finished before it."""

    def __init__(self):
        self.text, self.items, self.reply, self.over = "", [], None, False

    def feed(self, event):
        if event is None:
            return
        kind = event.get("type")
        if kind in {"response.output_text.delta", "response.refusal.delta"} and type(event.get("delta")) is str:
            self.text += event["delta"]
        elif kind == "response.output_item.done" and type(event.get("item")) is dict:
            if len(self.items) == MAX_BLOCKS:
                raise ValueError("too many provider reply items")
            self.items.append(event["item"])
        elif kind in {"response.completed", "response.incomplete", "response.failed"}:
            if type(event.get("response")) is not dict:
                raise ValueError("invalid provider stream event")
            self.reply, self.over = event["response"], True
        elif kind == "error":
            self.reply, self.over = {"status": "failed", "error": {
                key: event.get(key) for key in ("code", "message")}}, True

    def whole(self):
        if self.reply.get("output"):
            return self.reply
        said = [{"type": "message", "content": [{"type": "output_text", "text": self.text}]}] if self.text else []
        return self.reply | {"output": self.items or said}


class Messages:
    """Anthropic's Messages API."""

    def __init__(self):
        self.text, self.blocks, self.inputs = "", {}, {}
        self.reply, self.usage, self.over = {}, {}, False

    def feed(self, event):
        if event is None:
            return
        kind, at = event.get("type"), event.get("index")
        if kind == "message_start":
            self.reply = dict(event["message"])
            self._count(self.reply.get("usage"))
        elif kind == "content_block_start":
            if type(at) is not int or len(self.blocks) == MAX_BLOCKS:
                raise ValueError("invalid provider reply block")
            self.blocks[at], self.inputs[at] = dict(event["content_block"]), ""
        elif kind == "content_block_delta":
            piece, block = event["delta"], self.blocks[at]
            if piece.get("type") == "text_delta":
                block["text"] = block.get("text", "") + piece["text"]
                self.text += piece["text"]
            elif piece.get("type") == "input_json_delta":
                self.inputs[at] += piece["partial_json"]
        elif kind == "message_delta":
            self.reply |= {key: value for key, value in (event.get("delta") or {}).items() if value is not None}
            self._count(event.get("usage"))  # cumulative, so the newest count stands
        elif kind == "message_stop":
            self.over = True
        elif kind == "error":
            self.reply, self.over = {"type": "error", "error": event.get("error")}, True

    def _count(self, usage):
        if type(usage) is dict:
            self.usage |= {key: value for key, value in usage.items() if value is not None}

    def whole(self):
        if self.reply.get("type") == "error":
            return self.reply
        content = []
        for at in sorted(self.blocks):
            block = self.blocks[at]
            if block.get("type") == "tool_use" and self.inputs[at].strip():
                try:
                    block = block | {"input": _strict(self.inputs[at])}
                except ValueError:
                    if self.reply.get("stop_reason") != "max_tokens":
                        raise
                    # Cut at the output limit in the middle of this call. What arrived is kept as it came, for
                    # the operator to see; the call is never run (anthropic_messages.parse, 2026-12-31).
                    block = {key: value for key, value in block.items() if key != "input"} | {"cut": self.inputs[at]}
            content.append(block)
        return self.reply | {"content": content, "usage": self.usage}


READERS = {"openai": Chat, "responses": Responses, "anthropic": Messages}


def _before_key(text, secret):
    """The text without an ending that could be the start of the key: the rest of it may be in the next piece."""
    for length in range(min(len(secret), len(text)), 7, -1):
        if text.endswith(secret[:length]):
            return text[:-length]
    return text


def read(protocol, readline, show, secret):
    """The whole reply's JSON bytes. `show` gets the text so far after each event that added to it. Broken
    when the stream ends first; None when the text holds the key: then nothing more is shown or read."""
    reader, shown = READERS[protocol](), ""
    try:
        for event in data(readline):
            reader.feed(event)
            if reader.text != shown:
                if secret in reader.text:
                    return None
                show(_before_key(reader.text, secret))
                shown = reader.text
            if event is None or (reader.over and protocol != "openai"):
                break  # chat completions may still send their usage after the reply's last piece
    except (KeyError, TypeError, AttributeError, RecursionError):
        raise ValueError("invalid provider stream event") from None
    except Broken:
        if not reader.over:
            raise
    if not reader.over:
        raise Broken
    return json.dumps(reader.whole(), ensure_ascii=False).encode("utf-8")
