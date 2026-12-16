"""Token counts from a litellm response, in one place.

What the counts mean (OpenAI's convention, which litellm and OpenRouter
normalise every provider to):

- ``prompt_tokens`` is everything sent: text, images and tool results.
  Image tokens are inside it; ``image_tokens`` breaks them out only when
  the provider reports them, which most don't.
- ``cached_tokens`` and ``cache_write_tokens`` are the parts of
  ``prompt_tokens`` read from and written to the prompt cache.
- ``completion_tokens`` is everything generated, *including* hidden
  reasoning; ``reasoning_tokens`` is the reasoning part of it.

Every field is ``None`` when the provider didn't report it, distinct
from an explicit 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cached_tokens: int | None = None
    cache_write_tokens: int | None = None
    reasoning_tokens: int | None = None
    image_tokens: int | None = None


def extract_token_usage(response: Any) -> TokenUsage:
    usage = getattr(response, "usage", None)
    if not usage:
        return TokenUsage()
    prompt_details = getattr(usage, "prompt_tokens_details", None)
    completion_details = getattr(usage, "completion_tokens_details", None)
    return TokenUsage(
        prompt_tokens=getattr(usage, "prompt_tokens", None),
        completion_tokens=getattr(usage, "completion_tokens", None),
        cached_tokens=_field(prompt_details, "cached_tokens"),
        cache_write_tokens=_cache_write_tokens(usage, prompt_details),
        reasoning_tokens=_field(completion_details, "reasoning_tokens"),
        image_tokens=_field(prompt_details, "image_tokens"),
    )


def _cache_write_tokens(usage: Any, prompt_details: Any) -> int | None:
    # Three spellings of the same count: litellm's normalised field, the
    # name OpenRouter sends, and Anthropic's own usage field. The largest
    # wins because litellm can fill its own field with a default 0 while
    # the provider's field holds the real count.
    reported = [
        value
        for value in (
            _field(prompt_details, "cache_creation_tokens"),
            _field(prompt_details, "cache_write_tokens"),
            _field(usage, "cache_creation_input_tokens"),
        )
        if value is not None
    ]
    return max(reported) if reported else None


def _field(container: Any, name: str) -> int | None:
    if container is None:
        return None
    value = getattr(container, name, None)
    if value is None and isinstance(container, dict):
        value = container.get(name)
    return value if isinstance(value, int) else None
