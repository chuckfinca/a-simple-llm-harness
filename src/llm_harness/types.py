from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NotRequired, Protocol, TypedDict


class ToolCallFunction(TypedDict):
    name: str
    arguments: str


class ToolCallDict(TypedDict):
    id: str
    type: str
    function: ToolCallFunction


class TextContentBlock(TypedDict):
    type: Literal["text"]
    text: str


class ImageURL(TypedDict):
    url: str


class ImageURLContentBlock(TypedDict):
    type: Literal["image_url"]
    image_url: ImageURL


# OpenAI-style multimodal content: a plain string for text-only
# messages, or a block list when a message carries images.
ContentBlock = TextContentBlock | ImageURLContentBlock


class _MessageRequired(TypedDict):
    role: str
    content: str | list[ContentBlock] | None


class Message(_MessageRequired, total=False):
    tool_calls: list[ToolCallDict]
    tool_call_id: str


ToolDef = dict[str, Any]


class CompletionFunc(Protocol):
    def __call__(
        self,
        *,
        model: str,
        messages: list[Message],
        tools: list[ToolDef],
        **kwargs: Any,
    ) -> Any: ...


class SandboxResult(TypedDict):
    stdout: str
    stderr: str
    exit_code: int
    timed_out: bool
    # Images the code passed to show(), as (file name, PNG bytes), in the
    # order shown. Absent from sandboxes that can't show images.
    shown: NotRequired[list[tuple[str, bytes]]]


class SandboxFunc(Protocol):
    def __call__(
        self,
        code: str,
        *,
        workspace: Path | None = None,
        scratch_dir: Path | None = None,
        output_dir: Path | None = None,
    ) -> SandboxResult: ...


@dataclass
class ToolCallEvent:
    name: str
    arguments: str


@dataclass
class ToolResultEvent:
    name: str
    result: str


@dataclass
class TextDeltaEvent:
    content: str


@dataclass
class ResponseEvent:
    content: str | None
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int
    latency_s: float
    cost: float | None


AgentEvent = ToolCallEvent | ToolResultEvent | TextDeltaEvent | ResponseEvent
