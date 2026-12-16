"""How many input tokens an image costs, per provider, from its size.

These are the providers' published formulas, used to estimate cost before
a run. They are not measured here: a provider's ``prompt_tokens`` after a
real call is the authority, and an estimate should be checked against it
once a run exists. Sources, as read on 2026-12-16:

- Claude 4.7 and later ("high-resolution tier"): Anthropic's vision
  documentation, as bundled with Claude Code's Claude API reference
  (vision-coordinates.md). An image costs ceil(w/28) * ceil(h/28)
  tokens; it is first shrunk, keeping its aspect, to fit both a
  2576-pixel long edge and 4784 tokens. Older Claude models use a
  1568-pixel edge and 1568 tokens.
- OpenAI patch-based models (GPT-5.2 and later, GPT-6):
  https://developers.openai.com/api/docs/guides/images-vision. Patches
  are ceil(w/32) * ceil(h/32); over the detail level's patch budget the
  image is shrunk by sqrt(32^2 * budget / (w * h)) and counted again;
  tokens are patches times a model multiplier (1.2 for GPT-5.2 to
  GPT-6), rounded up. For gpt-6-astra, detail "high" allows 2500
  patches. GPT-6.3 is not listed on that page; it is assumed to match
  gpt-6-astra.
- Gemini: https://aistudio.google.com/docs/tokens (formerly
  ai.google.dev/gemini-api/docs/tokens). An image at most 384 pixels on
  both sides is 258 tokens; larger images are "tiled into 768x768 pixel
  tiles, each counting as 258 tokens". The page doesn't say how the
  tiles are laid out, so ceil(w/768) * ceil(h/768) tiles is an
  assumption, and it says nothing about Gemini 4's media_resolution
  settings.
"""

from __future__ import annotations

import math


def claude_image_tokens(
    width: int, height: int, *, max_long_edge: int = 2576, max_tokens: int = 4784
) -> int:
    scale = min(1.0, max_long_edge / max(width, height))
    w, h = width * scale, height * scale
    while math.ceil(w / 28) * math.ceil(h / 28) > max_tokens:
        shrink = min(math.sqrt(max_tokens * 28 * 28 / (w * h)), 0.99)
        w, h = w * shrink, h * shrink
    return math.ceil(w / 28) * math.ceil(h / 28)


def openai_patch_image_tokens(
    width: int,
    height: int,
    *,
    patch_budget: int = 2500,
    max_dimension: int | None = None,
    multiplier: float = 1.2,
) -> int:
    w, h = float(width), float(height)
    if max_dimension is not None and max(w, h) > max_dimension:
        w, h = w * max_dimension / max(w, h), h * max_dimension / max(w, h)
    while _patches(w, h) > patch_budget:
        shrink = min(math.sqrt(32 * 32 * patch_budget / (w * h)), 0.99)
        w, h = w * shrink, h * shrink
    return math.ceil(_patches(w, h) * multiplier)


def _patches(width: float, height: float) -> int:
    return math.ceil(width / 32) * math.ceil(height / 32)


def gemini_image_tokens(width: int, height: int) -> int:
    if width <= 384 and height <= 384:
        return 258
    return math.ceil(width / 768) * math.ceil(height / 768) * 258


def image_tokens_for_model(model: str, width: int, height: int) -> int:
    """Pick the formula by the model's vendor (OpenRouter or litellm id)."""
    name = model.removeprefix("openrouter/")
    if name.startswith("anthropic/") or "claude" in name:
        return claude_image_tokens(width, height)
    if name.startswith(("openai/", "gpt-")):
        return openai_patch_image_tokens(width, height)
    if name.startswith("google/") or "gemini" in name:
        return gemini_image_tokens(width, height)
    raise ValueError(f"No image token formula for {model}")
