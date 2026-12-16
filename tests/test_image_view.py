from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from PIL import Image

from llm_harness.host_tools import call_host_tool
from llm_harness.image_view import (
    CropBox,
    render_view,
    resolve_sandbox_path,
    view_image_tool,
)


@pytest.fixture
def quadrants(tmp_path: Path) -> Path:
    """A 200x100 image: left half red, right half blue."""
    image = Image.new("RGB", (200, 100), "red")
    image.paste(Image.new("RGB", (100, 100), "blue"), (100, 0))
    path = tmp_path / "page.png"
    image.save(path)
    return path


def _decoded(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


class TestRenderView:
    def test_whole_image_scaled_to_size(self, quadrants: Path) -> None:
        attachment, description = render_view(quadrants, size=100)

        view = _decoded(attachment.data)
        assert view.size == (100, 50)
        assert attachment.media_type == "image/jpeg"
        assert "200x100 image" in description

    def test_box_crops_and_zooms(self, quadrants: Path) -> None:
        attachment, description = render_view(
            quadrants, CropBox(0.5, 0.0, 1.0, 1.0), size=400
        )

        view = _decoded(attachment.data)
        assert view.size == (400, 400)
        red, green, blue = view.convert("RGB").getpixel((200, 200))  # type: ignore[misc]
        assert blue > 200 and red < 50 and green < 50
        assert "x 100-200" in description


class TestCropBox:
    @pytest.mark.parametrize(
        "values",
        [[0, 0, 1], [0.5, 0, 0.4, 1], [0, 0, 1.5, 1], [-0.1, 0, 1, 1], "0,0,1,1"],
    )
    def test_rejects_invalid_boxes(self, values: object) -> None:
        with pytest.raises(ValueError, match="box"):
            CropBox.from_list(values)

    def test_tiny_box_keeps_at_least_one_pixel(self) -> None:
        box = CropBox(0.5, 0.5, 0.5001, 0.5001)
        left, top, right, bottom = box.in_pixels(100, 100)
        assert right - left >= 1 and bottom - top >= 1


class TestResolveSandboxPath:
    def test_maps_into_mount(self, tmp_path: Path) -> None:
        path = resolve_sandbox_path("/output/a/b.png", {"/output": tmp_path})
        assert path == (tmp_path / "a" / "b.png").resolve()

    @pytest.mark.parametrize(
        "sandbox_path", ["/output/../etc/passwd", "/etc/passwd", "/output", "rel.png"]
    )
    def test_rejects_paths_outside_mounts(
        self, tmp_path: Path, sandbox_path: str
    ) -> None:
        with pytest.raises(ValueError, match="not inside"):
            resolve_sandbox_path(sandbox_path, {"/output": tmp_path})

    def test_rejects_symlink_out_of_mount(self, tmp_path: Path) -> None:
        mount = tmp_path / "mount"
        mount.mkdir()
        (tmp_path / "secret.png").write_bytes(b"x")
        (mount / "link.png").symlink_to(tmp_path / "secret.png")
        with pytest.raises(ValueError, match="not inside"):
            resolve_sandbox_path("/output/link.png", {"/output": mount})


class TestViewImageTool:
    def test_returns_text_and_one_image(self, quadrants: Path) -> None:
        tool = view_image_tool({"/workspace": quadrants.parent})

        result = call_host_tool(
            tool, json.dumps({"path": "/workspace/page.png", "box": [0, 0, 0.5, 1]})
        )

        assert len(result.images) == 1
        assert "Showing pixels" in result.text

    def test_size_is_capped(self, quadrants: Path) -> None:
        tool = view_image_tool({"/workspace": quadrants.parent}, max_size=300)

        result = call_host_tool(
            tool, json.dumps({"path": "/workspace/page.png", "size": 5000})
        )

        assert max(_decoded(result.images[0].data).size) == 300

    def test_missing_file_is_a_text_answer(self, tmp_path: Path) -> None:
        tool = view_image_tool({"/workspace": tmp_path})

        result = call_host_tool(tool, json.dumps({"path": "/workspace/none.png"}))

        assert result.images == []
        assert "No such file" in result.text

    def test_bad_box_is_reported_as_error(self, quadrants: Path) -> None:
        tool = view_image_tool({"/workspace": quadrants.parent})

        result = call_host_tool(
            tool, json.dumps({"path": "/workspace/page.png", "box": [1, 1, 0, 0]})
        )

        assert result.images == []
        assert result.text.startswith("Error in view_image")
