from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class BusyInterval:
    start: dt.datetime
    end: dt.datetime


def _parse_dt(value: str, *, time_zone: str) -> dt.datetime:
    tz = ZoneInfo(time_zone)
    d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=tz)
    return d.astimezone(tz)


def parse_freebusy_intervals(freebusy_response: dict[str, Any], *, calendar_id: str, time_zone: str) -> list[BusyInterval]:
    calendars = freebusy_response.get("calendars")
    if not isinstance(calendars, dict):
        return []
    cal = calendars.get(calendar_id)
    if not isinstance(cal, dict):
        return []
    busy = cal.get("busy")
    if not isinstance(busy, list):
        return []
    out: list[BusyInterval] = []
    for b in busy:
        if not isinstance(b, dict):
            continue
        s = b.get("start")
        e = b.get("end")
        if not isinstance(s, str) or not isinstance(e, str):
            continue
        try:
            out.append(BusyInterval(start=_parse_dt(s, time_zone=time_zone), end=_parse_dt(e, time_zone=time_zone)))
        except Exception:  # noqa: BLE001
            continue
    out.sort(key=lambda x: (x.start, x.end))
    return out


def _overlaps(a_start: dt.datetime, a_end: dt.datetime, b: BusyInterval) -> bool:
    return a_start < b.end and a_end > b.start


def _ceil_minutes(value: dt.datetime, *, minutes: int) -> dt.datetime:
    minutes = max(1, int(minutes))
    epoch = int(value.timestamp())
    step = minutes * 60
    ceiled = ((epoch + step - 1) // step) * step
    return dt.datetime.fromtimestamp(ceiled, tz=value.tzinfo)


def next_free_start(
    *,
    desired_start: dt.datetime,
    duration_minutes: int,
    busy: list[BusyInterval],
    stride_minutes: int,
) -> dt.datetime:
    duration = dt.timedelta(minutes=max(1, int(duration_minutes)))
    start = desired_start
    for _ in range(2000):
        end = start + duration
        blockers = [b for b in busy if _overlaps(start, end, b)]
        if not blockers:
            return start
        latest_end = max(b.end for b in blockers)
        start = _ceil_minutes(latest_end, minutes=max(1, int(stride_minutes)))
    return start


def suggest_slots(
    *,
    desired_start_rfc3339: str,
    duration_minutes: int,
    busy: list[BusyInterval],
    time_zone: str,
    stride_minutes: int = 15,
    max_candidates: int = 3,
) -> list[tuple[str, str]]:
    tz = ZoneInfo(time_zone)
    desired = _parse_dt(desired_start_rfc3339, time_zone=time_zone).astimezone(tz)
    duration = dt.timedelta(minutes=max(1, int(duration_minutes)))
    stride = dt.timedelta(minutes=max(1, int(stride_minutes)))

    slots: list[tuple[str, str]] = []
    start = desired
    for _ in range(max(1, min(int(max_candidates), 20))):
        start = next_free_start(desired_start=start, duration_minutes=duration_minutes, busy=busy, stride_minutes=stride_minutes)
        end = start + duration
        slots.append((start.isoformat(), end.isoformat()))
        start = start + stride
    return slots

