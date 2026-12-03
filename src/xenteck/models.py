"""Model contracts have no dependency on an inference vendor."""
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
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


@dataclass(frozen=True)
class Settings:
    profile: str = "fixture"
    context_units: int = 8_000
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
    def __init__(self, providers: Mapping[str, ModelProvider]):
        self._providers = dict(providers)

    @property
    def profiles(self):
        return tuple(self._providers)

    def resolve(self, profile: str) -> ModelProvider:
        if profile not in self._providers:
            raise ValueError("unknown model profile")
        return self._providers[profile]
