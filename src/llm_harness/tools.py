from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

from llm_harness.host_tools import ImageAttachment, ToolResult
from llm_harness.sandbox import run_python as _docker_run_python
from llm_harness.sandbox_spec import DEFAULT_SANDBOX, PYTHON_VERSION, SandboxSpec
from llm_harness.types import SandboxFunc

MAX_OUTPUT_CHARS = 4000
# Images show() sends back per run, and their longest side: like
# view_image's largest view, big enough to read, small enough to afford.
MAX_SHOWN_PER_RUN = 4
MAX_SHOWN_SIZE = 2048


def run_python_definition(spec: SandboxSpec = DEFAULT_SANDBOX) -> dict[str, Any]:
    """The run_python tool as the model sees it, describing what ``spec`` has."""
    showable = "a PIL image, numpy array, matplotlib figure or file path"
    if not spec.has("matplotlib"):
        showable = "a PIL image, numpy array or file path"
    description = (
        f"Run Python {PYTHON_VERSION} in an offline sandbox (no network, "
        f"{spec.timeout_seconds} s, {spec.memory_mb} MB). Files, when provided: "
        "/workspace (inputs, read-only), /scratchpad and /output (writable). "
        f"Installed: {spec.installed()}. Each call is a fresh process: variables, "
        "imports and functions from earlier calls are gone, so repeat them or save "
        "files to /scratchpad, which lasts the whole task. "
        "Printed output comes back as text. To look "
        "at an image you made or changed (a crop, an enhanced or annotated picture, "
        f"a plot), call show(x) after `from show import show`, with {showable}: "
        f"up to {MAX_SHOWN_PER_RUN} per run come back to you as images."
    )
    return {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": description,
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
    }


TOOL_DEFINITIONS: list[dict[str, Any]] = [run_python_definition()]


def execute_tool(
    name: str,
    arguments_json: str,
    *,
    workspace: Path | None = None,
    scratch_dir: Path | None = None,
    output_dir: Path | None = None,
    sandbox_fn: SandboxFunc | None = None,
) -> str:
    return run_tool(
        name,
        arguments_json,
        workspace=workspace,
        scratch_dir=scratch_dir,
        output_dir=output_dir,
        sandbox_fn=sandbox_fn,
    ).text


def run_tool(
    name: str,
    arguments_json: str,
    *,
    workspace: Path | None = None,
    scratch_dir: Path | None = None,
    output_dir: Path | None = None,
    sandbox_fn: SandboxFunc | None = None,
) -> ToolResult:
    """Like ``execute_tool``, with the images ``run_python``'s code showed."""
    try:
        args: dict[str, Any] = json.loads(arguments_json) if arguments_json else {}
    except json.JSONDecodeError:
        return ToolResult(
            json.dumps({"error": f"Invalid JSON arguments: {arguments_json}"})
        )
    if name != "run_python":
        return ToolResult(json.dumps({"error": f"Unknown tool: {name}"}))

    fn = sandbox_fn or _docker_run_python
    mounts: dict[str, Path] = {}
    # Passed only when set, so sandbox functions written before
    # output_dir existed keep working.
    if output_dir is not None:
        mounts["output_dir"] = output_dir
    result = fn(
        args.get("code", ""), workspace=workspace, scratch_dir=scratch_dir, **mounts
    )
    shown = list(result.pop("shown", []))
    report: dict[str, Any] = dict(result)
    report["stdout"] = _truncate(result["stdout"])
    report["stderr"] = _truncate(result["stderr"])
    images = [_shown_image(name, data) for name, data in shown[:MAX_SHOWN_PER_RUN]]
    if shown:
        report["shown"] = [name for name, _ in shown[:MAX_SHOWN_PER_RUN]]
    if len(shown) > MAX_SHOWN_PER_RUN:
        report["not_shown"] = (
            f"{len(shown) - MAX_SHOWN_PER_RUN} more; at most {MAX_SHOWN_PER_RUN} per run"
        )
    return ToolResult(json.dumps(report), images)


def _shown_image(name: str, data: bytes) -> ImageAttachment:
    with Image.open(io.BytesIO(data)) as image:
        image.load()
        if max(image.size) > MAX_SHOWN_SIZE:
            image.thumbnail((MAX_SHOWN_SIZE, MAX_SHOWN_SIZE), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
    return ImageAttachment(
        buffer.getvalue(), "image/png", caption=f"shown by run_python: {name}"
    )


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    half = MAX_OUTPUT_CHARS // 2
    omitted = len(text) - MAX_OUTPUT_CHARS
    return (
        text[:half] + f"\n\n... ({omitted} characters omitted) ...\n\n" + text[-half:]
    )
