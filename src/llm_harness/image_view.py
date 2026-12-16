"""A host tool that lets the model look at an image, or a crop of one.

The model names an image by its path inside the sandbox
(``/workspace/page-001.png``, ``/output/render.png``); ``mounts`` maps
those sandbox directories to host directories. A ``box`` in fractions
of the image's width and height picks a region, and ``size`` sets the
longer side of what the model receives, so a small box at a large size
is a zoom.
"""

from __future__ import annotations

import io
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from PIL import Image

from llm_harness.host_tools import HostTool, ImageAttachment, ToolResult
from llm_harness.page_images import shrink_to_long_edge

VIEW_IMAGE_TOOL_NAME = "view_image"
DEFAULT_VIEW_SIZE = 1568
MAX_VIEW_SIZE = 2048
_JPEG_QUALITY = 90


@dataclass(frozen=True)
class CropBox:
    """A region in fractions of the image: (0, 0) top left, (1, 1) bottom right."""

    left: float
    top: float
    right: float
    bottom: float

    @classmethod
    def from_list(cls, values: Any) -> CropBox:
        if not isinstance(values, list) or len(values) != 4:
            raise ValueError("box must be [left, top, right, bottom]")
        left, top, right, bottom = (float(value) for value in values)
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError(
                "box values are fractions with 0 <= left < right <= 1 "
                "and 0 <= top < bottom <= 1"
            )
        return cls(left, top, right, bottom)

    def in_pixels(self, width: int, height: int) -> tuple[int, int, int, int]:
        return (
            round(self.left * width),
            round(self.top * height),
            max(round(self.right * width), round(self.left * width) + 1),
            max(round(self.bottom * height), round(self.top * height) + 1),
        )


WHOLE_IMAGE = CropBox(0.0, 0.0, 1.0, 1.0)


def render_view(
    image_path: Path, box: CropBox = WHOLE_IMAGE, size: int = DEFAULT_VIEW_SIZE
) -> tuple[ImageAttachment, str]:
    """Crop ``box`` from the image and scale it so its long side is ``size``.

    Returns the JPEG and a sentence describing what was shown, in pixels
    of the original, so the model can relate views to each other.
    """
    with Image.open(image_path) as source:
        width, height = source.size
        pixel_box = box.in_pixels(width, height)
        region = source.convert("RGB").crop(pixel_box)
    view = _scale_to_long_edge(region, size)
    buffer = io.BytesIO()
    view.save(buffer, format="JPEG", quality=_JPEG_QUALITY)
    left, top, right, bottom = pixel_box
    description = (
        f"Showing pixels x {left}-{right}, y {top}-{bottom} of a "
        f"{width}x{height} image, at {view.width}x{view.height}."
    )
    return ImageAttachment(buffer.getvalue(), "image/jpeg", description), description


def _scale_to_long_edge(image: Image.Image, size: int) -> Image.Image:
    if max(image.size) > size:
        return shrink_to_long_edge(image, size)
    ratio = size / max(image.size)
    enlarged = (round(image.width * ratio), round(image.height * ratio))
    return image.resize(enlarged, Image.Resampling.LANCZOS)


def resolve_sandbox_path(sandbox_path: str, mounts: Mapping[str, Path]) -> Path:
    """Map a path inside the sandbox to the host file it refers to.

    Raises ``ValueError`` for a path outside every mount, including one
    that climbs out with ``..`` or a symlink.
    """
    requested = PurePosixPath(sandbox_path)
    for mount_point, host_dir in mounts.items():
        mount = PurePosixPath(mount_point)
        if requested == mount or not requested.is_relative_to(mount):
            continue
        host_root = host_dir.resolve()
        host_path = (host_root / requested.relative_to(mount)).resolve()
        if host_path.is_relative_to(host_root):
            return host_path
    known = ", ".join(sorted(mounts))
    raise ValueError(f"{sandbox_path} is not inside a viewable directory ({known})")


def view_image_tool(
    mounts: Mapping[str, Path], *, max_size: int = MAX_VIEW_SIZE
) -> HostTool:
    """Build the ``view_image`` tool over the given sandbox mounts.

    ``mounts`` maps sandbox directories to host directories, for example
    ``{"/workspace": workspace, "/output": output_dir}``.
    """

    def handle(args: dict[str, Any]) -> ToolResult:
        path = resolve_sandbox_path(str(args.get("path", "")), mounts)
        if not path.is_file():
            return ToolResult(text=f"No such file: {args.get('path')}")
        box = CropBox.from_list(args["box"]) if args.get("box") else WHOLE_IMAGE
        size = min(int(args.get("size") or DEFAULT_VIEW_SIZE), max_size)
        attachment, description = render_view(path, box, size)
        return ToolResult(text=description, images=[attachment])

    return HostTool(
        name=VIEW_IMAGE_TOOL_NAME,
        description=(
            "Look at an image file, or zoom into part of it. The image is "
            "shown to you after the tool result. Use a box to crop and a "
            "larger size to see small details."
        ),
        parameters={
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path inside the sandbox, e.g. "
                    + " or ".join(f"{mount}/..." for mount in sorted(mounts)),
                },
                "box": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 4,
                    "maxItems": 4,
                    "description": "Optional crop [left, top, right, bottom] as "
                    "fractions of the width and height, 0 to 1. Omit for the "
                    "whole image.",
                },
                "size": {
                    "type": "integer",
                    "description": f"Longer side of the returned view in pixels "
                    f"(default {DEFAULT_VIEW_SIZE}, max {max_size}). A small "
                    "box at a large size zooms in.",
                },
            },
            "required": ["path"],
        },
        handler=handle,
    )
