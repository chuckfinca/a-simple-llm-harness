"""Read a page bundle: a folder of page images in reading order.

A bundle is a directory (by convention ``<name>.pagebundle/``) holding
``manifest.json``::

    {"version": 1, "created": "...", "title": "...",
     "pages": [{"file": "page-001.jpg", "source": "camera",
                "perspectiveCorrected": true}, ...]}

The manifest's page order is the reading order; file names are not
sorted. Pages are JPEGs with orientation already applied to the pixels.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST_NAME = "manifest.json"
SUPPORTED_VERSION = 1


class PageBundleError(ValueError):
    """The bundle's manifest is missing, malformed, or names missing files."""


@dataclass(frozen=True)
class BundlePage:
    path: Path
    source: str | None
    perspective_corrected: bool | None


@dataclass(frozen=True)
class PageBundle:
    directory: Path
    title: str | None
    created: str | None
    pages: list[BundlePage]


def is_page_bundle(directory: Path) -> bool:
    return directory.is_dir() and (directory / MANIFEST_NAME).is_file()


def read_page_bundle(directory: Path) -> PageBundle:
    manifest = _load_manifest(directory)
    version = manifest.get("version")
    if version != SUPPORTED_VERSION:
        raise PageBundleError(
            f"{directory}: manifest version {version!r} is not supported "
            f"(expected {SUPPORTED_VERSION})"
        )
    raw_pages = manifest.get("pages")
    if not isinstance(raw_pages, list) or not raw_pages:
        raise PageBundleError(f"{directory}: manifest has no pages")
    return PageBundle(
        directory=directory,
        title=_optional_str(manifest.get("title")),
        created=_optional_str(manifest.get("created")),
        pages=[_read_page(directory, entry) for entry in raw_pages],
    )


def _load_manifest(directory: Path) -> dict[str, Any]:
    manifest_path = directory / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text())
    except FileNotFoundError as error:
        raise PageBundleError(f"{directory}: no {MANIFEST_NAME}") from error
    except json.JSONDecodeError as error:
        raise PageBundleError(f"{manifest_path}: not valid JSON ({error})") from error
    if not isinstance(manifest, dict):
        raise PageBundleError(f"{manifest_path}: expected a JSON object")
    return manifest


def _read_page(directory: Path, entry: Any) -> BundlePage:
    if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
        raise PageBundleError(f"{directory}: page entry without a file: {entry!r}")
    page_path = (directory / entry["file"]).resolve()
    if not page_path.is_relative_to(directory.resolve()):
        raise PageBundleError(
            f"{directory}: page file outside the bundle: {entry['file']}"
        )
    if not page_path.is_file():
        raise PageBundleError(f"{directory}: page file missing: {entry['file']}")
    corrected = entry.get("perspectiveCorrected")
    return BundlePage(
        path=page_path,
        source=_optional_str(entry.get("source")),
        perspective_corrected=corrected if isinstance(corrected, bool) else None,
    )


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None
