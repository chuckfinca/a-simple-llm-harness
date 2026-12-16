from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from llm_harness.estimate import AgentRunPlan, estimate_agent_run
from llm_harness.image_tokens import (
    claude_image_tokens,
    gemini_image_tokens,
    image_tokens_for_model,
    openai_patch_image_tokens,
)
from llm_harness.pricing import (
    ModelRates,
    RateCard,
    TokenRates,
    fetch_openrouter_rate_card,
    rate_card_from_openrouter,
)

# Two entries in the shape of OpenRouter's GET /api/v1/models (2026-12-16).
MODELS_PAYLOAD: dict[str, Any] = {
    "data": [
        {
            "id": "openai/gpt-6.3-astra",
            "architecture": {"input_modalities": ["file", "image", "text", "audio"]},
            "pricing": {
                "prompt": "0.000008",
                "completion": "0.00004",
                "input_cache_read": "0.0000004",
                "input_cache_write": "0.00001",
                "overrides": [
                    {
                        "min_prompt_tokens": 272000,
                        "prompt": "0.000016",
                        "completion": "0.00006",
                        "input_cache_read": "0.0000008",
                        "input_cache_write": "0.00002",
                    }
                ],
            },
        },
        {
            "id": "openrouter/auto",
            "architecture": {"input_modalities": ["text"]},
            "pricing": {"prompt": "-1", "completion": "-1"},
        },
    ]
}


class TestRateCard:
    def test_parses_rates_tiers_and_modalities(self) -> None:
        card = rate_card_from_openrouter(MODELS_PAYLOAD, fetched_at="2026-12-16")

        rates = card.rates_for("openrouter/openai/gpt-6.3-astra")
        assert rates.base == TokenRates(8e-6, 4e-5, 4e-7, 1e-5)
        assert rates.for_prompt_size(100_000).prompt == 8e-6
        assert rates.for_prompt_size(300_000).prompt == 1.6e-5
        assert "image" in rates.input_modalities

    def test_models_without_a_fixed_price_are_left_out(self) -> None:
        card = rate_card_from_openrouter(MODELS_PAYLOAD, fetched_at="2026-12-16")
        with pytest.raises(KeyError):
            card.rates_for("openrouter/auto")

    def test_round_trips_through_a_file(self, tmp_path: Path) -> None:
        card = rate_card_from_openrouter(MODELS_PAYLOAD, fetched_at="2026-12-16")
        card.save(tmp_path / "rates.json")

        loaded = RateCard.load(tmp_path / "rates.json")

        assert loaded == card

    def test_fetch_records_when(self) -> None:
        card = fetch_openrouter_rate_card(get_json=lambda url: MODELS_PAYLOAD)
        assert card.fetched_at.startswith("20")
        assert card.source.endswith("/api/v1/models")


class TestImageTokens:
    def test_claude_counts_28px_patches(self) -> None:
        assert claude_image_tokens(1109, 1568) == 40 * 56

    def test_claude_shrinks_to_the_token_cap(self) -> None:
        assert claude_image_tokens(2481, 3508) <= 4784
        assert claude_image_tokens(2481, 3508) > 4500

    def test_claude_older_tier(self) -> None:
        tokens = claude_image_tokens(2481, 3508, max_long_edge=1568, max_tokens=1568)
        assert tokens <= 1568

    def test_openai_patches_under_budget(self) -> None:
        # 35 x 49 patches of 32 px, times 1.2.
        assert openai_patch_image_tokens(1109, 1568) == 2058

    def test_openai_over_budget_is_shrunk(self) -> None:
        tokens = openai_patch_image_tokens(2481, 3508)
        assert 2500 * 1.2 * 0.95 < tokens <= 2500 * 1.2

    def test_gemini_tiles(self) -> None:
        assert gemini_image_tokens(300, 200) == 258
        assert gemini_image_tokens(1109, 1568) == 2 * 3 * 258

    def test_formula_chosen_by_vendor(self) -> None:
        assert (
            image_tokens_for_model("openrouter/google/gemini-4-carbon", 300, 300) == 258
        )
        with pytest.raises(ValueError):
            image_tokens_for_model("openrouter/meta/llama", 300, 300)


class TestEstimate:
    RATES = ModelRates("m", TokenRates(prompt=1e-6, completion=1e-5, cache_read=1e-7))

    def test_single_turn_is_one_request(self) -> None:
        plan = AgentRunPlan(
            turns=1,
            first_prompt_tokens=1000,
            output_tokens_per_turn=100,
            tool_text_tokens_per_turn=0,
        )

        estimate = estimate_agent_run(plan, self.RATES, lambda w, h: 0)

        assert estimate.prompt_tokens == 1000
        assert estimate.cost_without_cache == pytest.approx(1000e-6 + 100e-5)
        assert estimate.cost_with_cache == pytest.approx(estimate.cost_without_cache)

    def test_context_grows_by_what_each_turn_adds(self) -> None:
        plan = AgentRunPlan(
            turns=3,
            first_prompt_tokens=1000,
            output_tokens_per_turn=100,
            tool_text_tokens_per_turn=50,
            images=[(10, 10), (10, 10), (10, 10)],
        )

        estimate = estimate_agent_run(plan, self.RATES, lambda w, h: 500)

        # Turn inputs: 1000, 1000+650, 1650+650.
        assert estimate.prompt_tokens == 1000 + 1650 + 2300
        assert estimate.image_tokens == 1500
        assert estimate.completion_tokens == 300
        uncached = (1000 + 1650 + 2300) * 1e-6 + 300 * 1e-5
        assert estimate.cost_without_cache == pytest.approx(uncached)
        cached = (1000 + 650 + 650) * 1e-6 + (1000 + 1650) * 1e-7 + 300 * 1e-5
        assert estimate.cost_with_cache == pytest.approx(cached)
