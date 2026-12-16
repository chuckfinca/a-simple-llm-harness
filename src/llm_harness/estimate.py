"""Predict what an agent run will cost, without calling a model.

An agent loop resends its whole conversation every turn, so cost grows
with the square of the turn count: what one turn adds (its output, the
tool results, any images) is paid for again in every later turn. The
estimate walks the turns and gives two figures:

- ``cost_without_cache``: every input token at the full prompt rate, an
  upper bound.
- ``cost_with_cache``: each turn's input, except what the previous turn
  added, read from the prompt cache; the new part is written to it. A
  lower bound, reached only when the provider caches the whole prefix.

The plan's numbers (turns, output per turn, images) are assumptions; the
point is to make them explicit and price them at today's rates.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from llm_harness.pricing import ModelRates, price_tokens


@dataclass(frozen=True)
class AgentRunPlan:
    turns: int
    first_prompt_tokens: int
    """System prompt, task and tool definitions: the first request's text."""
    output_tokens_per_turn: int
    """Everything generated per turn, reasoning included."""
    tool_text_tokens_per_turn: int
    """Text the tool results add to the conversation per turn."""
    images: list[tuple[int, int]] = field(default_factory=list)
    """Width and height of each image the run adds, spread evenly over turns."""


@dataclass(frozen=True)
class CostEstimate:
    model_id: str
    prompt_tokens: int
    completion_tokens: int
    image_tokens: int
    cost_without_cache: float
    cost_with_cache: float


def estimate_agent_run(
    plan: AgentRunPlan,
    rates: ModelRates,
    image_tokens: Callable[[int, int], int],
) -> CostEstimate:
    added_images = _image_tokens_by_turn(plan, image_tokens)
    context = plan.first_prompt_tokens
    previous_context = 0
    prompt_total = completion_total = 0
    without_cache = with_cache = 0.0
    for turn in range(plan.turns):
        output = plan.output_tokens_per_turn
        without_cache += price_tokens(
            rates, prompt_tokens=context, completion_tokens=output
        )
        with_cache += price_tokens(
            rates,
            prompt_tokens=context,
            completion_tokens=output,
            cached_tokens=previous_context,
            cache_write_tokens=context - previous_context,
        )
        prompt_total += context
        completion_total += output
        previous_context = context
        context += output + plan.tool_text_tokens_per_turn + added_images[turn]
    return CostEstimate(
        model_id=rates.model_id,
        prompt_tokens=prompt_total,
        completion_tokens=completion_total,
        image_tokens=sum(added_images),
        cost_without_cache=without_cache,
        cost_with_cache=with_cache,
    )


def _image_tokens_by_turn(
    plan: AgentRunPlan, image_tokens: Callable[[int, int], int]
) -> list[int]:
    per_turn = [0] * plan.turns
    for index, (width, height) in enumerate(plan.images):
        per_turn[index * plan.turns // len(plan.images)] += image_tokens(width, height)
    return per_turn
