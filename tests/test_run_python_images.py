"""run_python's show(): images the model's code makes come back to it."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

from llm_harness.sandbox import docker_sandbox
from llm_harness.sandbox_spec import IMAGE_WORK_PACKAGES, SandboxSpec
from llm_harness.tools import MAX_SHOWN_PER_RUN, MAX_SHOWN_SIZE, run_tool
from llm_harness.types import SandboxResult


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def _sandbox_showing(shown: list[tuple[str, bytes]] | None) -> Any:
    def run(code: str, **_: Path | None) -> SandboxResult:
        result: SandboxResult = {
            "stdout": "done\n",
            "stderr": "",
            "exit_code": 0,
            "timed_out": False,
        }
        if shown is not None:
            result["shown"] = shown
        return result

    return run


class TestShownImagesReachTheModel:
    def test_images_come_back_in_order_capped_and_named_in_the_text(self) -> None:
        shown = [
            (f"{n:03d}-crop.png", _png(10, 10)) for n in range(1, MAX_SHOWN_PER_RUN + 2)
        ]
        result = run_tool(
            "run_python", '{"code": "..."}', sandbox_fn=_sandbox_showing(shown)
        )
        report = json.loads(result.text)
        assert len(result.images) == MAX_SHOWN_PER_RUN
        assert report["shown"] == [name for name, _ in shown[:MAX_SHOWN_PER_RUN]]
        assert "1 more" in report["not_shown"]
        assert "001-crop.png" in result.images[0].caption
        assert report["stdout"] == "done\n"

    def test_a_large_image_is_scaled_down(self) -> None:
        result = run_tool(
            "run_python",
            '{"code": ""}',
            sandbox_fn=_sandbox_showing([("001-page.png", _png(4000, 3000))]),
        )
        with Image.open(io.BytesIO(result.images[0].data)) as image:
            assert max(image.size) == MAX_SHOWN_SIZE

    def test_a_sandbox_that_cannot_show_images_still_works(self) -> None:
        result = run_tool(
            "run_python", '{"code": ""}', sandbox_fn=_sandbox_showing(None)
        )
        assert result.images == []
        assert "shown" not in json.loads(result.text)


class TestShowInTheDockerSandbox:
    def test_show_takes_arrays_figures_pil_images_and_paths(
        self, tmp_path: Path
    ) -> None:
        Image.new("RGB", (30, 20), "red").save(tmp_path / "page.png")
        code = (
            "import numpy as np, cv2, skimage, matplotlib.pyplot as plt\n"
            "from PIL import Image\n"
            "from show import show\n"
            "page = cv2.imread('/workspace/page.png')\n"
            "show(cv2.cvtColor(page, cv2.COLOR_BGR2RGB), 'array')\n"
            "show(np.zeros((8, 8), bool), 'mask')\n"
            "fig, ax = plt.subplots(); ax.plot([0, 1], [1, 0]); show(fig, 'plot')\n"
            "show('/workspace/page.png', 'by path')\n"
            "print(skimage.__version__ is not None)\n"
        )
        result = run_tool(
            "run_python",
            json.dumps({"code": code}),
            workspace=tmp_path,
            sandbox_fn=docker_sandbox(SandboxSpec(IMAGE_WORK_PACKAGES, memory_mb=1024)),
        )
        report = json.loads(result.text)
        assert report["exit_code"] == 0, report["stderr"]
        assert report["shown"] == [
            "001-array.png",
            "002-mask.png",
            "003-plot.png",
            "004-by-path.png",
        ]
        with Image.open(io.BytesIO(result.images[0].data)) as first:
            assert first.size == (30, 20)
            assert first.convert("RGB").getpixel((0, 0)) == (255, 0, 0)
