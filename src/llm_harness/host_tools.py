"""Tools that run on the host, registered by the caller.

``run_python`` runs the model's code in the sandbox. A host tool is
code the *caller* trusts (compile a document, query a service, show an
image) exposed to the model under its own name. Pass them to
``run_agent_loop(host_tools=[...])``.

A host tool may return images. Not every provider accepts images
inside a tool result (OpenAI's chat format allows only text there), so
the loop answers the tool call with text and sends the images in a user
message right after the tool results. That works on every provider
that accepts images at all.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from llm_harness.types import ContentBlock, Message, ToolDef


@dataclass(frozen=True)
class ImageAttachment:
    data: bytes
    media_type: str
    caption: str = ""

    def data_url(self) -> str:
        encoded = base64.b64encode(self.data).decode("ascii")
        return f"data:{self.media_type};base64,{encoded}"


@dataclass(frozen=True)
class ToolResult:
    text: str
    images: list[ImageAttachment] = field(default_factory=list)


ToolHandler = Callable[[dict[str, Any]], "str | ToolResult"]


@dataclass(frozen=True)
class HostTool:
    """A tool definition plus the host function that answers it.

    ``parameters`` is a JSON Schema object. ``handler`` receives the
    parsed arguments; an exception it raises is reported to the model
    as an error instead of ending the run.
    """

    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler

    def definition(self) -> ToolDef:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def call_host_tool(tool: HostTool, arguments_json: str) -> ToolResult:
    try:
        args = json.loads(arguments_json) if arguments_json else {}
    except json.JSONDecodeError:
        return ToolResult(text=f"Error: invalid JSON arguments: {arguments_json}")
    if not isinstance(args, dict):
        return ToolResult(
            text=f"Error: arguments must be a JSON object: {arguments_json}"
        )
    try:
        output = tool.handler(args)
    except Exception as error:
        return ToolResult(text=f"Error in {tool.name}: {type(error).__name__}: {error}")
    return output if isinstance(output, ToolResult) else ToolResult(text=output)


def text_for_tool_message(result: ToolResult) -> str:
    if not result.images:
        return result.text
    count = len(result.images)
    noun = "image" if count == 1 else "images"
    return f"{result.text}\n[{count} {noun} attached in the next user message]"


def images_message(results: Sequence[tuple[str, ToolResult]]) -> Message | None:
    """One user message carrying the images from a turn's tool calls.

    ``results`` pairs each tool call id with its result. Returns
    ``None`` when no result carried an image.
    """
    blocks: list[ContentBlock] = []
    for call_id, result in results:
        for image in result.images:
            label = f"Image from tool call {call_id}"
            if image.caption:
                label += f": {image.caption}"
            blocks.append({"type": "text", "text": label})
            blocks.append({"type": "image_url", "image_url": {"url": image.data_url()}})
    if not blocks:
        return None
    return {"role": "user", "content": blocks}
