from __future__ import annotations

import concurrent.futures
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ceo_test_modules.gcal.api import GCalClient
from ceo_test_modules.gcal.scheduling import suggest_slots
from ceo_test_modules.gcal.warehouse import search_events as warehouse_search_events
from ceo_test_modules.people.api import PeopleClient
from ceo_test_modules.people.store import PeopleStore
from ceo_test_modules.util.time import coerce_google_event_datetime_dict, ensure_rfc3339_datetime, iso_to_utc_z
from ceo_test_modules.agent_core.tool_registry import SimpleToolRegistry, ToolRegistry


READ_TOOL_NAMES = {
    "gcal_list_events",
    "gcal_get_event",
    "gcal_search_events",
    "gcal_freebusy_query",
    "gcal_list_calendars",
    "gcal_suggest_slots",
    "gcal_check_conflicts",
    "gcal_warehouse_search_events",
    "gcal_turn_control",
    "people_search",
    "people_search_other_contacts",
    "people_status",
    "people_sync_contacts",
    "people_sync_other_contacts",
}
WRITE_TOOL_NAMES = {
    "gcal_create_event",
    "gcal_batch_create_events",
    "gcal_patch_event",
    "gcal_batch_patch_events",
    "gcal_add_google_meet",
    "gcal_add_attendees",
    "gcal_set_visibility",
    "gcal_set_reminder",
    "gcal_set_title",
    "gcal_set_description",
    "gcal_set_location",
    "gcal_set_transparency",
    "gcal_set_color",
    "gcal_set_guest_permissions",
    "gcal_notify_attendees",
    "gcal_delete_event",
    "gcal_batch_delete_events",
}


def is_write_tool(name: str) -> bool:
    return name in WRITE_TOOL_NAMES


def gcal_tool_registry() -> ToolRegistry:
    def _run(rt: ToolRuntime, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        return run_tool(rt, name=name, payload=payload)

    return SimpleToolRegistry(tool_schemas_fn=tool_schemas, is_write_tool_fn=is_write_tool, run_tool_fn=_run)


def tool_schemas() -> list[dict[str, Any]]:
    return [
        {
            "name": "gcal_list_events",
            "description": "List events in a time window (normalized).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "time_min_rfc3339": {"type": "string"},
                    "time_max_rfc3339": {"type": "string"},
                    "q": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["time_min_rfc3339", "time_max_rfc3339"],
            },
        },
        {
            "name": "gcal_get_event",
            "description": "Fetch an event by event ID (normalized).",
            "input_schema": {
                "type": "object",
                "properties": {"calendar_id": {"type": "string"}, "event_id": {"type": "string"}},
                "required": ["event_id"],
            },
        },
        {
            "name": "gcal_search_events",
            "description": "Search events by text query, optionally constrained to a time window (normalized).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "query_text": {"type": "string"},
                    "time_min_rfc3339": {"type": "string"},
                    "time_max_rfc3339": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["query_text"],
            },
        },
        {
            "name": "gcal_warehouse_search_events",
            "description": (
                "Search the local Calendar event warehouse (no network). "
                "Use this for historical queries spanning months/years without hitting the Calendar API."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "query_text": {"type": "string"},
                    "attendee_email": {"type": "string"},
                    "organizer_email": {"type": "string"},
                    "after": {"type": "string"},
                    "before": {"type": "string"},
                    "limit": {"type": "integer"},
                    "events_path": {"type": "string"},
                },
                "required": [],
            },
        },
        {
            "name": "gcal_freebusy_query",
            "description": "Query availability via the FreeBusy endpoint.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "time_min_rfc3339": {"type": "string"},
                    "time_max_rfc3339": {"type": "string"},
                    "time_zone": {"type": "string"},
                    "items": {
                        "type": "array",
                        "items": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
                    },
                },
                "required": ["time_min_rfc3339", "time_max_rfc3339", "items"],
            },
        },
        {
            "name": "gcal_list_calendars",
            "description": "List calendars the authenticated user can access (calendarList.list).",
            "input_schema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "people_search",
            "description": "Resolve a person by name/email using local cache + Google People contacts (not org directory).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query_text": {"type": "string"},
                    "max_results": {"type": "integer"},
                    "domain_hint": {"type": "string"},
                },
                "required": ["query_text"],
            },
        },
        {
            "name": "people_search_other_contacts",
            "description": "Resolve a person by name/email using local cache + Google People 'Other contacts' (auto-saved recipients).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "query_text": {"type": "string"},
                    "max_results": {"type": "integer"},
                    "domain_hint": {"type": "string"},
                },
                "required": ["query_text"],
            },
        },
        {
            "name": "people_status",
            "description": "Return local People cache stats (count, sources, last update).",
            "input_schema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "people_sync_contacts",
            "description": "Sync Google People contacts (connections) into the local people store.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "page_size": {"type": "integer"},
                    "max_pages": {"type": "integer"},
                },
                "required": [],
            },
        },
        {
            "name": "people_sync_other_contacts",
            "description": "Sync Google People 'Other contacts' into the local people store.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "page_size": {"type": "integer"},
                    "max_pages": {"type": "integer"},
                },
                "required": [],
            },
        },
        {
            "name": "gcal_suggest_slots",
            "description": "Suggest open slots in a window, obeying work constraints (supports multi-calendar intersection via items).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "items": {"type": "array", "items": {"type": "string"}},
                    "window_start_rfc3339": {"type": "string"},
                    "window_end_rfc3339": {"type": "string"},
                    "duration_minutes": {"type": "integer"},
                    "workday_start": {"type": "string"},
                    "workday_end": {"type": "string"},
                    "lunch_start": {"type": "string"},
                    "lunch_end": {"type": "string"},
                    "workweek_days": {"type": "array", "items": {"type": "string"}},
                    "buffer_minutes": {"type": "integer"},
                    "max_suggestions": {"type": "integer"},
                    "time_zone": {"type": "string"},
                },
                "required": ["window_start_rfc3339", "window_end_rfc3339", "duration_minutes"],
            },
        },
        {
            "name": "gcal_check_conflicts",
            "description": "Check if a proposed time window conflicts with existing events (normalized).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "start_rfc3339": {"type": "string"},
                    "end_rfc3339": {"type": "string"},
                    "time_zone": {"type": "string"},
                    "exclude_event_id": {"type": "string"},
                    "q": {"type": "string"},
                    "max_results": {"type": "integer"},
                },
                "required": ["start_rfc3339", "end_rfc3339"],
            },
        },
        {
            "name": "gcal_create_event",
            "description": "Create an event (normalized).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "start_rfc3339": {"type": "string"},
                    "end_rfc3339": {"type": "string"},
                    "time_zone": {"type": "string"},
                    "description": {"type": "string"},
                    "location": {"type": "string"},
                    "attendees": {"type": "array", "items": {"type": "string"}},
                    "add_google_meet": {"type": "boolean"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["summary", "start_rfc3339", "end_rfc3339", "time_zone"],
            },
        },
        {
            "name": "gcal_batch_create_events",
            "description": "Create multiple events with per-item results.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "events": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "summary": {"type": "string"},
                                "start_rfc3339": {"type": "string"},
                                "end_rfc3339": {"type": "string"},
                                "time_zone": {"type": "string"},
                                "description": {"type": "string"},
                                "location": {"type": "string"},
                                "attendees": {"type": "array", "items": {"type": "string"}},
                                "add_google_meet": {"type": "boolean"},
                                "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                            },
                            "required": ["summary", "start_rfc3339", "end_rfc3339", "time_zone"],
                        },
                    },
                    "parallelism": {"type": "integer"},
                },
                "required": ["events"],
            },
        },
        {
            "name": "gcal_add_google_meet",
            "description": "Add Google Meet video conferencing to an existing event.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id"],
            },
        },
        {
            "name": "gcal_add_attendees",
            "description": "Add attendee email(s) to an event (preserves existing attendees).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "attendees": {"type": "array", "items": {"type": "string"}},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "attendees"],
            },
        },
        {
            "name": "gcal_set_visibility",
            "description": "Set event visibility.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "visibility": {"type": "string", "enum": ["default", "public", "private", "confidential"]},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "visibility"],
            },
        },
        {
            "name": "gcal_set_reminder",
            "description": "Set a single reminder override (popup or email) at N minutes before start.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "minutes": {"type": "integer"},
                    "method": {"type": "string", "enum": ["popup", "email"]},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "minutes", "method"],
            },
        },
        {
            "name": "gcal_set_title",
            "description": "Set event title (summary).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "summary"],
            },
        },
        {
            "name": "gcal_set_description",
            "description": "Set event description.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "description": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "description"],
            },
        },
        {
            "name": "gcal_set_location",
            "description": "Set event location.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "location": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "location"],
            },
        },
        {
            "name": "gcal_set_transparency",
            "description": "Set event transparency (opaque blocks time; transparent does not).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "transparency": {"type": "string", "enum": ["opaque", "transparent"]},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "transparency"],
            },
        },
        {
            "name": "gcal_set_color",
            "description": "Set event colorId (Google Calendar color palette id).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "color_id": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "color_id"],
            },
        },
        {
            "name": "gcal_set_guest_permissions",
            "description": "Set guest permissions (invite/modify/see other guests).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "guests_can_invite_others": {"type": "boolean"},
                    "guests_can_modify": {"type": "boolean"},
                    "guests_can_see_other_guests": {"type": "boolean"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id"],
            },
        },
        {
            "name": "gcal_notify_attendees",
            "description": "Send a standard Google Calendar update notification to attendees (no custom email body).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly"]},
                },
                "required": ["event_id", "notify"],
            },
        },
        {
            "name": "gcal_patch_event",
            "description": (
                "Patch (partial update) an event (normalized before/after). "
                "Use only for advanced fields not covered by typed tools. "
                "Do NOT use this to edit: summary/description/location, attendees, reminders, visibility, "
                "guest permissions, or conferencing (use the dedicated typed tools instead)."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "patch": {"type": "object"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id", "patch"],
            },
        },
        {
            "name": "gcal_batch_patch_events",
            "description": "Patch multiple events with per-item results.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_patches": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "event_id": {"type": "string"},
                                "patch": {"type": "object"},
                                "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                            },
                            "required": ["event_id", "patch"],
                        },
                    },
                    "parallelism": {"type": "integer"},
                },
                "required": ["event_patches"],
            },
        },
        {
            "name": "gcal_delete_event",
            "description": "Delete an event.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_id": {"type": "string"},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                },
                "required": ["event_id"],
            },
        },
        {
            "name": "gcal_batch_delete_events",
            "description": "Delete multiple events with per-item results.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
                    "event_ids": {"type": "array", "items": {"type": "string"}},
                    "notify": {"type": "string", "enum": ["all", "externalOnly", "none"]},
                    "parallelism": {"type": "integer"},
                },
                "required": ["event_ids"],
            },
        },
        {
            "name": "gcal_turn_control",
            "description": "Structured turn-control metadata for the CLI (follow-ups, whether to end the session).",
            "input_schema": {
                "type": "object",
                "properties": {
                    "intent": {
                        "type": "string",
                        "enum": ["list_schedule", "create_event", "update_event", "delete_event", "suggest_slots", "unknown"],
                    },
                    "state": {"type": "string", "enum": ["needs_input", "ready", "done"]},
                    "follow_up_question": {"type": "string"},
                    "suggested_quick_replies": {"type": "array", "items": {"type": "string"}},
                    "end_session": {"type": "boolean"},
                },
                "required": ["state", "end_session"],
            },
        },
    ]


@dataclass
class ToolRuntime:
    credentials: Any
    google_api_calls: list[dict[str, Any]] | None = None
    default_calendar_id: str = "primary"
    default_time_zone: str = "UTC"
    people_store_path: Any | None = None
    profile: str = "default"
    gcal: GCalClient = field(init=False)
    people: PeopleClient = field(init=False)
    people_store: PeopleStore | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        self.gcal = GCalClient(credentials=self.credentials, google_api_calls=self.google_api_calls)
        self.people = PeopleClient(credentials=self.credentials, google_api_calls=self.google_api_calls)
        if self.people_store_path is not None:
            try:
                from pathlib import Path

                self.people_store = PeopleStore(path=Path(self.people_store_path))
            except Exception:  # noqa: BLE001
                self.people_store = None


def _harvest_people(rt: ToolRuntime, *, events: list[dict[str, Any]]) -> None:
    store = rt.people_store
    if store is None:
        return
    persons: list[dict[str, Any]] = []
    now_utc = None
    for e in events:
        if not isinstance(e, dict):
            continue
        start = e.get("start")
        last_seen_past: str | None = None
        next_seen_future: str | None = None
        if isinstance(start, str) and start.strip():
            try:
                seen_at = iso_to_utc_z(start, default_time_zone=rt.default_time_zone)
                if now_utc is None:
                    import datetime as dt

                    now_utc = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
                parsed = seen_at
                # Compare lexicographically since we store UTC Z strings.
                now_s = now_utc.isoformat().replace("+00:00", "Z")
                if parsed <= now_s:
                    last_seen_past = parsed
                else:
                    next_seen_future = parsed
            except Exception:  # noqa: BLE001
                last_seen_past = None
                next_seen_future = None
        organizer = e.get("organizer_email")
        if isinstance(organizer, str) and organizer.strip():
            p: dict[str, Any] = {"email": organizer.strip(), "source": "calendar_seen"}
            if last_seen_past:
                p["last_calendar_seen_at"] = last_seen_past
            if next_seen_future:
                p["next_calendar_event_at"] = next_seen_future
            persons.append(p)
        attendees = e.get("attendees")
        if isinstance(attendees, list):
            for a in attendees:
                if not isinstance(a, dict):
                    continue
                email = a.get("email")
                if isinstance(email, str) and email.strip():
                    p2: dict[str, Any] = {"email": email.strip(), "source": "calendar_seen"}
                    if last_seen_past:
                        p2["last_calendar_seen_at"] = last_seen_past
                    if next_seen_future:
                        p2["next_calendar_event_at"] = next_seen_future
                    persons.append(p2)
    if persons:
        store.upsert_many(persons)


def _calendar_id(rt: ToolRuntime, payload: dict[str, Any]) -> str:
    cid = payload.get("calendar_id")
    return cid if isinstance(cid, str) and cid else rt.default_calendar_id


def _time_zone(rt: ToolRuntime, payload: dict[str, Any]) -> str:
    tz = payload.get("time_zone")
    return tz if isinstance(tz, str) and tz else rt.default_time_zone


def _default_events_path(profile: str):
    from pathlib import Path

    return Path(".secrets") / profile / "warehouse" / "gcal" / "events_v1.jsonl"


def _tool_gcal_warehouse_search_events(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    from pathlib import Path

    events_path = payload.get("events_path")
    ep = Path(events_path) if isinstance(events_path, str) and events_path.strip() else _default_events_path(rt.profile)
    return warehouse_search_events(
        ep,
        query_text=payload.get("query_text") if isinstance(payload.get("query_text"), str) else None,
        attendee_email=payload.get("attendee_email") if isinstance(payload.get("attendee_email"), str) else None,
        organizer_email=payload.get("organizer_email") if isinstance(payload.get("organizer_email"), str) else None,
        after=payload.get("after") if isinstance(payload.get("after"), str) else None,
        before=payload.get("before") if isinstance(payload.get("before"), str) else None,
        time_zone=rt.default_time_zone,
        limit=int(payload.get("limit", 50) or 50),
    )


def run_tool(rt: ToolRuntime, *, name: str, payload: dict[str, Any]) -> dict[str, Any]:
    handlers: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
        "gcal_list_events": lambda p: rt.gcal.list_events(
            calendar_id=_calendar_id(rt, p),
            time_min_rfc3339=str(p["time_min_rfc3339"]),
            time_max_rfc3339=str(p["time_max_rfc3339"]),
            q=p.get("q"),
            max_results=int(p["max_results"]) if p.get("max_results") is not None else None,
        ),
        "gcal_get_event": lambda p: rt.gcal.get_event(calendar_id=_calendar_id(rt, p), event_id=str(p["event_id"])),
        "gcal_search_events": lambda p: rt.gcal.search_events(
            calendar_id=_calendar_id(rt, p),
            query_text=str(p["query_text"]),
            time_min_rfc3339=p.get("time_min_rfc3339"),
            time_max_rfc3339=p.get("time_max_rfc3339"),
            max_results=int(p["max_results"]) if p.get("max_results") is not None else None,
        ),
        "gcal_warehouse_search_events": lambda p: _tool_gcal_warehouse_search_events(rt, p),
        "gcal_freebusy_query": lambda p: rt.gcal.freebusy_query(
            time_min_rfc3339=str(p["time_min_rfc3339"]),
            time_max_rfc3339=str(p["time_max_rfc3339"]),
            time_zone=p.get("time_zone"),
            items=list(p["items"]),
        ),
        "gcal_list_calendars": lambda p: rt.gcal.list_calendars(),
        "people_search": lambda p: _tool_people_search(rt, p),
        "people_search_other_contacts": lambda p: _tool_people_search_other(rt, p),
        "people_status": lambda p: _tool_people_status(rt),
        "people_sync_contacts": lambda p: _tool_people_sync_contacts(rt, p),
        "people_sync_other_contacts": lambda p: _tool_people_sync_other(rt, p),
        "gcal_suggest_slots": lambda p: _tool_suggest_slots(rt, p),
        "gcal_check_conflicts": lambda p: _tool_check_conflicts(rt, p),
        "gcal_create_event": lambda p: rt.gcal.create_event(
            calendar_id=_calendar_id(rt, p),
            summary=str(p["summary"]),
            start_rfc3339=ensure_rfc3339_datetime(str(p["start_rfc3339"]), time_zone=str(p["time_zone"])),
            end_rfc3339=ensure_rfc3339_datetime(str(p["end_rfc3339"]), time_zone=str(p["time_zone"])),
            time_zone=str(p["time_zone"]),
            description=p.get("description"),
            location=p.get("location"),
            attendees=p.get("attendees"),
            add_google_meet=(True if "add_google_meet" not in p else bool(p.get("add_google_meet"))),
            notify=p.get("notify"),
        ),
        "gcal_batch_create_events": lambda p: _tool_batch_create(rt, p),
        "gcal_add_google_meet": lambda p: rt.gcal.add_google_meet(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            notify=p.get("notify"),
        ),
        "gcal_add_attendees": lambda p: _tool_add_attendees(rt, p),
        "gcal_set_visibility": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch={"visibility": str(p["visibility"])},
            notify=p.get("notify"),
        ),
        "gcal_set_reminder": lambda p: _tool_set_reminder(rt, p),
        "gcal_set_title": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch={"summary": str(p["summary"])},
            notify=p.get("notify"),
        ),
        "gcal_set_description": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch={"description": str(p["description"])},
            notify=p.get("notify"),
        ),
        "gcal_set_location": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch={"location": str(p["location"])},
            notify=p.get("notify"),
        ),
        "gcal_set_transparency": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch={"transparency": str(p["transparency"])},
            notify=p.get("notify"),
        ),
        "gcal_set_color": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch={"colorId": str(p["color_id"])},
            notify=p.get("notify"),
        ),
        "gcal_set_guest_permissions": lambda p: _tool_set_guest_permissions(rt, p),
        "gcal_notify_attendees": lambda p: _tool_notify_attendees(rt, p),
        "gcal_patch_event": lambda p: _tool_patch_event(rt, p),
        "gcal_batch_patch_events": lambda p: _tool_batch_patch(rt, p),
        "gcal_delete_event": lambda p: rt.gcal.delete_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            notify=p.get("notify"),
        ),
        "gcal_batch_delete_events": lambda p: _tool_batch_delete(rt, p),
        "gcal_turn_control": lambda p: {
            "intent": p.get("intent") if isinstance(p.get("intent"), str) else "unknown",
            "state": str(p.get("state") or ""),
            "follow_up_question": p.get("follow_up_question"),
            "suggested_quick_replies": p.get("suggested_quick_replies") if isinstance(p.get("suggested_quick_replies"), list) else [],
            "end_session": bool(p.get("end_session", False)),
        },
    }
    if name not in handlers:
        raise ValueError(f"Unknown tool: {name}")
    out = handlers[name](payload)
    if isinstance(out, dict) and isinstance(out.get("events"), list):
        _harvest_people(rt, events=[e for e in out["events"] if isinstance(e, dict)])
    if isinstance(out, dict) and isinstance(out.get("matches"), list):
        _harvest_people(rt, events=[e for e in out["matches"] if isinstance(e, dict)])
    if isinstance(out, dict) and isinstance(out.get("event"), dict):
        _harvest_people(rt, events=[out["event"]])
    return out


def _tool_people_status(rt: ToolRuntime) -> dict[str, Any]:
    if rt.people_store is None:
        return {"ok": False, "error": {"type": "NO_STORE", "message": "people_store_path not configured"}}
    return rt.people_store.stats()


def _tool_people_search_other(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    query_text = str(payload["query_text"])
    max_results = int(payload.get("max_results", 10) or 10)
    max_results = max(1, min(max_results, 20))
    domain_hint = payload.get("domain_hint") if isinstance(payload.get("domain_hint"), str) else None

    local_matches: list[dict[str, Any]] = []
    if rt.people_store is not None:
        local = rt.people_store.search(query_text=query_text, max_results=max_results, domain_hint=domain_hint)
        if isinstance(local, dict) and isinstance(local.get("matches"), list):
            local_matches = [m for m in local["matches"] if isinstance(m, dict)]

    try:
        remote = rt.people.search_other_contacts(query_text=query_text, page_size=max_results)
        remote_matches = remote.get("matches", [])
        if not isinstance(remote_matches, list):
            remote_matches = []
    except Exception as exc:  # noqa: BLE001
        return {
            "matches": local_matches,
            "match_count": len(local_matches),
            "notes": [{"type": "people_other_contacts_error", "message": str(exc)}],
        }

    merged_by_email: dict[str, dict[str, Any]] = {}
    for src in (local_matches, remote_matches):
        for p in src:
            if not isinstance(p, dict):
                continue
            email = p.get("email")
            if isinstance(email, str) and email:
                merged_by_email[email.lower()] = p

    merged = list(merged_by_email.values())[:max_results]
    if rt.people_store is not None and isinstance(remote_matches, list) and remote_matches:
        rt.people_store.upsert_many([p for p in remote_matches if isinstance(p, dict)])
    return {"matches": merged, "match_count": len(merged)}


def _tool_people_sync_other(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    if rt.people_store is None:
        return {"ok": False, "error": {"type": "NO_STORE", "message": "people_store_path not configured"}}
    page_size = int(payload.get("page_size", 100) or 100)
    page_size = max(1, min(page_size, 200))
    max_pages = int(payload.get("max_pages", 3) or 3)
    max_pages = max(1, min(max_pages, 20))

    token: str | None = None
    total = 0
    pages = 0
    while pages < max_pages:
        out = rt.people.list_other_contacts(page_size=page_size, page_token=token)
        people = out.get("people", [])
        if isinstance(people, list):
            rt.people_store.upsert_many([p for p in people if isinstance(p, dict)])
            total += len([p for p in people if isinstance(p, dict)])
        token = out.get("next_page_token") if isinstance(out.get("next_page_token"), str) else None
        pages += 1
        if not token:
            break
    return {"ok": True, "synced": total, "pages": pages}

def _coerce_patch_datetimes(patch: dict[str, Any], *, default_time_zone: str) -> dict[str, Any]:
    out = dict(patch)
    if "start" in out:
        out["start"] = coerce_google_event_datetime_dict(out["start"], default_time_zone=default_time_zone)
    if "end" in out:
        out["end"] = coerce_google_event_datetime_dict(out["end"], default_time_zone=default_time_zone)
    return out


_RAW_PATCH_FORBIDDEN_KEYS: dict[str, str] = {
    "summary": "gcal_set_title",
    "description": "gcal_set_description",
    "location": "gcal_set_location",
    "attendees": "gcal_add_attendees",
    "reminders": "gcal_set_reminder",
    "visibility": "gcal_set_visibility",
    "conferenceData": "gcal_add_google_meet",
    "guestsCanInviteOthers": "gcal_set_guest_permissions",
    "guestsCanModify": "gcal_set_guest_permissions",
    "guestsCanSeeOtherGuests": "gcal_set_guest_permissions",
    "transparency": "gcal_set_transparency",
    "colorId": "gcal_set_color",
}


def _validate_raw_patch_or_raise(patch: dict[str, Any]) -> None:
    forbidden = [k for k in patch.keys() if k in _RAW_PATCH_FORBIDDEN_KEYS]
    if not forbidden:
        return
    hints = ", ".join([f"{k}→{_RAW_PATCH_FORBIDDEN_KEYS[k]}" for k in sorted(forbidden)])
    raise ValueError(
        "gcal_patch_event does not allow updating these fields directly (use typed tools): " + hints
    )


def _tool_patch_event(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    patch_in = payload.get("patch")
    if not isinstance(patch_in, dict):
        raise ValueError("patch must be an object")
    _validate_raw_patch_or_raise(patch_in)
    return rt.gcal.patch_event(
        calendar_id=_calendar_id(rt, payload),
        event_id=str(payload["event_id"]),
        patch=_coerce_patch_datetimes(dict(patch_in), default_time_zone=rt.default_time_zone),
        notify=payload.get("notify"),
    )


def _tool_add_attendees(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    calendar_id = _calendar_id(rt, payload)
    event_id = str(payload["event_id"])
    attendees = payload.get("attendees")
    if not isinstance(attendees, list) or not attendees:
        raise ValueError("attendees must be a non-empty list of emails")
    emails = [a.strip() for a in attendees if isinstance(a, str) and a.strip()]
    if not emails:
        raise ValueError("attendees must include at least one valid email")

    raw = rt.gcal.get_event_raw(calendar_id=calendar_id, event_id=event_id)
    existing = raw.get("attendees", [])
    existing_emails: set[str] = set()
    merged: list[dict[str, Any]] = []
    if isinstance(existing, list):
        for a in existing:
            if not isinstance(a, dict):
                continue
            e = a.get("email")
            if isinstance(e, str) and e:
                existing_emails.add(e.lower())
                merged.append({"email": e})

    for e in emails:
        if e.lower() in existing_emails:
            continue
        merged.append({"email": e})

    return rt.gcal.patch_event(
        calendar_id=calendar_id,
        event_id=event_id,
        patch={"attendees": merged},
        notify=payload.get("notify"),
    )


def _tool_set_reminder(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    minutes = int(payload["minutes"])
    if minutes < 0:
        raise ValueError("minutes must be >= 0")
    method = str(payload["method"])
    if method not in ("popup", "email"):
        raise ValueError("method must be popup or email")
    return rt.gcal.patch_event(
        calendar_id=_calendar_id(rt, payload),
        event_id=str(payload["event_id"]),
        patch={"reminders": {"useDefault": False, "overrides": [{"method": method, "minutes": minutes}]}},
        notify=payload.get("notify"),
    )


def _tool_notify_attendees(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    """
    Google Calendar doesn't provide a 'send email now' endpoint for events.
    To trigger standard update notifications, we apply a no-op-ish metadata change and use sendUpdates.
    """
    calendar_id = _calendar_id(rt, payload)
    event_id = str(payload["event_id"])
    notify = payload.get("notify")
    if notify not in ("all", "externalOnly"):
        raise ValueError("notify must be 'all' or 'externalOnly'")

    raw = rt.gcal.get_event_raw(calendar_id=calendar_id, event_id=event_id)
    ext = raw.get("extendedProperties")
    private_props: dict[str, Any] = {}
    if isinstance(ext, dict) and isinstance(ext.get("private"), dict):
        private_props = dict(ext["private"])

    import datetime as dt

    private_props["ceo_test_modules_last_notify_iso"] = dt.datetime.now(dt.timezone.utc).isoformat()
    patch = {"extendedProperties": {"private": private_props}}
    return rt.gcal.patch_event(calendar_id=calendar_id, event_id=event_id, patch=patch, notify=notify)

def _tool_set_guest_permissions(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if "guests_can_invite_others" in payload:
        patch["guestsCanInviteOthers"] = bool(payload.get("guests_can_invite_others"))
    if "guests_can_modify" in payload:
        patch["guestsCanModify"] = bool(payload.get("guests_can_modify"))
    if "guests_can_see_other_guests" in payload:
        patch["guestsCanSeeOtherGuests"] = bool(payload.get("guests_can_see_other_guests"))
    if not patch:
        raise ValueError("At least one guest permission field must be provided")
    return rt.gcal.patch_event(
        calendar_id=_calendar_id(rt, payload),
        event_id=str(payload["event_id"]),
        patch=patch,
        notify=payload.get("notify"),
    )


def _tool_suggest_slots(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    tz = _time_zone(rt, payload)
    items_in = payload.get("items")
    calendar_id = _calendar_id(rt, payload)
    calendar_ids: list[str] = []
    if isinstance(items_in, list):
        calendar_ids = [i.strip() for i in items_in if isinstance(i, str) and i.strip()]
    if not calendar_ids:
        calendar_ids = [calendar_id]
    fb = rt.gcal.freebusy_query(
        time_min_rfc3339=str(payload["window_start_rfc3339"]),
        time_max_rfc3339=str(payload["window_end_rfc3339"]),
        time_zone=tz,
        items=[{"id": cid} for cid in calendar_ids],
    )
    calendars = fb.get("calendars", {})
    busy_union: list[dict[str, str]] = []
    unavailable: list[dict[str, Any]] = []
    if isinstance(calendars, dict):
        for cid in calendar_ids:
            cobj = calendars.get(cid)
            if not isinstance(cobj, dict):
                unavailable.append({"id": cid, "error": {"message": "Missing calendar in freebusy response"}})
                continue
            if isinstance(cobj.get("errors"), list) and cobj.get("errors"):
                unavailable.append({"id": cid, "error": {"message": "Freebusy error", "details": cobj.get("errors")}})
                continue
            busy = cobj.get("busy", []) or []
            if isinstance(busy, list):
                for b in busy:
                    if isinstance(b, dict) and isinstance(b.get("start"), str) and isinstance(b.get("end"), str):
                        busy_union.append({"start": b["start"], "end": b["end"]})

    out = suggest_slots(
        busy=busy_union,
        window_start_rfc3339=str(payload["window_start_rfc3339"]),
        window_end_rfc3339=str(payload["window_end_rfc3339"]),
        duration_minutes=int(payload["duration_minutes"]),
        time_zone=tz,
        workday_start=payload.get("workday_start"),
        workday_end=payload.get("workday_end"),
        lunch_start=payload.get("lunch_start"),
        lunch_end=payload.get("lunch_end"),
        workweek_days=payload.get("workweek_days"),
        buffer_minutes=int(payload.get("buffer_minutes", 0) or 0),
        max_suggestions=int(payload.get("max_suggestions", 5) or 5),
    )
    out["calendars_considered"] = calendar_ids
    out["unavailable_calendars"] = unavailable
    return out

def _tool_check_conflicts(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    calendar_id = _calendar_id(rt, payload)
    tz = _time_zone(rt, payload)
    start = ensure_rfc3339_datetime(str(payload["start_rfc3339"]), time_zone=tz)
    end = ensure_rfc3339_datetime(str(payload["end_rfc3339"]), time_zone=tz)
    exclude = payload.get("exclude_event_id") if isinstance(payload.get("exclude_event_id"), str) else None
    q = payload.get("q") if isinstance(payload.get("q"), str) else None
    max_results = int(payload["max_results"]) if payload.get("max_results") is not None else None

    from ceo_test_modules.gcal.scheduling import parse_rfc3339_datetime
    from zoneinfo import ZoneInfo
    import datetime as dt

    tzinfo = ZoneInfo(tz)
    start_dt = parse_rfc3339_datetime(start).astimezone(tzinfo)
    end_dt = parse_rfc3339_datetime(end).astimezone(tzinfo)
    day_start = dt.datetime.combine(start_dt.date(), dt.time(0, 0), tzinfo=tzinfo).isoformat()
    day_end = dt.datetime.combine(end_dt.date(), dt.time(23, 59, 59), tzinfo=tzinfo).isoformat()

    listed = rt.gcal.list_events(
        calendar_id=calendar_id,
        time_min_rfc3339=day_start,
        time_max_rfc3339=day_end,
        q=q,
        max_results=max_results,
    )
    events = listed.get("events", [])

    from ceo_test_modules.gcal.scheduling import overlaps_any

    conflicts: list[dict[str, Any]] = []
    for e in events:
        if not isinstance(e, dict):
            continue
        if exclude and e.get("id") == exclude:
            continue
        if overlaps_any(e, start_rfc3339=start, end_rfc3339=end, time_zone=tz):
            conflicts.append(e)

    return {"conflicts": conflicts, "conflict_count": len(conflicts), "window": {"start": start, "end": end, "time_zone": tz}}

def _tool_people_search(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    query_text = str(payload["query_text"])
    max_results = int(payload.get("max_results", 10) or 10)
    max_results = max(1, min(max_results, 20))
    domain_hint = payload.get("domain_hint") if isinstance(payload.get("domain_hint"), str) else None

    local_matches: list[dict[str, Any]] = []
    if rt.people_store is not None:
        local = rt.people_store.search(query_text=query_text, max_results=max_results, domain_hint=domain_hint)
        if isinstance(local, dict) and isinstance(local.get("matches"), list):
            local_matches = [m for m in local["matches"] if isinstance(m, dict)]

    try:
        remote = rt.people.search_contacts(query_text=query_text, page_size=max_results)
        remote_matches = remote.get("matches", [])
        if not isinstance(remote_matches, list):
            remote_matches = []
    except Exception as exc:  # noqa: BLE001
        return {
            "matches": local_matches,
            "match_count": len(local_matches),
            "notes": [{"type": "people_api_error", "message": str(exc)}],
        }

    merged_by_email: dict[str, dict[str, Any]] = {}
    for src in (local_matches, remote_matches):
        for p in src:
            if not isinstance(p, dict):
                continue
            email = p.get("email")
            if isinstance(email, str) and email:
                merged_by_email[email.lower()] = p

    merged = list(merged_by_email.values())[:max_results]
    if rt.people_store is not None and isinstance(remote_matches, list) and remote_matches:
        rt.people_store.upsert_many([p for p in remote_matches if isinstance(p, dict)])
    return {"matches": merged, "match_count": len(merged)}


def _tool_people_sync_contacts(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    if rt.people_store is None:
        return {"ok": False, "error": {"type": "NO_STORE", "message": "people_store_path not configured"}}
    page_size = int(payload.get("page_size", 100) or 100)
    page_size = max(1, min(page_size, 200))
    max_pages = int(payload.get("max_pages", 3) or 3)
    max_pages = max(1, min(max_pages, 20))

    token: str | None = None
    total = 0
    pages = 0
    while pages < max_pages:
        out = rt.people.list_my_contacts(page_size=page_size, page_token=token)
        people = out.get("people", [])
        if isinstance(people, list):
            rt.people_store.upsert_many([p for p in people if isinstance(p, dict)])
            total += len([p for p in people if isinstance(p, dict)])
        token = out.get("next_page_token") if isinstance(out.get("next_page_token"), str) else None
        pages += 1
        if not token:
            break
    return {"ok": True, "synced": total, "pages": pages}

def _tool_batch_create(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    calendar_id = _calendar_id(rt, payload)
    events_in = payload.get("events")
    if not isinstance(events_in, list) or not events_in:
        raise ValueError("events must be a non-empty list")
    parallelism = int(payload.get("parallelism", 1) or 1)
    parallelism = max(1, min(parallelism, 8))

    def create_one(i: int, e: dict[str, Any]) -> dict[str, Any]:
        try:
            gcal = rt.gcal if parallelism == 1 else GCalClient(credentials=rt.credentials, google_api_calls=None)
            out = gcal.create_event(
                calendar_id=calendar_id,
                summary=str(e["summary"]),
                start_rfc3339=ensure_rfc3339_datetime(str(e["start_rfc3339"]), time_zone=str(e["time_zone"])),
                end_rfc3339=ensure_rfc3339_datetime(str(e["end_rfc3339"]), time_zone=str(e["time_zone"])),
                time_zone=str(e["time_zone"]),
                description=e.get("description"),
                location=e.get("location"),
                attendees=e.get("attendees"),
                add_google_meet=(True if "add_google_meet" not in e else bool(e.get("add_google_meet"))),
                notify=e.get("notify"),
            )
            return {"index": i, "ok": True, "created_event": out.get("created_event")}
        except Exception as exc:  # noqa: BLE001
            return {"index": i, "ok": False, "error": {"message": str(exc), "type": exc.__class__.__name__}}

    results: list[dict[str, Any]]
    if parallelism == 1:
        results = [create_one(i, e) for i, e in enumerate(events_in)]
    else:
        indexed = [(i, e) for i, e in enumerate(events_in) if isinstance(e, dict)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallelism) as ex:
            results = list(ex.map(lambda t: create_one(t[0], t[1]), indexed))

    created_count = sum(1 for r in results if r.get("ok") is True)
    failed_count = len(results) - created_count
    return {"results": results, "summary": {"created_count": created_count, "failed_count": failed_count}}


def _tool_batch_patch(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    calendar_id = _calendar_id(rt, payload)
    patches_in = payload.get("event_patches")
    if not isinstance(patches_in, list) or not patches_in:
        raise ValueError("event_patches must be a non-empty list")
    parallelism = int(payload.get("parallelism", 1) or 1)
    parallelism = max(1, min(parallelism, 8))

    def patch_one(i: int, p: dict[str, Any]) -> dict[str, Any]:
        try:
            patch_in = p.get("patch")
            if not isinstance(patch_in, dict):
                raise ValueError("patch must be an object")
            _validate_raw_patch_or_raise(patch_in)
            gcal = rt.gcal if parallelism == 1 else GCalClient(credentials=rt.credentials, google_api_calls=None)
            out = gcal.patch_event(
                calendar_id=calendar_id,
                event_id=str(p["event_id"]),
                patch=_coerce_patch_datetimes(dict(patch_in), default_time_zone=rt.default_time_zone),
                notify=p.get("notify"),
            )
            return {"index": i, "ok": True, "before": out.get("before"), "after": out.get("after")}
        except Exception as exc:  # noqa: BLE001
            return {"index": i, "ok": False, "error": {"message": str(exc), "type": exc.__class__.__name__}}

    results: list[dict[str, Any]]
    if parallelism == 1:
        results = [patch_one(i, p) for i, p in enumerate(patches_in) if isinstance(p, dict)]
    else:
        indexed = [(i, p) for i, p in enumerate(patches_in) if isinstance(p, dict)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallelism) as ex:
            results = list(ex.map(lambda t: patch_one(t[0], t[1]), indexed))

    patched_count = sum(1 for r in results if r.get("ok") is True)
    failed_count = len(results) - patched_count
    return {"results": results, "summary": {"patched_count": patched_count, "failed_count": failed_count}}


def _tool_batch_delete(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    calendar_id = _calendar_id(rt, payload)
    notify = payload.get("notify")
    event_ids = list(payload["event_ids"])
    parallelism = int(payload.get("parallelism", 1) or 1)
    parallelism = max(1, min(parallelism, 8))

    def delete_one(eid: str) -> dict[str, Any]:
        try:
            gcal = rt.gcal if parallelism == 1 else GCalClient(credentials=rt.credentials, google_api_calls=None)
            gcal.delete_event(calendar_id=calendar_id, event_id=eid, notify=notify)
            return {"event_id": eid, "ok": True}
        except Exception as exc:  # noqa: BLE001
            return {"event_id": eid, "ok": False, "error": {"message": str(exc)}}

    if parallelism == 1:
        results = [delete_one(eid) for eid in event_ids]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallelism) as ex:
            results = list(ex.map(delete_one, event_ids))

    deleted_count = sum(1 for r in results if r.get("ok") is True)
    failed_count = len(results) - deleted_count
    return {"results": results, "summary": {"deleted_count": deleted_count, "failed_count": failed_count}}
