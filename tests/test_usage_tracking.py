"""Token and cost tracking, on litellm's own response objects.

``OPENROUTER_RECORDED`` reproduces the usage block of a real OpenRouter
response (openrouter/google/gemini-4-hydrogen, "Say hi", max_tokens 20,
2026-12-16): all 20 completion tokens were reasoning, and OpenRouter
reported $0.000204 = 36 x $1.5/M + 20 x $7.5/M. The other usage shapes
(Anthropic cache writes, image tokens) are built from litellm's schema,
not recorded.
"""

from __future__ import annotations

from typing import Any

import litellm
import pytest

from llm_harness.agent import run_agent_loop
from llm_harness.completion import extract_cost
from llm_harness.host_tools import HostTool
from llm_harness.pricing import (
    ModelRates,
    RateCard,
    TokenRates,
    price_tokens,
    price_trace,
)
from llm_harness.usage import extract_token_usage

OPENROUTER_RECORDED: dict[str, Any] = {
    "prompt_tokens": 36,
    "completion_tokens": 20,
    "total_tokens": 56,
    "completion_tokens_details": {"reasoning_tokens": 20, "image_tokens": 0},
    "prompt_tokens_details": {
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "audio_tokens": 0,
    },
    "cost": 0.000204,
}
HYDROGEN_RATES = ModelRates(
    "google/gemini-4-hydrogen",
    TokenRates(prompt=1.5e-6, completion=7.5e-6, cache_read=7.5e-8),
)


def _response(
    usage: dict[str, Any] | None,
    *,
    content: str | None = "ok",
    tool_calls: list[dict[str, Any]] | None = None,
    model: str = "google/gemini-4-hydrogen",
) -> litellm.ModelResponse:
    message: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    fields: dict[str, Any] = {
        "id": "resp",
        "model": model,
        "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
    }
    if usage is not None:
        fields["usage"] = usage
    return litellm.ModelResponse(**fields)


def _tool_call(call_id: str) -> dict[str, Any]:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "noop", "arguments": "{}"},
    }


class TestExtractTokenUsage:
    def test_recorded_openrouter_response(self) -> None:
        usage = extract_token_usage(_response(OPENROUTER_RECORDED))

        assert usage.prompt_tokens == 36
        assert usage.completion_tokens == 20
        assert usage.reasoning_tokens == 20
        assert usage.cached_tokens == 0
        assert usage.cache_write_tokens == 0
        assert usage.image_tokens is None

    def test_cache_write_from_anthropic_usage_field(self) -> None:
        usage = extract_token_usage(
            _response(
                {
                    "prompt_tokens": 5000,
                    "completion_tokens": 10,
                    "total_tokens": 5010,
                    "cache_creation_input_tokens": 4000,
                    "prompt_tokens_details": {"cached_tokens": 0},
                }
            )
        )
        assert usage.cache_write_tokens == 4000

    def test_image_tokens_when_reported(self) -> None:
        usage = extract_token_usage(
            _response(
                {
                    "prompt_tokens": 1800,
                    "completion_tokens": 5,
                    "total_tokens": 1805,
                    "prompt_tokens_details": {"image_tokens": 1548, "cached_tokens": 0},
                }
            )
        )
        assert usage.image_tokens == 1548
        assert usage.prompt_tokens == 1800

    def test_no_usage_is_all_none(self) -> None:
        usage = extract_token_usage(_response(None))
        assert usage.prompt_tokens is None
        assert usage.reasoning_tokens is None


class TestCost:
    def test_provider_reported_cost_is_read_from_usage(self) -> None:
        assert extract_cost(_response(OPENROUTER_RECORDED)) == pytest.approx(0.000204)

    def test_rates_reproduce_the_recorded_bill(self) -> None:
        computed = price_tokens(HYDROGEN_RATES, prompt_tokens=36, completion_tokens=20)
        assert computed == pytest.approx(0.000204)

    def test_cached_and_written_tokens_are_priced_separately(self) -> None:
        rates = ModelRates(
            "m",
            TokenRates(prompt=4e-6, completion=2e-5, cache_read=2e-7, cache_write=5e-6),
        )
        cost = price_tokens(
            rates,
            prompt_tokens=10_000,
            completion_tokens=1_000,
            cached_tokens=6_000,
            cache_write_tokens=3_000,
        )
        expected = 1_000 * 4e-6 + 6_000 * 2e-7 + 3_000 * 5e-6 + 1_000 * 2e-5
        assert cost == pytest.approx(expected)


class TestAgentLoopTotals:
    def _run(self, responses: list[litellm.ModelResponse]) -> Any:
        replies = iter(responses)
        agent_run = run_agent_loop(
            model="openrouter/google/gemini-4-hydrogen",
            messages=[{"role": "user", "content": "go"}],
            tools=[],
            completion=lambda **_: next(replies),
            host_tools=[
                HostTool("noop", "does nothing", {"type": "object"}, lambda _: "done")
            ],
        )
        list(agent_run)
        return agent_run.trace

    def test_tool_only_turns_are_counted(self) -> None:
        tool_turn_usage = {
            "prompt_tokens": 1000,
            "completion_tokens": 300,
            "total_tokens": 1300,
            "completion_tokens_details": {"reasoning_tokens": 250},
            "prompt_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 900},
            "cost": 0.004,
        }
        second_tool_turn = {
            **tool_turn_usage,
            "prompt_tokens": 1500,
            "prompt_tokens_details": {"cached_tokens": 900, "cache_write_tokens": 500},
            "cost": 0.003,
        }
        trace = self._run(
            [
                _response(tool_turn_usage, content=None, tool_calls=[_tool_call("a")]),
                _response(second_tool_turn, content=None, tool_calls=[_tool_call("b")]),
                _response(OPENROUTER_RECORDED, content="answer"),
            ]
        )

        assert len(trace.turns) == 3
        assert trace.prompt_tokens == 1000 + 1500 + 36
        assert trace.completion_tokens == 300 + 300 + 20
        assert trace.reasoning_tokens == 250 + 250 + 20
        assert trace.cached_tokens == 900
        assert trace.cache_write_tokens == 900 + 500
        assert trace.cost == pytest.approx(0.004 + 0.003 + 0.000204)

    def test_price_trace_matches_rates_turn_by_turn(self) -> None:
        trace = self._run(
            [
                _response(
                    OPENROUTER_RECORDED, content=None, tool_calls=[_tool_call("a")]
                ),
                _response(OPENROUTER_RECORDED, content="answer"),
            ]
        )
        card = RateCard("2026-12-16", "test", {HYDROGEN_RATES.model_id: HYDROGEN_RATES})

        assert price_trace(trace, card) == pytest.approx(2 * 0.000204)
        assert trace.cost == pytest.approx(2 * 0.000204)

    def test_turn_without_usage_counts_zero_tokens_and_unknown_cost(self) -> None:
        trace = self._run([_response(None, content="answer", model="unknown/x")])
        assert trace.prompt_tokens == 0
        assert trace.turns[0].cost is None
