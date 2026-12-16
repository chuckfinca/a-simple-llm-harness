"""What the Python sandbox has: its packages and limits.

A caller that needs more than the default (image work, say) declares a
``SandboxSpec`` and passes the same spec to both halves of the tool, so
what the model is told is what is installed::

    spec = SandboxSpec(packages=IMAGE_WORK_PACKAGES, memory_mb=1024)
    run_agent_loop(
        tools=[run_python_definition(spec)],   # llm_harness.tools
        sandbox_fn=docker_sandbox(spec),       # llm_harness.sandbox
        ...
    )

Each spec builds its own Docker image, tagged by everything that goes into
it, so changing the packages builds a new image instead of silently
reusing a stale one. ``show()`` (show.py) is in every image.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

IMAGE_REPOSITORY = "llm-harness-sandbox"
PYTHON_VERSION = "3.12"

# Bundled inside the package (not a sibling of the repo root) so the
# Docker build context ships with every install — a consumer installing
# `llm_harness` as a regular dependency (atelier's `path = "../harness"`)
# only gets what's under src/llm_harness/; a path climbing out to the
# repo root worked only when running from the harness repo's own
# checkout and silently broke for every other consumer.
BUILD_CONTEXT_DIR = Path(__file__).resolve().parent / "docker"

# duckdb lets atelier's region/orientation/ask agents query the
# DuckDB-over-Arrow ir.duckdb projection (ATELIER_LLM_QUERY_ENGINE=duckdb).
# The sandbox runs with --network=none, so packages must be baked in: the
# agent can't pip-install at runtime.
BASE_PACKAGES: tuple[str, ...] = ("numpy", "pandas", "scipy", "duckdb", "pillow")
# Analysing and editing images (page photos, renders) and drawing on them.
IMAGE_WORK_PACKAGES: tuple[str, ...] = (
    *BASE_PACKAGES,
    "opencv-python-headless",
    "scikit-image",
    "matplotlib",
)

# The model imports these under another name than pip installs them by.
IMPORT_NAMES = {
    "opencv-python-headless": "cv2",
    "opencv-python": "cv2",
    "scikit-image": "skimage",
    "pillow": "PIL",
    "scikit-learn": "sklearn",
}

# A pip requirement, and nothing that could escape the Dockerfile line.
_REQUIREMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-\[\],<>=!~]*$")


@dataclass(frozen=True)
class SandboxSpec:
    packages: tuple[str, ...] = BASE_PACKAGES
    memory_mb: int = 512
    timeout_seconds: int = 30

    def __post_init__(self) -> None:
        for package in self.packages:
            if not _REQUIREMENT.match(package):
                raise ValueError(f"not a pip requirement: {package!r}")

    def dockerfile(self) -> str:
        return (
            f"FROM python:{PYTHON_VERSION}-slim\n"
            f"RUN pip install --no-cache-dir {' '.join(self.packages)}\n"
            f"COPY show.py /usr/local/lib/python{PYTHON_VERSION}/site-packages/show.py\n"
            # The filesystem is read-only apart from /tmp: matplotlib, if
            # installed, needs a writable config directory and no display.
            "ENV MPLBACKEND=Agg MPLCONFIGDIR=/tmp/matplotlib\n"
            "RUN useradd --create-home --shell /bin/false sandbox\n"
            "USER sandbox\n"
            "WORKDIR /home/sandbox\n"
        )

    @property
    def image_name(self) -> str:
        digest = hashlib.sha256(self.dockerfile().encode())
        for path in sorted(BUILD_CONTEXT_DIR.iterdir()):
            if path.is_file():
                digest.update(path.name.encode() + b"\0" + path.read_bytes())
        return f"{IMAGE_REPOSITORY}:{digest.hexdigest()[:12]}"

    def has(self, name: str) -> bool:
        return any(_name(package) == name.lower() for package in self.packages)

    def installed(self) -> str:
        """The packages as the model should read them: "pillow (import PIL)"."""
        return ", ".join(
            f"{package} (import {IMPORT_NAMES[_name(package)]})"
            if _name(package) in IMPORT_NAMES
            else package
            for package in self.packages
        )


def _name(requirement: str) -> str:
    return re.split(r"[\[<>=!~]", requirement, maxsplit=1)[0].lower()


DEFAULT_SANDBOX = SandboxSpec()
