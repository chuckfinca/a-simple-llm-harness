from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from llm_harness.sandbox import run_python as _docker_run_python
from llm_harness.types import SandboxFunc

MAX_OUTPUT_CHARS = 4000

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": "Execute Python code in a sandboxed container.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python source code to execute",
                    }
                },
                "required": ["code"],
            },
        },
    },
]


def execute_tool(
    name: str,
    arguments_json: str,
    *,
    workspace: Path | None = None,
    scratch_dir: Path | None = None,
    output_dir: Path | None = None,
    sandbox_fn: SandboxFunc | None = None,
) -> str:
    try:
        args: dict[str, Any] = json.loads(arguments_json) if arguments_json else {}
    except json.JSONDecodeError:
        return json.dumps({"error": f"Invalid JSON arguments: {arguments_json}"})

    if name == "run_python":
        fn = sandbox_fn or _docker_run_python
        mounts: dict[str, Path] = {}
        # Passed only when set, so sandbox functions written before
        # output_dir existed keep working.
        if output_dir is not None:
            mounts["output_dir"] = output_dir
        result = fn(
            args.get("code", ""), workspace=workspace, scratch_dir=scratch_dir, **mounts
        )
        result["stdout"] = _truncate(result["stdout"])
        result["stderr"] = _truncate(result["stderr"])
        return json.dumps(result)
    return json.dumps({"error": f"Unknown tool: {name}"})


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    omitted = len(text) - MAX_OUTPUT_CHARS
    return (
        text[:half] + f"\n\n... ({omitted} characters omitted) ...\n\n" + text[-half:]
    )
