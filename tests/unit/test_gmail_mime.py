from __future__ import annotations

import base64

import pytest

from ceo_test_modules.gmail.mime import build_raw_message


def _decode_raw(raw: str) -> str:
    data = base64.urlsafe_b64decode(raw.encode("ascii"))
    return data.decode("utf-8", errors="replace")


def test_build_raw_message_requires_recipient_and_subject() -> None:
    with pytest.raises(ValueError):
        build_raw_message(to=[], subject="Hi", body_text="x")
    with pytest.raises(ValueError):
        build_raw_message(to=["a@example.com"], subject="", body_text="x")


def test_build_raw_message_text_only() -> None:
    raw = build_raw_message(to=["a@example.com"], subject="Hello", body_text="Test body")
    decoded = _decode_raw(raw)
    assert "To: a@example.com" in decoded
    assert "Subject: Hello" in decoded
    assert "Test body" in decoded


def test_build_raw_message_text_and_html() -> None:
    raw = build_raw_message(to=["a@example.com"], subject="Hello", body_text="Text", body_html="<b>Hi</b>")
    decoded = _decode_raw(raw)
    assert "multipart/alternative" in decoded
    assert "Text" in decoded
    assert "<b>Hi</b>" in decoded

