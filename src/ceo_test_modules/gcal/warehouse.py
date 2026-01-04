from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


def iter_jsonl_dicts(path: Path) -> Iterator[dict[str, Any]]:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(obj, dict):
                yield obj


def _parse_time_to_epoch_ms(value: str, *, time_zone: str) -> int | None:
    s = value.strip()
    if not s:
        return None
    tz = ZoneInfo(time_zone)

    # Date-only
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            d = datetime.fromisoformat(s)
        except ValueError:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=tz)
        return int(d.timestamp() * 1000)

    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return int(dt.astimezone(timezone.utc).timestamp() * 1000)


def _epoch_ms_to_utc_z(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def search_events(
    events_path: Path,
    *,
    query_text: str | None = None,
    attendee_email: str | None = None,
    organizer_email: str | None = None,
    after: str | None = None,
    before: str | None = None,
    time_zone: str,
    limit: int = 50,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 5000))
    q = query_text.strip().lower() if isinstance(query_text, str) and query_text.strip() else None
    attendee = attendee_email.strip().lower() if isinstance(attendee_email, str) and attendee_email.strip() else None
    organizer = organizer_email.strip().lower() if isinstance(organizer_email, str) and organizer_email.strip() else None

    after_ms = _parse_time_to_epoch_ms(after, time_zone=time_zone) if isinstance(after, str) else None
    before_ms = _parse_time_to_epoch_ms(before, time_zone=time_zone) if isinstance(before, str) else None

    scanned = 0
    matches: list[dict[str, Any]] = []
    for rec in iter_jsonl_dicts(events_path):
        scanned += 1
        event = rec.get("event") if isinstance(rec.get("event"), Mapping) else None
        if not isinstance(event, Mapping):
            continue
        start_ms = rec.get("start_ms")
        start_ms_i = start_ms if isinstance(start_ms, int) else None
        if start_ms_i is not None:
            if after_ms is not None and start_ms_i < after_ms:
                continue
            if before_ms is not None and start_ms_i > before_ms:
                continue

        if organizer:
            oe = event.get("organizer_email")
            if not isinstance(oe, str) or oe.strip().lower() != organizer:
                continue

        if attendee:
            attendees = event.get("attendees")
            if not isinstance(attendees, list):
                continue
            found = False
            for a in attendees:
                if not isinstance(a, Mapping):
                    continue
                email = a.get("email")
                if isinstance(email, str) and email.strip().lower() == attendee:
                    found = True
                    break
            if not found:
                continue

        if q:
            hay = " ".join(
                [
                    str(event.get("summary") or ""),
                    str(event.get("location") or ""),
                    str(event.get("status") or ""),
                ]
            ).lower()
            if q not in hay:
                continue

        matches.append(
            {
                "id": event.get("id"),
                "summary": event.get("summary"),
                "start": event.get("start"),
                "end": event.get("end"),
                "time_zone": event.get("time_zone"),
                "status": event.get("status"),
                "organizer_email": event.get("organizer_email"),
                "attendees": event.get("attendees"),
                "meet_link": event.get("meet_link"),
                "html_link": event.get("html_link"),
                "start_ms": start_ms_i,
                "start_utc": _epoch_ms_to_utc_z(start_ms_i) if isinstance(start_ms_i, int) else None,
            }
        )

    matches.sort(key=lambda m: (-int(m.get("start_ms") or 0), str(m.get("id") or "")))
    matches = matches[:limit]
    return {
        "ok": True,
        "events_path": str(events_path),
        "scanned": scanned,
        "filters": {
            "query_text": query_text,
            "attendee_email": attendee,
            "organizer_email": organizer,
            "after": after,
            "before": before,
        },
        "match_count": len(matches),
        "matches": matches,
    }

