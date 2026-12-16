from __future__ import annotations

from collections.abc import Generator, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from llm_harness.types import AgentEvent


@dataclass
class Turn:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    latency_s: float = 0.0
    cost: float | None = None
    finish_reason: str = ""
    response_model: str = ""
    # Parts of prompt_tokens / completion_tokens, not additions to them
    # (see llm_harness.usage).
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    image_tokens: int = 0


@dataclass
class Trace:
    model: str
    messages: list[Any] = field(default_factory=list)
    tools: list[dict[str, Any]] = field(default_factory=list)
    completion_kwargs: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    answer: str | None = None
    error: str | None = None
    wall_time_s: float = 0.0
    scratch_files: dict[str, str] = field(default_factory=dict)
    message_offset: int = 0

    @property
    def prompt_tokens(self) -> int:
        return sum(t.prompt_tokens for t in self.turns)

    @property
    def completion_tokens(self) -> int:
        return sum(t.completion_tokens for t in self.turns)

    @property
    def cached_tokens(self) -> int:
        return sum(t.cached_tokens for t in self.turns)

    @property
    def cache_write_tokens(self) -> int:
        return sum(t.cache_write_tokens for t in self.turns)

    @property
    def reasoning_tokens(self) -> int:
        return sum(t.reasoning_tokens for t in self.turns)

    @property
    def image_tokens(self) -> int:
        return sum(t.image_tokens for t in self.turns)

    @property
    def latency_s(self) -> float:
        return round(sum(t.latency_s for t in self.turns), 2)

    @property
    def cost(self) -> float | None:
        costs = [t.cost for t in self.turns if t.cost is not None]
        return sum(costs) if costs else None


class AgentRun:
    def __init__(self, events: Generator[AgentEvent, None, None], trace: Trace) -> None:
        self._events = events
        self.trace = trace

    def __iter__(self) -> Iterator[AgentEvent]:
        return self._events
