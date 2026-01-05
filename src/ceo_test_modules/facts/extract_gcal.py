from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ceo_test_modules.facts.jsonl import iter_jsonl_dicts
from ceo_test_modules.facts.schema import FactRecord, stable_fact_id


def extract_facts_from_gcal_events(
    *,
    events_path: Path,
    max_records: int = 250_000,
    max_facts: int = 1_000_000,
) -> Iterable[FactRecord]:
    scanned = 0
    emitted = 0
    for rec in iter_jsonl_dicts(events_path):
        if scanned >= max_records or emitted >= max_facts:
            break
        scanned += 1
        if rec.get("schema_version") != "gcal_event_v1":
            continue
        event = rec.get("event")
        if not isinstance(event, Mapping):
            continue
        event_id = event.get("id")
        if not isinstance(event_id, str) or not event_id:
            continue

        evidence = {
            "kind": "gcal_event",
            "event_id": event_id,
            "events_path": str(events_path),
            "time_min": rec.get("time_min"),
            "time_max": rec.get("time_max"),
        }

        value = {
            "event_id": event_id,
            "summary": event.get("summary"),
            "start": event.get("start"),
            "end": event.get("end"),
            "organizer_email": event.get("organizer_email"),
            "attendees": event.get("attendees") if isinstance(event.get("attendees"), list) else [],
            "meet_link": event.get("meet_link"),
            "html_link": event.get("html_link"),
        }
        fid = stable_fact_id(source="gcal", type="meeting_event", value=value, evidence={"event_id": event_id})
        yield FactRecord(id=fid, type="meeting_event", source="gcal", value=value, evidence=evidence)
        emitted += 1
        if emitted >= max_facts:
            break

        attendees = event.get("attendees")
        if isinstance(attendees, list):
            for a in attendees:
                if not isinstance(a, Mapping):
                    continue
                email = a.get("email")
                if not isinstance(email, str) or "@" not in email:
                    continue
                rs = a.get("response_status") if isinstance(a.get("response_status"), str) else None
                v2 = {"event_id": event_id, "email": email.strip().lower(), "response_status": rs}
                fid2 = stable_fact_id(source="gcal", type="meeting_attendee", value=v2, evidence={"event_id": event_id, "email": v2["email"]})
                yield FactRecord(id=fid2, type="meeting_attendee", source="gcal", value=v2, evidence=evidence)
                emitted += 1
                if emitted >= max_facts:
                    break


def summarize_facts(facts: list[FactRecord]) -> dict[str, Any]:
    by_type: dict[str, int] = {}
    for f in facts:
        by_type[f.type] = by_type.get(f.type, 0) + 1
    return {"count": len(facts), "by_type": dict(sorted(by_type.items()))}

