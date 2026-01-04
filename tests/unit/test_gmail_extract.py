from __future__ import annotations

from ceo_test_modules.gmail.extract import build_chunks_from_gmail_body_record, chunk_text, extract_text_signals


def test_extract_text_signals() -> None:
    text = "Email a@example.com and visit https://example.com/path?q=1"
    out = extract_text_signals(text)
    assert out["emails"] == ["a@example.com"]
    assert out["urls"] == ["https://example.com/path?q=1"]
    assert "example.com" in out["domains"]


def test_chunk_text_paragraph_respecting() -> None:
    text = "p1\n\np2\n\np3"
    chunks = chunk_text(text, max_chars_per_chunk=5)
    assert chunks == ["p1", "p2", "p3"]


def test_build_chunks_from_gmail_body_record() -> None:
    rec = {
        "schema_version": "gmail_message_body_v1",
        "id": "m1",
        "thread_id": "t1",
        "query": "newer_than:1d",
        "message": {"headers": {"from": "A <a@example.com>", "subject": "Hello"}, "internal_date_ms": 123, "attachments": []},
        "body": {"plain": "Para 1 a@example.com\n\nPara 2 https://example.com"},
    }
    chunks = build_chunks_from_gmail_body_record(rec, max_chars_per_chunk=40)
    assert len(chunks) == 2
    assert chunks[0]["id"] == "m1:0"
    assert chunks[0]["message_id"] == "m1"
    assert chunks[0]["thread_id"] == "t1"
    assert chunks[0]["text_type"] == "plain"
    assert chunks[0]["internal_date_ms"] == 123
    assert chunks[0]["has_attachments"] is False
    assert chunks[0]["extracted"]["emails"] == ["a@example.com"]
    assert chunks[1]["extracted"]["urls"] == ["https://example.com"]
