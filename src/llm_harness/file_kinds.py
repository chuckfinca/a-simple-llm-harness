"""Identify a file's type from its leading bytes, not its name.

Extensions lie (a ``.jpg`` that is really a HEIC, a PDF saved without
an extension), so intake decides what to do with a file by what it
contains. Kinds that aren't images are still named, so a caller can
tell a stray text note from an archive and decide what to do with it.
"""

from __future__ import annotations

from pathlib import Path

RASTER_KINDS = frozenset({"jpeg", "png", "gif", "webp", "tiff", "bmp", "heic"})
DOCUMENT_KINDS = frozenset({"pdf"})

_HEADER_BYTES = 64
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}


def detect_kind(path: Path) -> str:
    """Return a short name for the file's content type.

    Images and PDFs get specific names (``"jpeg"``, ``"pdf"``, ...).
    Anything else is ``"zip"``, ``"xml"``, ``"json"``, ``"text"``,
    ``"empty"`` or ``"unknown"``.
    """
    with path.open("rb") as file:
        header = file.read(_HEADER_BYTES)
    return _kind_from_header(header)


def _kind_from_header(header: bytes) -> str:
    if not header:
        return "empty"
    return _image_or_document_kind(header) or _other_kind(header)


def _image_or_document_kind(header: bytes) -> str | None:
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "webp"
    if header.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if header.startswith(b"BM"):
        return "bmp"
    if header[4:8] == b"ftyp" and header[8:12] in _HEIC_BRANDS:
        return "heic"
    if header.startswith(b"%PDF-"):
        return "pdf"
    return None


def _other_kind(header: bytes) -> str:
    if header.startswith(b"PK\x03\x04"):
        return "zip"
    text = _decode_as_text(header)
    if text is None:
        return "unknown"
    stripped = text.lstrip("﻿ \t\r\n")
    if stripped.startswith("<"):
        return "xml"
    if stripped.startswith(("{", "[")):
        return "json"
    return "text"


def _decode_as_text(header: bytes) -> str | None:
    if b"\x00" in header:
        return None
    try:
        return header.decode("utf-8")
    except UnicodeDecodeError as error:
        # The header may end mid-way through a multi-byte character.
        if error.start >= len(header) - 3:
            return header[: error.start].decode("utf-8")
        return None
