from __future__ import annotations

from pathlib import Path

import pytest

from llm_harness.file_kinds import detect_kind


@pytest.mark.parametrize(
    ("header", "kind"),
    [
        (b"\xff\xd8\xff\xe0\x00\x10JFIF", "jpeg"),
        (b"\x89PNG\r\n\x1a\n\x00\x00", "png"),
        (b"GIF89a\x01\x00", "gif"),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", "webp"),
        (b"II*\x00\x08\x00\x00\x00", "tiff"),
        (b"MM\x00*\x00\x00\x00\x08", "tiff"),
        (b"BM\x36\x00\x00\x00", "bmp"),
        (b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00", "heic"),
        (b"\x00\x00\x00\x18ftypmif1\x00\x00\x00\x00", "heic"),
        (b"%PDF-1.7\n", "pdf"),
        (b"PK\x03\x04\x14\x00", "zip"),
        (b'<?xml version="1.0"?><score-partwise>', "xml"),
        (b'\xef\xbb\xbf<?xml version="1.0"?>', "xml"),
        (b'{"version": 1}', "json"),
        (b'\\version "2.24.0"\n{ c d e }', "text"),
        (b"\x00\x01\x02\x03binary", "unknown"),
        (b"", "empty"),
    ],
)
def test_detects_kind_from_content(tmp_path: Path, header: bytes, kind: str) -> None:
    path = tmp_path / "file.bin"
    path.write_bytes(header)
    assert detect_kind(path) == kind


def test_ignores_misleading_extension(tmp_path: Path) -> None:
    path = tmp_path / "photo.jpg"
    path.write_bytes(b"%PDF-1.4\n")
    assert detect_kind(path) == "pdf"


def test_text_cut_mid_character_is_still_text(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    # 63 ASCII bytes then a 3-byte character split by the 64-byte header read.
    path.write_bytes(b"a" * 63 + "♭".encode())
    assert detect_kind(path) == "text"
