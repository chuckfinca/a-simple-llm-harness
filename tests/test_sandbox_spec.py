"""SandboxSpec: what the sandbox has, its image, and what the model is told."""

from __future__ import annotations

import pytest

from llm_harness.sandbox import run_python
from llm_harness.sandbox_spec import (
    BASE_PACKAGES,
    DEFAULT_SANDBOX,
    IMAGE_WORK_PACKAGES,
    SandboxSpec,
)
from llm_harness.tools import TOOL_DEFINITIONS, run_python_definition


def _description(spec: SandboxSpec) -> str:
    return str(run_python_definition(spec)["function"]["description"])


class TestSpec:
    def test_each_package_list_has_its_own_image(self) -> None:
        image_work = SandboxSpec(IMAGE_WORK_PACKAGES)
        assert image_work.image_name != DEFAULT_SANDBOX.image_name
        assert SandboxSpec(BASE_PACKAGES).image_name == DEFAULT_SANDBOX.image_name

    def test_the_model_is_told_what_is_installed_and_how_to_import_it(self) -> None:
        text = _description(SandboxSpec(IMAGE_WORK_PACKAGES, memory_mb=1024))
        assert "opencv-python-headless (import cv2)" in text
        assert "scikit-image (import skimage)" in text
        assert "1024 MB" in text
        assert "matplotlib figure" in text

    def test_the_default_offers_nothing_it_does_not_have(self) -> None:
        text = _description(DEFAULT_SANDBOX)
        assert "cv2" not in text and "matplotlib" not in text
        assert [run_python_definition(DEFAULT_SANDBOX)] == TOOL_DEFINITIONS

    @pytest.mark.parametrize(
        "bad", ["numpy; rm -rf /", "numpy\nRUN curl x", "", "-e ."]
    )
    def test_a_package_that_is_not_a_requirement_is_refused(self, bad: str) -> None:
        with pytest.raises(ValueError, match="pip requirement"):
            SandboxSpec((bad,))


class TestDefaultImage:
    def test_the_default_has_its_packages_and_show_but_not_opencv(self) -> None:
        code = (
            "import numpy, pandas, scipy, duckdb, PIL, show\n"
            "try:\n    import cv2\n    print('cv2')\n"
            "except ImportError:\n    print('no cv2')\n"
        )
        result = run_python(code)
        assert result["exit_code"] == 0, result["stderr"]
        assert result["stdout"].strip() == "no cv2"


def test_description_says_each_call_starts_fresh():
    # Opus 5.5 lost 12 of 36 calls to NameErrors when this wasn't said (piano FINDINGS, 2026-12-16).
    description = run_python_definition()["function"]["description"]
    assert "fresh process" in description
