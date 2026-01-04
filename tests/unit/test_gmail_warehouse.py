from __future__ import annotations

import json
from pathlib import Path

from ceo_test_modules.gmail.warehouse import search_chunks, thread_brief, threads_summary


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def test_search_chunks_basic(tmp_path: Path) -> None:
    chunks = tmp_path / "chunks.jsonl"
    _write_jsonl(
        chunks,
        [
            {
                "id": "m1:0",
                "message_id": "m1",
                "thread_id": "t1",
                "internal_date_ms": 1000,
                "message_headers": {"from": "A <a@example.com>", "subject": "Project P"},
                "text": "Hello about Project P",
                "has_attachments": False,
            },
            {
                "id": "m2:0",
                "message_id": "m2",
                "thread_id": "t2",
                "internal_date_ms": 2000,
                "message_headers": {"from": "B <b@vendor.com>", "subject": "Invoice"},
                "text": "Invoice attached",
                "has_attachments": True,
            },
        ],
    )

    out = search_chunks(chunks, query_text="project p", time_zone="UTC", limit=10)
    assert out["ok"] is True
    assert out["hit_count"] == 1
    assert out["hits"][0]["id"] == "m1:0"

    out2 = search_chunks(chunks, query_text="invoice", has_attachments=True, time_zone="UTC", limit=10)
    assert out2["hit_count"] == 1
    assert out2["hits"][0]["id"] == "m2:0"


def test_threads_summary(tmp_path: Path) -> None:
    chunks = tmp_path / "chunks.jsonl"
    _write_jsonl(
        chunks,
        [
            {"id": "m1:0", "message_id": "m1", "thread_id": "t1", "internal_date_ms": 1000, "text": "x"},
            {"id": "m1:1", "message_id": "m1", "thread_id": "t1", "internal_date_ms": 1000, "text": "y"},
            {"id": "m2:0", "message_id": "m2", "thread_id": "t1", "internal_date_ms": 2000, "text": "z"},
        ],
    )
    out = threads_summary(chunks, after=None, before=None, time_zone="UTC", limit=10)
    assert out["ok"] is True
    assert out["thread_count"] == 1
    assert out["threads"][0]["thread_id"] == "t1"
    assert out["threads"][0]["message_count"] == 2
    assert out["threads"][0]["chunk_count"] == 3


def test_thread_brief(tmp_path: Path) -> None:
    messages = tmp_path / "messages.jsonl"
    _write_jsonl(
        messages,
        [
            {"message": {"id": "m1", "thread_id": "t1", "internal_date_ms": 1000, "headers": {"from": "A <a@example.com>"}, "attachments": []}},
            {"message": {"id": "m2", "thread_id": "t1", "internal_date_ms": 2000, "headers": {"from": "B <b@vendor.com>", "to": "A <a@example.com>"}, "attachments": [{"filename": "x.pdf", "attachment_id": "att"}]}},
            {"message": {"id": "m3", "thread_id": "t2", "internal_date_ms": 3000, "headers": {"from": "C <c@example.com>"}, "attachments": []}},
        ],
    )
    out = thread_brief(messages, thread_id="t1")
    assert out["ok"] is True
    assert out["thread_id"] == "t1"
    assert out["message_count"] == 2
    assert out["messages_with_attachments"] == 1
    assert "a@example.com" in out["participants"]
    assert "b@vendor.com" in out["participants"]

