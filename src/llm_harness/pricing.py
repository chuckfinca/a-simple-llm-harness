"""Price token counts at published rates, independently of the provider's bill.

A provider's reported cost (``Turn.cost``) is what was charged; this
module computes what the token counts *should* cost at the rates
OpenRouter publishes (``GET /api/v1/models``, free, no key). Comparing
the two checks the bill, and the same rates price a planned run before
anything is spent (``llm_harness.estimate``).

Rates are USD per token. A rate card records when it was fetched, since
prices change.

How a request is priced (OpenRouter's normalised usage, see
``llm_harness.usage``)::

    uncached = prompt_tokens - cached_tokens - cache_write_tokens
    cost = uncached * prompt
         + cached_tokens * cache_read       (prompt rate if none listed)
         + cache_write_tokens * cache_write (prompt rate if none listed)
         + completion_tokens * completion   (reasoning is inside completion)

Image tokens are inside ``prompt_tokens`` and priced at the prompt rate.
A model's long-context tier (OpenRouter's ``overrides`` with
``min_prompt_tokens``) replaces its rates for a request at least that
long.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from llm_harness.telemetry import Trace

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
_LITELLM_PREFIX = "openrouter/"


@dataclass(frozen=True)
class TokenRates:
    prompt: float
    completion: float
    cache_read: float | None = None
    cache_write: float | None = None


@dataclass(frozen=True)
class LongContextTier:
    min_prompt_tokens: int
    rates: TokenRates


@dataclass(frozen=True)
class ModelRates:
    model_id: str
    base: TokenRates
    long_context: list[LongContextTier] = field(default_factory=list)
    input_modalities: list[str] = field(default_factory=list)

    def for_prompt_size(self, prompt_tokens: int) -> TokenRates:
        applicable = [
            tier
            for tier in self.long_context
            if prompt_tokens >= tier.min_prompt_tokens
        ]
        if not applicable:
            return self.base
        return max(applicable, key=lambda tier: tier.min_prompt_tokens).rates


@dataclass(frozen=True)
class RateCard:
    fetched_at: str
    source: str
    models: dict[str, ModelRates]

    def rates_for(self, model: str) -> ModelRates:
        """Rates for an OpenRouter id, with or without litellm's prefix."""
        model_id = model.removeprefix(_LITELLM_PREFIX)
        if model_id not in self.models:
            raise KeyError(f"{model_id} is not on the rate card ({self.source})")
        return self.models[model_id]

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(asdict(self), indent=1) + "\n")

    @classmethod
    def load(cls, path: Path) -> RateCard:
        data = json.loads(path.read_text())
        models = {
            model_id: _model_rates_from_dict(entry)
            for model_id, entry in data["models"].items()
        }
        return cls(data["fetched_at"], data["source"], models)


def price_tokens(
    rates: ModelRates,
    *,
    prompt_tokens: int,
    completion_tokens: int,
    cached_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    tier = rates.for_prompt_size(prompt_tokens)
    uncached = max(prompt_tokens - cached_tokens - cache_write_tokens, 0)
    return (
        uncached * tier.prompt
        + cached_tokens * _or_prompt(tier.cache_read, tier)
        + cache_write_tokens * _or_prompt(tier.cache_write, tier)
        + completion_tokens * tier.completion
    )


def price_trace(trace: Trace, card: RateCard) -> float:
    """What the trace's turns cost at the card's rates, turn by turn."""
    rates = card.rates_for(trace.model)
    return sum(
        price_tokens(
            rates,
            prompt_tokens=turn.prompt_tokens,
            completion_tokens=turn.completion_tokens,
            cached_tokens=turn.cached_tokens,
            cache_write_tokens=turn.cache_write_tokens,
        )
        for turn in trace.turns
    )


def _or_prompt(rate: float | None, tier: TokenRates) -> float:
    return tier.prompt if rate is None else rate


def rate_card_from_openrouter(
    payload: dict[str, Any], *, fetched_at: str, source: str = OPENROUTER_MODELS_URL
) -> RateCard:
    """Build a rate card from the JSON body of OpenRouter's models list."""
    models: dict[str, ModelRates] = {}
    for entry in payload["data"]:
        pricing = entry.get("pricing") or {}
        try:
            base = _token_rates(pricing)
        except (KeyError, ValueError):
            continue
        models[entry["id"]] = ModelRates(
            model_id=entry["id"],
            base=base,
            long_context=[
                LongContextTier(
                    int(tier["min_prompt_tokens"]), _token_rates(tier, base)
                )
                for tier in pricing.get("overrides") or []
                if "min_prompt_tokens" in tier
            ],
            input_modalities=list(
                (entry.get("architecture") or {}).get("input_modalities") or []
            ),
        )
    return RateCard(fetched_at, source, models)


def fetch_openrouter_rate_card(
    get_json: Callable[[str], dict[str, Any]] | None = None,
) -> RateCard:
    """Fetch today's rates. Free and unauthenticated; no model is called."""
    payload = (get_json or _http_get_json)(OPENROUTER_MODELS_URL)
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
    return rate_card_from_openrouter(payload, fetched_at=fetched_at)


def _http_get_json(url: str) -> dict[str, Any]:
    with urllib.request.urlopen(url, timeout=30) as response:  # noqa: S310 - fixed https URL
        result: dict[str, Any] = json.load(response)
        return result


def _token_rates(
    pricing: dict[str, Any], fallback: TokenRates | None = None
) -> TokenRates:
    def rate(name: str, inherited: float | None) -> float | None:
        value = pricing.get(name)
        if value is None or value == "":
            return inherited
        return float(value)

    prompt = rate("prompt", fallback.prompt if fallback else None)
    completion = rate("completion", fallback.completion if fallback else None)
    if prompt is None or completion is None or prompt < 0 or completion < 0:
        # OpenRouter lists router models with price -1 ("varies").
        raise ValueError("no fixed prompt/completion price")
    return TokenRates(
        prompt=prompt,
        completion=completion,
        cache_read=rate("input_cache_read", fallback.cache_read if fallback else None),
        cache_write=rate(
            "input_cache_write", fallback.cache_write if fallback else None
        ),
    )


def _model_rates_from_dict(entry: dict[str, Any]) -> ModelRates:
    return ModelRates(
        model_id=entry["model_id"],
        base=TokenRates(**entry["base"]),
        long_context=[
            LongContextTier(tier["min_prompt_tokens"], TokenRates(**tier["rates"]))
            for tier in entry["long_context"]
        ],
        input_modalities=entry["input_modalities"],
    )
