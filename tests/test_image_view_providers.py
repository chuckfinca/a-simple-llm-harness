"""The model reads an image it can only see through ``view_image``.

Integration test: real LLM calls, one per model in ``LH_VISION_MODELS``
(comma-separated litellm names). Pick models from different providers,
since what this guards is that images sent after tool results reach the
model on every provider. Run explicitly with:

    LH_VISION_MODELS=openrouter/anthropic/claude-haiku-5.5,openrouter/openai/gpt-6-luna \\
        uv run pytest tests/test_image_view_providers.py -m integration
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

from llm_harness.agent import run_agent_loop
from llm_harness.image_view import VIEW_IMAGE_TOOL_NAME, view_image_tool
from llm_harness.types import Message

load_dotenv()

pytestmark = pytest.mark.integration

HIDDEN_NUMBER = "7319"


def _vision_models() -> list[str]:
    names = os.environ.get("LH_VISION_MODELS", "")
    return [name.strip() for name in names.split(",") if name.strip()]


def _image_with_code(path: Path) -> None:
    """A large white page with the code written small in one corner, so
    reading it needs a zoomed crop rather than the whole-page view."""
    image = Image.new("RGB", (3000, 2000), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=28)
    draw.text((2700, 1900), HIDDEN_NUMBER, fill="black", font=font)
    image.save(path)


@pytest.mark.parametrize("model", _vision_models() or ["<unset>"])
def test_model_reads_code_through_view_image(model: str, tmp_path: Path) -> None:
    if model == "<unset>":
        pytest.skip("LH_VISION_MODELS not set")
    _image_with_code(tmp_path / "page.png")
    messages: list[Message] = [
        {
            "role": "user",
            "content": (
                "/workspace/page.png has a four-digit number written small "
                "near its bottom-right corner. Use the view_image tool (zoom "
                "in if you need to) and reply with only the number."
            ),
        }
    ]

    agent_run = run_agent_loop(
        model=model,
        messages=messages,
        tools=[],
        host_tools=[view_image_tool({"/workspace": tmp_path})],
        max_turns=6,
        max_tokens=4000,
    )
    list(agent_run)

    used = [call["name"] for call in agent_run.trace.tool_calls]
    assert VIEW_IMAGE_TOOL_NAME in used
    assert HIDDEN_NUMBER in (agent_run.trace.answer or "")
