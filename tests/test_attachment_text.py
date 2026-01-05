from __future__ import annotations

from pathlib import Path

from ceo_test_modules.gmail.attachment_text import extract_text_from_file


def test_extract_text_from_file_utf8(tmp_path: Path) -> None:
    p = tmp_path / "note.txt"
    p.write_text("hello\nworld\n", encoding="utf-8")
    out = extract_text_from_file(path=p, mime_type="text/plain", max_chars=10_000)
    assert out.ok is True
    assert out.extractor == "utf8"
    assert out.text and "hello" in out.text
    assert out.truncated is False


def test_extract_text_from_file_missing(tmp_path: Path) -> None:
    p = tmp_path / "missing.txt"
    out = extract_text_from_file(path=p, mime_type="text/plain", max_chars=10_000)
    assert out.ok is False
    assert out.error == "file_not_found"

