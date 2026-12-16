from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from llm_harness.page_bundle import PageBundleError, is_page_bundle, read_page_bundle


def _write_bundle(directory: Path, manifest: Any, files: list[str]) -> Path:
    directory.mkdir()
    for name in files:
        (directory / name).write_bytes(b"\xff\xd8\xff")
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return directory


def test_reads_pages_and_metadata(tmp_path: Path) -> None:
    manifest = {
        "version": 1,
        "created": "2026-12-16T10:00:00Z",
        "title": "Minuet",
        "pages": [
            {"file": "b.jpg", "source": "photos", "perspectiveCorrected": False},
            {"file": "a.jpg", "source": "camera", "perspectiveCorrected": True},
        ],
    }
    bundle_dir = _write_bundle(tmp_path / "m.pagebundle", manifest, ["a.jpg", "b.jpg"])

    bundle = read_page_bundle(bundle_dir)

    assert bundle.title == "Minuet"
    assert [page.path.name for page in bundle.pages] == ["b.jpg", "a.jpg"]
    assert [page.source for page in bundle.pages] == ["photos", "camera"]
    assert [page.perspective_corrected for page in bundle.pages] == [False, True]


def test_title_may_be_null(tmp_path: Path) -> None:
    manifest = {"version": 1, "title": None, "pages": [{"file": "a.jpg"}]}
    bundle = read_page_bundle(_write_bundle(tmp_path / "b", manifest, ["a.jpg"]))
    assert bundle.title is None
    assert bundle.pages[0].perspective_corrected is None


def test_is_page_bundle_needs_a_manifest(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    assert not is_page_bundle(tmp_path / "plain")
    manifest = {"version": 1, "pages": [{"file": "a.jpg"}]}
    assert is_page_bundle(_write_bundle(tmp_path / "b", manifest, ["a.jpg"]))


@pytest.mark.parametrize(
    ("manifest", "files", "message"),
    [
        ({"version": 2, "pages": [{"file": "a.jpg"}]}, ["a.jpg"], "version"),
        ({"version": 1, "pages": []}, [], "no pages"),
        ({"version": 1, "pages": [{"file": "gone.jpg"}]}, [], "missing"),
        ({"version": 1, "pages": [{"name": "a.jpg"}]}, ["a.jpg"], "without a file"),
        ({"version": 1, "pages": [{"file": "../x.jpg"}]}, [], "outside"),
        ([1, 2], [], "JSON object"),
    ],
)
def test_rejects_bad_manifests(
    tmp_path: Path, manifest: Any, files: list[str], message: str
) -> None:
    (tmp_path / "x.jpg").write_bytes(b"\xff\xd8\xff")
    bundle_dir = _write_bundle(tmp_path / "b", manifest, files)
    with pytest.raises(PageBundleError, match=message):
        read_page_bundle(bundle_dir)


def test_rejects_invalid_json(tmp_path: Path) -> None:
    bundle_dir = tmp_path / "b"
    bundle_dir.mkdir()
    (bundle_dir / "manifest.json").write_text("{not json")
    with pytest.raises(PageBundleError, match="not valid JSON"):
        read_page_bundle(bundle_dir)
