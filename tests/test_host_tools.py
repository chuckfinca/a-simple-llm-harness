from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from llm_harness.agent import run_agent_loop
from llm_harness.host_tools import (
    HostTool,
    ImageAttachment,
    ToolResult,
    call_host_tool,
    images_message,
)
from llm_harness.tools import TOOL_DEFINITIONS
from llm_harness.types import Message, SandboxResult

_PIXEL = ImageAttachment(b"\x89PNG fake", "image/png", "a pixel")


def _tool(name: str, output: str | ToolResult) -> HostTool:
    return HostTool(
        name=name,
        description=f"The {name} tool",
        parameters={"type": "object", "properties": {}},
        handler=lambda args: output,
    )


def _call(call_id: str, name: str, arguments: str = "{}") -> dict[str, Any]:
    return {"id": call_id, "function": {"name": name, "arguments": arguments}}


def _run(
    responses: list[Any], host_tools: list[HostTool], **kwargs: Any
) -> tuple[list[Message], list[Any], dict[str, Any]]:
    response_iter = iter(responses)
    seen: dict[str, Any] = {}

    def fake_completion(**completion_kwargs: Any) -> Any:
        seen.update(completion_kwargs)
        return next(response_iter)

    messages: list[Message] = [{"role": "user", "content": "go"}]
    agent_run = run_agent_loop(
        model="test-model",
        messages=messages,
        tools=TOOL_DEFINITIONS,
        completion=fake_completion,
        host_tools=host_tools,
        **kwargs,
    )
    events = list(agent_run)
    return messages, events, seen


class TestHostToolsInTheLoop:
    def test_host_tool_definitions_are_offered(self, make_response: Any) -> None:
        _, _, seen = _run([make_response(content="done")], [_tool("engrave", "ok")])

        names = [tool["function"]["name"] for tool in seen["tools"]]
        assert names == ["run_python", "engrave"]

    def test_text_result_becomes_tool_message(self, make_response: Any) -> None:
        messages, _, _ = _run(
            [
                make_response(tool_calls=[_call("c1", "engrave")]),
                make_response(content="done"),
            ],
            [_tool("engrave", "compiled cleanly")],
        )

        assert messages[2] == {
            "role": "tool",
            "tool_call_id": "c1",
            "content": "compiled cleanly",
        }
        assert messages[3]["role"] == "assistant"

    def test_images_follow_all_tool_messages(self, make_response: Any) -> None:
        image_result = ToolResult(text="here", images=[_PIXEL])
        messages, _, _ = _run(
            [
                make_response(tool_calls=[_call("c1", "look"), _call("c2", "engrave")]),
                make_response(content="done"),
            ],
            [_tool("look", image_result), _tool("engrave", "ok")],
        )

        roles = [message["role"] for message in messages]
        assert roles == ["user", "assistant", "tool", "tool", "user", "assistant"]
        assert "1 image attached" in str(messages[2]["content"])
        image_blocks = messages[4]["content"]
        assert isinstance(image_blocks, list)
        assert image_blocks[0] == {
            "type": "text",
            "text": "Image from tool call c1: a pixel",
        }
        assert image_blocks[1]["type"] == "image_url"

    def test_trace_records_image_count(self, make_response: Any) -> None:
        response_iter = iter(
            [
                make_response(tool_calls=[_call("c1", "look")]),
                make_response(content="done"),
            ]
        )
        agent_run = run_agent_loop(
            model="test-model",
            messages=[{"role": "user", "content": "go"}],
            tools=[],
            completion=lambda **_: next(response_iter),
            host_tools=[_tool("look", ToolResult("here", [_PIXEL, _PIXEL]))],
        )
        list(agent_run)

        assert agent_run.trace.tool_calls[0]["image_count"] == 2
        tool_names = [tool["function"]["name"] for tool in agent_run.trace.tools]
        assert tool_names == ["look"]

    def test_duplicate_tool_name_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="run_python"):
            run_agent_loop(
                model="m",
                messages=[],
                tools=TOOL_DEFINITIONS,
                host_tools=[_tool("run_python", "x")],
            )

    def test_output_dir_reaches_the_sandbox(
        self, make_response: Any, tmp_path: Path
    ) -> None:
        received: dict[str, Any] = {}

        def fake_sandbox(
            code: str,
            *,
            workspace: Path | None = None,
            scratch_dir: Path | None = None,
            output_dir: Path | None = None,
        ) -> SandboxResult:
            received["output_dir"] = output_dir
            return {"stdout": "", "stderr": "", "exit_code": 0, "timed_out": False}

        _run(
            [
                make_response(tool_calls=[_call("c1", "run_python", '{"code": "1"}')]),
                make_response(content="done"),
            ],
            [],
            output_dir=tmp_path,
            sandbox_fn=fake_sandbox,
        )

        assert received["output_dir"] == tmp_path

    def test_sandbox_without_output_dir_parameter_still_works(
        self, make_response: Any
    ) -> None:
        def legacy_sandbox(
            code: str,
            *,
            workspace: Path | None = None,
            scratch_dir: Path | None = None,
        ) -> SandboxResult:
            return {"stdout": "hi", "stderr": "", "exit_code": 0, "timed_out": False}

        messages, _, _ = _run(
            [
                make_response(tool_calls=[_call("c1", "run_python", '{"code": "1"}')]),
                make_response(content="done"),
            ],
            [],
            sandbox_fn=legacy_sandbox,
        )

        assert json.loads(str(messages[2]["content"]))["stdout"] == "hi"


class TestCallHostTool:
    def test_handler_receives_parsed_arguments(self) -> None:
        tool = HostTool(
            name="echo",
            description="",
            parameters={},
            handler=lambda args: f"got {args['word']}",
        )
        assert call_host_tool(tool, '{"word": "hi"}').text == "got hi"

    def test_handler_exception_becomes_error_text(self) -> None:
        def explode(args: dict[str, Any]) -> str:
            raise RuntimeError("boom")

        tool = HostTool(name="x", description="", parameters={}, handler=explode)
        assert call_host_tool(tool, "{}").text == "Error in x: RuntimeError: boom"

    @pytest.mark.parametrize("arguments", ["not json", "[1, 2]"])
    def test_bad_arguments_are_reported(self, arguments: str) -> None:
        result = call_host_tool(_tool("x", "never"), arguments)
        assert result.text.startswith("Error:")

    def test_empty_arguments_mean_no_arguments(self) -> None:
        assert call_host_tool(_tool("x", "fine"), "").text == "fine"


def test_images_message_is_none_without_images() -> None:
    assert images_message([("c1", ToolResult("text only"))]) is None
