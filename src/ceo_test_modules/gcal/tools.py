from __future__ import annotations

import concurrent.futures
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ceo_test_modules.gcal.api import GCalClient
from ceo_test_modules.gcal.scheduling import suggest_slots


READ_TOOL_NAMES = {
    "gcal_list_events",
    "gcal_get_event",
    "gcal_search_events",
    "gcal_freebusy_query",
    "gcal_suggest_slots",
    "gcal_turn_control",
}
WRITE_TOOL_NAMES = {
    "gcal_create_event",
    "gcal_patch_event",
    "gcal_delete_event",
    "gcal_batch_delete_events",
}


def is_write_tool(name: str) -> bool:
    return name in WRITE_TOOL_NAMES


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
            "name": "gcal_suggest_slots",
            "description": "Suggest open slots in a window, obeying work constraints.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "calendar_id": {"type": "string"},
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
            "name": "gcal_patch_event",
            "description": "Patch (partial update) an event (normalized before/after).",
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
    gcal: GCalClient = field(init=False)

    def __post_init__(self) -> None:
        self.gcal = GCalClient(credentials=self.credentials, google_api_calls=self.google_api_calls)


def _calendar_id(rt: ToolRuntime, payload: dict[str, Any]) -> str:
    cid = payload.get("calendar_id")
    return cid if isinstance(cid, str) and cid else rt.default_calendar_id


def _time_zone(rt: ToolRuntime, payload: dict[str, Any]) -> str:
    tz = payload.get("time_zone")
    return tz if isinstance(tz, str) and tz else rt.default_time_zone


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
        "gcal_freebusy_query": lambda p: rt.gcal.freebusy_query(
            time_min_rfc3339=str(p["time_min_rfc3339"]),
            time_max_rfc3339=str(p["time_max_rfc3339"]),
            time_zone=p.get("time_zone"),
            items=list(p["items"]),
        ),
        "gcal_suggest_slots": lambda p: _tool_suggest_slots(rt, p),
        "gcal_create_event": lambda p: rt.gcal.create_event(
            calendar_id=_calendar_id(rt, p),
            summary=str(p["summary"]),
            start_rfc3339=str(p["start_rfc3339"]),
            end_rfc3339=str(p["end_rfc3339"]),
            time_zone=str(p["time_zone"]),
            description=p.get("description"),
            location=p.get("location"),
            attendees=p.get("attendees"),
            add_google_meet=bool(p.get("add_google_meet", False)),
            notify=p.get("notify"),
        ),
        "gcal_patch_event": lambda p: rt.gcal.patch_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            patch=dict(p["patch"]),
            notify=p.get("notify"),
        ),
        "gcal_delete_event": lambda p: rt.gcal.delete_event(
            calendar_id=_calendar_id(rt, p),
            event_id=str(p["event_id"]),
            notify=p.get("notify"),
        ),
        "gcal_batch_delete_events": lambda p: _tool_batch_delete(rt, p),
        "gcal_turn_control": lambda p: {
            "state": str(p.get("state") or ""),
            "follow_up_question": p.get("follow_up_question"),
            "suggested_quick_replies": p.get("suggested_quick_replies") if isinstance(p.get("suggested_quick_replies"), list) else [],
            "end_session": bool(p.get("end_session", False)),
        },
    }
    if name not in handlers:
        raise ValueError(f"Unknown tool: {name}")
    return handlers[name](payload)


def _tool_suggest_slots(rt: ToolRuntime, payload: dict[str, Any]) -> dict[str, Any]:
    calendar_id = _calendar_id(rt, payload)
    tz = _time_zone(rt, payload)
    fb = rt.gcal.freebusy_query(
        time_min_rfc3339=str(payload["window_start_rfc3339"]),
        time_max_rfc3339=str(payload["window_end_rfc3339"]),
        time_zone=tz,
        items=[{"id": calendar_id}],
    )
    calendars = fb.get("calendars", {})
    busy = []
    if isinstance(calendars, dict) and isinstance(calendars.get(calendar_id), dict):
        busy = calendars[calendar_id].get("busy", []) or []
    return suggest_slots(
        busy=list(busy) if isinstance(busy, list) else [],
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
