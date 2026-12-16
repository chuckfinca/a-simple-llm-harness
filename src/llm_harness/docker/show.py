"""``show(x)``: send an image from sandboxed code back to the model.

Baked into the sandbox image, so the model's code can ``from show import
show``. Each call saves a PNG into ``/shown``; after the code finishes the
harness sends those images to the model, in the order shown. Without this
the model's image work is blind: ``run_python`` returns only text.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

SHOWN_DIR = Path(os.environ.get("SHOWN_DIR", "/shown"))
_count = 0


def show(image: Any, name: str = "") -> str:
    """Show a PIL image, a numpy array, a matplotlib figure, or an image file's path.

    A numpy array is read as grayscale (2-D) or RGB/RGBA (3-D); OpenCV's BGR
    arrays need ``cv2.cvtColor(a, cv2.COLOR_BGR2RGB)`` first. Booleans become
    black and white; floats are taken as 0..1. Returns the saved file's path.
    """
    global _count
    _count += 1
    label = re.sub(r"[^A-Za-z0-9_.-]+", "-", name).strip("-") or "image"
    path = SHOWN_DIR / f"{_count:03d}-{label}.png"
    SHOWN_DIR.mkdir(parents=True, exist_ok=True)
    _to_pil(image).save(path)
    return str(path)


def _to_pil(image: Any) -> Any:
    from PIL import Image

    if isinstance(image, Image.Image):
        return image
    if isinstance(image, (str, Path)):
        return Image.open(image)
    if hasattr(image, "savefig"):
        import io

        buffer = io.BytesIO()
        image.savefig(buffer, format="png", bbox_inches="tight")
        buffer.seek(0)
        return Image.open(buffer)
    return Image.fromarray(_to_uint8(image))


def _to_uint8(array: Any) -> Any:
    import numpy as np

    array = np.asarray(array)
    if array.dtype == bool:
        return array.astype(np.uint8) * 255
    if np.issubdtype(array.dtype, np.floating):
        return (np.clip(array, 0, 1) * 255).round().astype(np.uint8)
    return np.clip(array, 0, 255).astype(np.uint8)
