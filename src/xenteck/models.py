"""Model contracts have no dependency on an inference vendor."""
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
import math
from typing import Protocol


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict


@dataclass(frozen=True)
class ModelEvent:
    kind: str
    text: str = ""
    call: ToolCall | None = None


DEFAULT_CONTEXT_BYTES = 8_000
MIN_CONTEXT_BYTES = 512
_MAX_ARGUMENT_BYTES = 1_048_576
_MAX_ARGUMENT_NODES = 4096
_MAX_ARGUMENT_DEPTH = 8


def checked_event(event):
    """Admit one normalized event and detach its data from the provider."""
    if type(event) is not ModelEvent or type(event.kind) is not str or type(event.text) is not str:
        raise ValueError("invalid model event")
    if event.kind == "text" and event.call is None:
        return ModelEvent("text", event.text)
    if event.kind == "done" and event.text == "" and event.call is None:
        return ModelEvent("done")
    if event.kind != "tool" or event.text != "" or type(event.call) is not ToolCall:
        raise ValueError("invalid model event")
    call = event.call
    if (type(call.name) is not str or not 0 < len(call.name) <= 128
            or not call.name.isascii() or type(call.arguments) is not dict):
        raise ValueError("invalid model tool call")

    remaining_bytes, remaining_nodes = _MAX_ARGUMENT_BYTES, _MAX_ARGUMENT_NODES

    def copy(value, depth):
        nonlocal remaining_bytes, remaining_nodes
        remaining_nodes -= 1
        if depth > _MAX_ARGUMENT_DEPTH or remaining_nodes < 0:
            raise ValueError("model tool argument structure exceeded limits")
        if type(value) is str:
            if len(value) > remaining_bytes:
                raise ValueError("model tool argument text exceeded limits")
            remaining_bytes -= len(value.encode("utf-8"))
            if remaining_bytes < 0:
                raise ValueError("model tool argument text exceeded limits")
            return value
        if type(value) is dict:
            result = {}
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("model tool argument keys must be strings")
                result[copy(key, depth + 1)] = copy(item, depth + 1)
            return result
        if type(value) is list:
            return [copy(item, depth + 1) for item in value]
        if value is None or type(value) is bool:
            return value
        if type(value) is int and value.bit_length() <= 64:
            return value
        if type(value) is float and math.isfinite(value):
            return value
        raise ValueError("model tool arguments must be bounded JSON data")

    return ModelEvent("tool", call=ToolCall(call.name, copy(call.arguments, 0)))


@dataclass(frozen=True)
class Settings:
    profile: str = "fixture"
    context_units: int = DEFAULT_CONTEXT_BYTES
    output_units: int = 2_000
    prior_turns: int = 0


class ModelProvider(Protocol):
    def generate(self, messages: Sequence[Mapping], tools: Sequence[Mapping],
                 settings: Settings) -> AsyncIterator[ModelEvent]: ...


@dataclass
class ScriptedProvider:
    """Fixtures are indexed by persisted model turns, so a restart is deterministic."""
    script: Mapping[int, tuple[ModelEvent, ...]]
    observations: list[tuple] = field(default_factory=list)

    async def generate(self, messages, tools, settings):
        self.observations.append(tuple(messages))
        turn = settings.prior_turns
        for item in self.script.get(turn, (ModelEvent("done"),)):
            yield item


class ProviderRegistry:
    def __init__(self, providers: Mapping[str, ModelProvider], *, context_bytes: Mapping[str, int] | None = None):
        self._providers = dict(providers)
        if context_bytes is not None and not isinstance(context_bytes, Mapping):
            raise ValueError("provide per-profile context byte ceilings as a mapping")
        limits = dict(context_bytes) if context_bytes is not None else {}
        if any(profile not in self._providers or type(ceiling) is not int
               or not MIN_CONTEXT_BYTES <= ceiling <= DEFAULT_CONTEXT_BYTES for profile, ceiling in limits.items()):
            raise ValueError("context ceiling must name a registered profile and be 512–8000 bytes")
        self._context_bytes = limits


    @property
    def profiles(self):
        return tuple(self._providers)

    def resolve(self, profile: str) -> ModelProvider:
        if profile not in self._providers:
            raise ValueError("unknown model profile")
        return self._providers[profile]

    def settings_for(self, profile: str, *, prior_turns: int) -> Settings:
        """Build trusted runtime settings, not provider- or task-supplied limits."""
        if profile not in self._providers:
            raise ValueError("unknown model profile")
        return Settings(profile=profile, context_units=self._context_bytes.get(profile, DEFAULT_CONTEXT_BYTES),
                        prior_turns=prior_turns)
