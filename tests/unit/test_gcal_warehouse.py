from __future__ import annotations

import json
from pathlib import Path

from ceo_test_modules.gcal.warehouse import search_events


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def test_gcal_warehouse_search_events(tmp_path: Path) -> None:
    events_path = tmp_path / "events.jsonl"
    _write_jsonl(
        events_path,
        [
            {
                "schema_version": "gcal_event_v1",
                "start_ms": 1000,
                "event": {
                    "id": "e1",
                    "summary": "Project P sync",
                    "start": "2026-01-01T00:00:01Z",
                    "end": "2026-01-01T00:30:01Z",
                    "time_zone": "UTC",
                    "status": "confirmed",
                    "organizer_email": "bryson@carbonrobotics.com",
                    "attendees": [{"email": "bryson96790@gmail.com", "response_status": "accepted"}],
                },
            },
            {
                "schema_version": "gcal_event_v1",
                "start_ms": 2000,
                "event": {
                    "id": "e2",
                    "summary": "Vendor call",
                    "start": "2026-01-02T00:00:02Z",
                    "end": "2026-01-02T00:30:02Z",
                    "time_zone": "UTC",
                    "status": "confirmed",
                    "organizer_email": "someone@vendor.com",
                    "attendees": [{"email": "bryson@carbonrobotics.com", "response_status": "needsAction"}],
                },
            },
        ],
    )

    out = search_events(events_path, query_text="project", attendee_email=None, organizer_email=None, after=None, before=None, time_zone="UTC", limit=10)
    assert out["ok"] is True
    assert out["match_count"] == 1
    assert out["matches"][0]["id"] == "e1"

    out2 = search_events(events_path, attendee_email="bryson@carbonrobotics.com", organizer_email=None, after=None, before=None, time_zone="UTC", limit=10)
    assert out2["match_count"] == 1
    assert out2["matches"][0]["id"] == "e2"

