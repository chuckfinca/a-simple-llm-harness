"""Turn an input file or folder into page images at a known resolution.

Accepts single images (JPEG, PNG, GIF, WebP, BMP, HEIC), multi-page
TIFFs, PDFs (each page rasterized at ``pdf_dpi``), page bundles (see
``page_bundle``) and folders of any of these. Files are recognised by
content, not extension. Anything that isn't an image or a PDF is
reported in ``PageIntake.skipped`` with its detected kind, so the
caller decides what it means; intake itself never guesses.

Every page is written as a PNG into ``out_dir``, oriented (EXIF
rotation applied), flattened onto white, and no longer than
``max_long_edge`` pixels on its long side when that is given.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pillow_heif
import pypdfium2  # type: ignore[import-untyped]  # ships no type information
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

from llm_harness.file_kinds import DOCUMENT_KINDS, RASTER_KINDS, detect_kind
from llm_harness.page_bundle import PageBundleError, is_page_bundle, read_page_bundle

pillow_heif.register_heif_opener()

DEFAULT_PDF_DPI = 300
_PDF_POINTS_PER_INCH = 72
# Formats whose extra frames are pages; a GIF's extra frames are animation.
_MULTI_PAGE_KINDS = frozenset({"tiff"})


@dataclass(frozen=True)
class PageImage:
    path: Path
    source: Path
    page_number: int
    width: int
    height: int


@dataclass(frozen=True)
class SkippedFile:
    path: Path
    kind: str
    reason: str


@dataclass
class PageIntake:
    pages: list[PageImage] = field(default_factory=list)
    skipped: list[SkippedFile] = field(default_factory=list)


def collect_pages(
    source: Path,
    out_dir: Path,
    *,
    pdf_dpi: int = DEFAULT_PDF_DPI,
    max_long_edge: int | None = None,
) -> PageIntake:
    """Write every page found under ``source`` into ``out_dir`` as PNG.

    Pages come out in reading order: a bundle's manifest order, a PDF's
    or TIFF's page order, and folder entries sorted with numbers
    compared as numbers (``page-2`` before ``page-10``). Hidden files
    are ignored.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    writer = _PageWriter(out_dir, pdf_dpi=pdf_dpi, max_long_edge=max_long_edge)
    for path in _input_files(source, writer.intake):
        writer.add_file(path)
    return writer.intake


def _input_files(source: Path, intake: PageIntake) -> Iterator[Path]:
    if not source.exists():
        intake.skipped.append(SkippedFile(source, "missing", "path does not exist"))
        return
    if not source.is_dir():
        yield source
        return
    if is_page_bundle(source):
        yield from _bundle_files(source, intake)
        return
    for child in sorted(source.iterdir(), key=_natural_sort_key):
        if not child.name.startswith("."):
            yield from _input_files(child, intake)


def _bundle_files(directory: Path, intake: PageIntake) -> Iterator[Path]:
    try:
        bundle = read_page_bundle(directory)
    except PageBundleError as error:
        intake.skipped.append(SkippedFile(directory, "page-bundle", str(error)))
        return
    for page in bundle.pages:
        yield page.path


def _natural_sort_key(path: Path) -> list[tuple[int, int | str]]:
    parts = re.split(r"(\d+)", path.name.lower())
    return [(0, int(part)) if part.isdigit() else (1, part) for part in parts]


class _PageWriter:
    def __init__(self, out_dir: Path, *, pdf_dpi: int, max_long_edge: int | None):
        self.out_dir = out_dir
        self.pdf_dpi = pdf_dpi
        self.max_long_edge = max_long_edge
        self.intake = PageIntake()

    def add_file(self, path: Path) -> None:
        kind = detect_kind(path)
        try:
            if kind in RASTER_KINDS:
                self._add_raster(path, kind)
            elif kind in DOCUMENT_KINDS:
                self._add_pdf(path)
            else:
                reason = "not an image or PDF"
                self.intake.skipped.append(SkippedFile(path, kind, reason))
        except (OSError, UnidentifiedImageError, pypdfium2.PdfiumError) as error:
            self.intake.skipped.append(SkippedFile(path, kind, f"unreadable: {error}"))

    def _add_raster(self, path: Path, kind: str) -> None:
        with Image.open(path) as image:
            frames = (
                ImageSequence.Iterator(image) if kind in _MULTI_PAGE_KINDS else [image]
            )
            for page_number, frame in enumerate(frames, start=1):
                self._write(_normalized(frame), path, page_number)

    def _add_pdf(self, path: Path) -> None:
        document = pypdfium2.PdfDocument(path)
        try:
            scale = self.pdf_dpi / _PDF_POINTS_PER_INCH
            for page_number, page in enumerate(document, start=1):
                image = page.render(scale=scale).to_pil()
                self._write(_normalized(image), path, page_number)
        finally:
            document.close()

    def _write(self, image: Image.Image, source: Path, page_number: int) -> None:
        if self.max_long_edge is not None:
            image = shrink_to_long_edge(image, self.max_long_edge)
        index = len(self.intake.pages) + 1
        page_path = self.out_dir / f"page-{index:03d}.png"
        image.save(page_path)
        self.intake.pages.append(
            PageImage(page_path, source, page_number, image.width, image.height)
        )


def _normalized(image: Image.Image) -> Image.Image:
    oriented = ImageOps.exif_transpose(image)
    if oriented.mode in ("L", "RGB"):
        return oriented.copy()
    if oriented.mode in ("RGBA", "LA", "PA") or "transparency" in oriented.info:
        rgba = oriented.convert("RGBA")
        white = Image.new("RGB", rgba.size, "white")
        white.paste(rgba, mask=rgba.getchannel("A"))
        return white
    return oriented.convert("RGB")


def shrink_to_long_edge(image: Image.Image, max_long_edge: int) -> Image.Image:
    """Scale down (never up) so the longer side is at most ``max_long_edge``."""
    long_edge = max(image.size)
    if long_edge <= max_long_edge:
        return image
    ratio = max_long_edge / long_edge
    size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    return image.resize(size, Image.Resampling.LANCZOS)
