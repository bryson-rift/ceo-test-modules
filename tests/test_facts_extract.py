from __future__ import annotations

import json
from pathlib import Path

from ceo_test_modules.facts.extract_gcal import extract_facts_from_gcal_events
from ceo_test_modules.facts.extract_gmail import extract_facts_from_gmail_chunks


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r, sort_keys=True) for r in records) + "\n", encoding="utf-8")


def test_extract_facts_from_gmail_chunks(tmp_path: Path) -> None:
    chunks = tmp_path / "chunks.jsonl"
    _write_jsonl(
        chunks,
        [
            {
                "schema_version": "gmail_chunk_v2",
                "id": "m1:0",
                "message_id": "m1",
                "thread_id": "t1",
                "internal_date_ms": 1,
                "message_headers": {"from": "a@b.com", "subject": "hi"},
                "has_attachments": False,
                "extracted": {"emails": ["x@y.com"], "urls": ["https://example.com"], "domains": ["example.com"]},
                "text": "hello",
                "text_type": "plain",
                "chunk_index": 0,
            }
        ],
    )
    facts = list(extract_facts_from_gmail_chunks(chunks_path=chunks, max_records=10, max_facts=100))
    types = {f.type for f in facts}
    assert {"email_mention", "url_mention", "domain_mention"} <= types


def test_extract_facts_from_gcal_events(tmp_path: Path) -> None:
    events = tmp_path / "events.jsonl"
    _write_jsonl(
        events,
        [
            {
                "schema_version": "gcal_event_v1",
                "calendar_id": "primary",
                "time_min": "2026-01-01T00:00:00Z",
                "time_max": "2026-01-02T00:00:00Z",
                "event": {
                    "id": "e1",
                    "summary": "Test",
                    "start": "2026-01-01T10:00:00-08:00",
                    "end": "2026-01-01T10:30:00-08:00",
                    "organizer_email": "me@example.com",
                    "attendees": [{"email": "x@y.com", "response_status": "needsAction"}],
                    "meet_link": None,
                    "html_link": None,
                },
            }
        ],
    )
    facts = list(extract_facts_from_gcal_events(events_path=events, max_records=10, max_facts=100))
    types = [f.type for f in facts]
    assert "meeting_event" in types
    assert "meeting_attendee" in types

