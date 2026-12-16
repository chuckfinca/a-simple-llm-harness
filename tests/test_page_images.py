from __future__ import annotations

import json
from pathlib import Path

import pillow_heif
from PIL import Image

from llm_harness.page_images import collect_pages


def _image(width: int = 40, height: int = 20, color: str = "red") -> Image.Image:
    return Image.new("RGB", (width, height), color)


def _bundle(directory: Path, files: list[str], version: int = 1) -> Path:
    directory.mkdir()
    for name in files:
        _image().save(directory / name, format="JPEG")
    manifest = {
        "version": version,
        "created": "2026-12-16T10:00:00Z",
        "title": "Test",
        "pages": [
            {"file": name, "source": "camera", "perspectiveCorrected": True}
            for name in files
        ],
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return directory


class TestSingleFiles:
    def test_each_raster_format_gives_one_page(self, tmp_path: Path) -> None:
        sources = tmp_path / "in"
        sources.mkdir()
        for name, format_name in [
            ("a.jpg", "JPEG"),
            ("b.png", "PNG"),
            ("c.gif", "GIF"),
            ("d.webp", "WEBP"),
            ("e.bmp", "BMP"),
        ]:
            _image().save(sources / name, format=format_name)

        intake = collect_pages(sources, tmp_path / "out")

        assert [page.source.name for page in intake.pages] == [
            "a.jpg",
            "b.png",
            "c.gif",
            "d.webp",
            "e.bmp",
        ]
        assert intake.skipped == []
        for page in intake.pages:
            assert page.path.suffix == ".png"
            assert (page.width, page.height) == (40, 20)

    def test_heic(self, tmp_path: Path) -> None:
        source = tmp_path / "photo.heic"
        pillow_heif.from_pillow(_image(64, 32)).save(source)

        intake = collect_pages(source, tmp_path / "out")

        assert len(intake.pages) == 1
        assert (intake.pages[0].width, intake.pages[0].height) == (64, 32)

    def test_exif_rotation_is_applied_to_pixels(self, tmp_path: Path) -> None:
        source = tmp_path / "rotated.jpg"
        exif = Image.Exif()
        exif[0x0112] = 6  # Orientation: rotate 90 degrees clockwise to display
        _image(40, 20).save(source, format="JPEG", exif=exif)

        page = collect_pages(source, tmp_path / "out").pages[0]

        assert (page.width, page.height) == (20, 40)

    def test_transparency_is_flattened_onto_white(self, tmp_path: Path) -> None:
        source = tmp_path / "clear.png"
        Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(source)

        page = collect_pages(source, tmp_path / "out").pages[0]

        with Image.open(page.path) as written:
            assert written.mode == "RGB"
            assert written.getpixel((5, 5)) == (255, 255, 255)

    def test_extension_does_not_decide_the_format(self, tmp_path: Path) -> None:
        source = tmp_path / "actually-a-png.jpg"
        _image().save(source, format="PNG")

        intake = collect_pages(source, tmp_path / "out")

        assert len(intake.pages) == 1


class TestMultiPage:
    def test_tiff_frames_are_pages(self, tmp_path: Path) -> None:
        source = tmp_path / "scan.tiff"
        frames = [_image(color=color) for color in ("red", "green", "blue")]
        frames[0].save(source, save_all=True, append_images=frames[1:])

        intake = collect_pages(source, tmp_path / "out")

        assert [page.page_number for page in intake.pages] == [1, 2, 3]

    def test_gif_animation_frames_are_not_pages(self, tmp_path: Path) -> None:
        source = tmp_path / "anim.gif"
        frames = [_image(color=color) for color in ("red", "green")]
        frames[0].save(source, save_all=True, append_images=frames[1:])

        intake = collect_pages(source, tmp_path / "out")

        assert len(intake.pages) == 1

    def test_pdf_pages_render_at_requested_dpi(self, tmp_path: Path) -> None:
        source = tmp_path / "score.pdf"
        # 72 x 144 pixels saved at 72 dpi is a 1 x 2 inch page.
        pages = [_image(72, 144), _image(72, 144, "blue")]
        pages[0].save(source, save_all=True, append_images=pages[1:], resolution=72)

        intake = collect_pages(source, tmp_path / "out", pdf_dpi=150)

        assert [page.page_number for page in intake.pages] == [1, 2]
        assert (intake.pages[0].width, intake.pages[0].height) == (150, 300)


class TestResolution:
    def test_max_long_edge_shrinks_keeping_aspect(self, tmp_path: Path) -> None:
        source = tmp_path / "big.png"
        _image(4000, 2000).save(source)

        page = collect_pages(source, tmp_path / "out", max_long_edge=1000).pages[0]

        assert (page.width, page.height) == (1000, 500)

    def test_max_long_edge_never_enlarges(self, tmp_path: Path) -> None:
        source = tmp_path / "small.png"
        _image(100, 50).save(source)

        page = collect_pages(source, tmp_path / "out", max_long_edge=1000).pages[0]

        assert (page.width, page.height) == (100, 50)


class TestFolders:
    def test_numbers_in_names_sort_as_numbers(self, tmp_path: Path) -> None:
        sources = tmp_path / "in"
        sources.mkdir()
        for name in ("page-10.png", "page-2.png", "page-1.png"):
            _image().save(sources / name)

        intake = collect_pages(sources, tmp_path / "out")

        assert [page.source.name for page in intake.pages] == [
            "page-1.png",
            "page-2.png",
            "page-10.png",
        ]

    def test_non_images_are_reported_with_their_kind(self, tmp_path: Path) -> None:
        sources = tmp_path / "in"
        sources.mkdir()
        _image().save(sources / "page.png")
        (sources / "score.musicxml").write_text('<?xml version="1.0"?><score/>')
        (sources / "notes.txt").write_text("hello")
        (sources / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")

        intake = collect_pages(sources, tmp_path / "out")

        assert len(intake.pages) == 1
        assert {(item.path.name, item.kind) for item in intake.skipped} == {
            ("score.musicxml", "xml"),
            ("notes.txt", "text"),
        }

    def test_corrupt_image_is_skipped_not_raised(self, tmp_path: Path) -> None:
        source = tmp_path / "broken.png"
        source.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20)

        intake = collect_pages(source, tmp_path / "out")

        assert intake.pages == []
        assert intake.skipped[0].kind == "png"
        assert "unreadable" in intake.skipped[0].reason

    def test_missing_path_is_reported(self, tmp_path: Path) -> None:
        intake = collect_pages(tmp_path / "nope", tmp_path / "out")

        assert intake.skipped[0].kind == "missing"


class TestPageBundles:
    def test_manifest_order_is_reading_order(self, tmp_path: Path) -> None:
        bundle = _bundle(tmp_path / "song.pagebundle", ["page-002.jpg", "page-001.jpg"])

        intake = collect_pages(bundle, tmp_path / "out")

        assert [page.source.name for page in intake.pages] == [
            "page-002.jpg",
            "page-001.jpg",
        ]

    def test_bundle_inside_a_folder(self, tmp_path: Path) -> None:
        sources = tmp_path / "in"
        sources.mkdir()
        _bundle(sources / "song.pagebundle", ["page-001.jpg", "page-002.jpg"])

        intake = collect_pages(sources, tmp_path / "out")

        assert len(intake.pages) == 2
        assert intake.skipped == []

    def test_unsupported_version_is_skipped(self, tmp_path: Path) -> None:
        bundle = _bundle(tmp_path / "new.pagebundle", ["page-001.jpg"], version=2)

        intake = collect_pages(bundle, tmp_path / "out")

        assert intake.pages == []
        assert intake.skipped[0].kind == "page-bundle"
        assert "version" in intake.skipped[0].reason
