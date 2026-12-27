"""Model contracts have no dependency on an inference vendor."""
from collections.abc import AsyncIterator, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
import math
from typing import Protocol


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict


# Largest token count the runtime records for one call; a larger report is not believed.
MAX_TOKEN_COUNT = 2 ** 31 - 1


@dataclass(frozen=True)
class Usage:
    """Token counts a model server reported for one call. None is "not reported", never zero."""
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    # What the provider said the call cost, in its own credits (dollars at OpenRouter); None if unsaid.
    cost: float | None = None


def reported_count(value):
    """A server-reported token count, or None when it is absent or not a whole number in range.

    The counts are the operator's record, not a contract: an odd value is recorded as
    unknown instead of failing the call that produced the answer."""
    return value if type(value) is int and 0 <= value <= MAX_TOKEN_COUNT else None


def reported_cost(value):
    """A provider-reported cost, or None when it is absent, negative or not a finite number."""
    return (float(value) if type(value) in {int, float} and math.isfinite(value) and 0 <= value <= 1_000_000
            else None)


def reported_usage(prompt, output, cost=None):
    """Usage from the raw reported values, or None when the server reported none."""
    usage = Usage(reported_count(prompt), reported_count(output), reported_cost(cost))
    return None if usage == Usage() else usage


@dataclass(frozen=True)
class ModelEvent:
    kind: str
    text: str = ""
    call: ToolCall | None = None
    # Only on "done": the token counts the server reported for the whole reply.
    usage: Usage | None = None


DEFAULT_CONTEXT_BYTES = 8_000
# Operator ceiling for one model call; a reasoning model on a CPU-only host can need minutes.
MAX_MODEL_SECONDS = 3_600
MIN_CONTEXT_BYTES = 512
_MAX_ARGUMENT_BYTES = 1_048_576
_MAX_ARGUMENT_NODES = 4096
_MAX_ARGUMENT_DEPTH = 8


def _checked_usage(usage):
    if usage is None:
        return None
    if type(usage) is not Usage or any(
            value is not None and (type(value) is not int or not 0 <= value <= MAX_TOKEN_COUNT)
            for value in (usage.prompt_tokens, usage.output_tokens)):
        raise ValueError("invalid model token counts")
    if usage.cost != reported_cost(usage.cost):
        raise ValueError("invalid model cost")
    return Usage(usage.prompt_tokens, usage.output_tokens, usage.cost)


def checked_event(event):
    """Admit one normalized event and detach its data from the provider."""
    if type(event) is not ModelEvent or type(event.kind) is not str or type(event.text) is not str:
        raise ValueError("invalid model event")
    if event.kind == "done" and event.text == "" and event.call is None:
        return ModelEvent("done", usage=_checked_usage(event.usage))
    if event.usage is not None:
        raise ValueError("only a finished reply carries token counts")
    if event.kind == "text" and event.call is None:
        return ModelEvent("text", event.text)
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
class ProfileLimits:
    """Trusted launch-time bounds, never populated from task or provider output."""
    context_bytes: int = DEFAULT_CONTEXT_BYTES
    output_bytes: int = 2_000
    history_preview_chars: int = 512
    tool_result_bytes: int = 2_048
    provider_seconds: float | None = None

    def __post_init__(self):
        fields = ((self.context_bytes, MIN_CONTEXT_BYTES, 262_144), (self.output_bytes, 64, 65_536),
                  (self.history_preview_chars, 64, 65_536), (self.tool_result_bytes, 64, 65_536))
        if any(type(value) is not int or not lo <= value <= hi for value, lo, hi in fields):
            raise ValueError("invalid trusted profile byte or preview limits")
        if self.provider_seconds is not None and (type(self.provider_seconds) not in {int, float}
                                                   or not 0.1 <= self.provider_seconds <= MAX_MODEL_SECONDS):
            raise ValueError("invalid trusted provider deadline")


# Operator-selected large budget for a real model in an open seat. Every value
# is still a trusted launch-time bound, never taken from a task or a model.
OPEN_SEAT_LIMITS = ProfileLimits(context_bytes=262_144, output_bytes=65_536, history_preview_chars=65_536,
                                 tool_result_bytes=65_536, provider_seconds=300)
OPEN_SEAT_WALL_SECONDS = 3_600
# Conservative bytes per token for JSON, code and prose sent to a local model.
BYTES_PER_TOKEN = 2.5
MIN_WINDOW_TOKENS = 4_096
MAX_WINDOW_TOKENS = 131_072


class ProviderLimit(ValueError):
    """A request refused by the runtime's own model-window check; the message is runtime-written."""


class ProviderRefused(ValueError):
    """A model call refused or failed under the runtime's own rules (hosted.py); the message is
    runtime-written, never provider text and never a key, so the record may show it. `sent` is
    False when it stopped before the request was written: no call reached the model. `usage` is
    the provider's own counts when it answered a reply the runtime did not use (a reply it stopped
    short), so the record and the caps still count what the call spent."""

    def __init__(self, message, *, sent=True, usage=None):
        super().__init__(message)
        self.sent = sent
        self.usage = _checked_usage(usage) if sent else None


# The engine's hold check for the model call in progress (engine._loop sets it for a run): a
# provider that sends outside the bench calls it once more just before it writes the request.
ADMIT = ContextVar("xenteck_model_admit", default=None)
# Set while a conversation's model call runs: a function that takes the text of the reply so far. A provider
# that can (hosted.py) then asks for the reply as it is written and shows it; the reply itself still comes
# back whole and is checked and recorded as always.
LIVE = ContextVar("xenteck_model_live", default=None)


def fitted_limits(limits, tokens, reserved_bytes):
    """Shrink trusted byte budgets so a request fits a model window of `tokens`.

    A quarter of the window is kept for the reply; `reserved_bytes` covers the tool
    schemas and framing that travel outside the message history. Never raises a limit.
    """
    if type(tokens) is not int or not MIN_WINDOW_TOKENS <= tokens <= MAX_WINDOW_TOKENS:
        raise ValueError(f"model context must be {MIN_WINDOW_TOKENS} to {MAX_WINDOW_TOKENS} tokens")
    predict = tokens // 4
    room = int((tokens - predict) * BYTES_PER_TOKEN) - reserved_bytes
    if room < 4_096:
        raise ValueError(f"a {tokens}-token window leaves no room for history after the offered tools")
    share = max(64, room // 4)
    return ProfileLimits(context_bytes=min(limits.context_bytes, room),
                         output_bytes=min(limits.output_bytes, max(64, predict * 4)),
                         history_preview_chars=min(limits.history_preview_chars, share),
                         tool_result_bytes=min(limits.tool_result_bytes, share),
                         provider_seconds=limits.provider_seconds)
MAX_WALL_SECONDS = 86_400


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
    def __init__(self, providers: Mapping[str, ModelProvider], *, context_bytes: Mapping[str, int] | None = None,
                 profile_limits: Mapping[str, ProfileLimits] | None = None):
        self._providers = dict(providers)
        if context_bytes is not None and not isinstance(context_bytes, Mapping):
            raise ValueError("provide per-profile context byte ceilings as a mapping")
        limits = dict(context_bytes) if context_bytes is not None else {}
        if any(profile not in self._providers or type(ceiling) is not int
               or not MIN_CONTEXT_BYTES <= ceiling <= DEFAULT_CONTEXT_BYTES for profile, ceiling in limits.items()):
            raise ValueError("context ceiling must name a registered profile and be 512–8000 bytes")
        if profile_limits is not None and not isinstance(profile_limits, Mapping):
            raise ValueError("provide trusted limits by profile")
        self._limits = dict(profile_limits or {})
        if any(profile not in self._providers or profile in limits or type(value) is not ProfileLimits
               for profile, value in self._limits.items()):
            raise ValueError("trusted limits must name registered profiles without conflicting ceilings")
        self._limits.update({profile: ProfileLimits(context_bytes=value) for profile, value in limits.items()})


    @property
    def profiles(self):
        return tuple(self._providers)

    def _seated(self, profile):
        """The registered profile behind a name. "hosted:MODEL" is the hosted seat with another model of
        the same provider, key and caps (hosted.HostedProvider.sibling), made when first asked for."""
        if profile in self._providers:
            return profile
        base, _, model = profile.partition(":") if type(profile) is str else ("", "", "")
        sibling = getattr(self._providers.get(base), "sibling", None)
        if not model or sibling is None:
            raise ValueError("unknown model profile")
        self._providers[profile] = sibling(model)
        if base in self._limits:
            self._limits[profile] = self._limits[base]
        return profile

    def connected(self, name):
        """The operator's connected APIs when they are what is registered under this name, else None."""
        provider = self._providers.get(name)
        return provider if hasattr(provider, "seat_for") else None

    def _directory(self, profile):
        """(the operator's connected APIs, the model asked of them) when that is what is registered
        under this name (connections.py), else None. It seats models itself, since APIs come and go."""
        base, _, model = profile.partition(":") if type(profile) is str else ("", "", "")
        provider = self.connected(base)
        return None if provider is None else (provider, model or None)

    def resolve(self, profile: str) -> ModelProvider:
        directory = self._directory(profile)
        if directory is not None:
            return directory[0].seat_for(directory[1])
        return self._providers[self._seated(profile)]

    def limits_for(self, profile: str) -> ProfileLimits:
        directory = self._directory(profile)
        if directory is not None:
            limits = self._limits.get(profile.partition(":")[0], ProfileLimits())
            # A model on the operator's own computer has a small window; its seat says what fits (connections.py).
            fit = getattr(directory[0], "limits_for", None)
            return limits if fit is None else fit(directory[1], limits)
        return self._limits.get(self._seated(profile), ProfileLimits())

    def settings_for(self, profile: str, *, prior_turns: int) -> Settings:
        """Build trusted runtime settings, not provider- or task-supplied limits."""
        limits = self.limits_for(profile)
        return Settings(profile=profile, context_units=limits.context_bytes, output_units=limits.output_bytes,
                        prior_turns=prior_turns)
