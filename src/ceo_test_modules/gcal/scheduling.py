from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo


WEEKDAY_TO_INT = {
    "Mon": 0,
    "Tue": 1,
    "Wed": 2,
    "Thu": 3,
    "Fri": 4,
    "Sat": 5,
    "Sun": 6,
}


def parse_rfc3339_datetime(value: str) -> dt.datetime:
    value = value.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("Expected RFC3339 datetime with timezone offset")
    return parsed


def parse_event_time(value: str, *, time_zone: str, is_end: bool) -> dt.datetime:
    tz = ZoneInfo(time_zone)
    v = value.strip()
    if "T" in v:
        return parse_rfc3339_datetime(v).astimezone(tz)
    d = dt.date.fromisoformat(v)
    t = dt.time(0, 0)
    if is_end:
        return dt.datetime.combine(d, t, tzinfo=tz)
    return dt.datetime.combine(d, t, tzinfo=tz)


def event_normalized_interval(event: dict[str, object], *, time_zone: str) -> Interval | None:
    start_s = event.get("start")
    end_s = event.get("end")
    if not isinstance(start_s, str) or not isinstance(end_s, str):
        return None
    start = parse_event_time(start_s, time_zone=time_zone, is_end=False)
    end = parse_event_time(end_s, time_zone=time_zone, is_end=True)
    if end <= start:
        return None
    return Interval(start=start, end=end)


def overlaps_any(event: dict[str, object], *, start_rfc3339: str, end_rfc3339: str, time_zone: str) -> bool:
    tz = ZoneInfo(time_zone)
    window_start = parse_rfc3339_datetime(start_rfc3339).astimezone(tz)
    window_end = parse_rfc3339_datetime(end_rfc3339).astimezone(tz)
    interval = event_normalized_interval(event, time_zone=time_zone)
    if interval is None:
        return False
    return interval.start < window_end and window_start < interval.end


def parse_hhmm(value: str) -> dt.time:
    value = value.strip()
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError("Expected HH:MM")
    return dt.time(hour=int(parts[0]), minute=int(parts[1]))


def _coerce_workweek_days(workweek_days: list[str] | None) -> set[int]:
    if not workweek_days:
        return {0, 1, 2, 3, 4}
    out: set[int] = set()
    for day in workweek_days:
        if day not in WEEKDAY_TO_INT:
            raise ValueError(f"Invalid weekday: {day} (expected one of {sorted(WEEKDAY_TO_INT.keys())})")
        out.add(WEEKDAY_TO_INT[day])
    return out


@dataclass(frozen=True)
class Interval:
    start: dt.datetime
    end: dt.datetime

    def clamp(self, *, start: dt.datetime, end: dt.datetime) -> "Interval | None":
        s = max(self.start, start)
        e = min(self.end, end)
        if e <= s:
            return None
        return Interval(start=s, end=e)


def merge_intervals(intervals: list[Interval]) -> list[Interval]:
    if not intervals:
        return []
    intervals_sorted = sorted(intervals, key=lambda i: i.start)
    merged: list[Interval] = [intervals_sorted[0]]
    for current in intervals_sorted[1:]:
        prev = merged[-1]
        if current.start <= prev.end:
            merged[-1] = Interval(start=prev.start, end=max(prev.end, current.end))
        else:
            merged.append(current)
    return merged


def suggest_slots(
    *,
    busy: list[dict[str, str]],
    window_start_rfc3339: str,
    window_end_rfc3339: str,
    duration_minutes: int,
    time_zone: str,
    workday_start: str | None = None,
    workday_end: str | None = None,
    lunch_start: str | None = None,
    lunch_end: str | None = None,
    workweek_days: list[str] | None = None,
    buffer_minutes: int = 0,
    max_suggestions: int = 5,
) -> dict[str, object]:
    if duration_minutes <= 0:
        raise ValueError("duration_minutes must be > 0")
    if max_suggestions <= 0:
        raise ValueError("max_suggestions must be > 0")

    tz = ZoneInfo(time_zone)
    window_start = parse_rfc3339_datetime(window_start_rfc3339).astimezone(tz)
    window_end = parse_rfc3339_datetime(window_end_rfc3339).astimezone(tz)
    if window_end <= window_start:
        raise ValueError("window_end must be after window_start")

    wd_start = parse_hhmm(workday_start) if workday_start else dt.time(9, 0)
    wd_end = parse_hhmm(workday_end) if workday_end else dt.time(17, 0)
    l_start = parse_hhmm(lunch_start) if lunch_start else None
    l_end = parse_hhmm(lunch_end) if lunch_end else None
    allowed_days = _coerce_workweek_days(workweek_days)

    duration = dt.timedelta(minutes=duration_minutes)
    buffer_delta = dt.timedelta(minutes=max(0, buffer_minutes))

    busy_intervals: list[Interval] = []
    for item in busy:
        start_s = item.get("start")
        end_s = item.get("end")
        if not start_s or not end_s:
            continue
        b_start = parse_rfc3339_datetime(start_s).astimezone(tz)
        b_end = parse_rfc3339_datetime(end_s).astimezone(tz)
        if b_end <= b_start:
            continue
        busy_intervals.append(Interval(start=b_start - buffer_delta, end=b_end + buffer_delta))
    busy_merged = merge_intervals(busy_intervals)

    suggested: list[dict[str, str]] = []

    current_day = window_start.date()
    end_day = window_end.date()
    one_day = dt.timedelta(days=1)

    while current_day <= end_day and len(suggested) < max_suggestions:
        day_start_dt = dt.datetime.combine(current_day, dt.time(0, 0), tzinfo=tz)
        day_end_dt = day_start_dt + one_day
        day_window_start = max(window_start, day_start_dt)
        day_window_end = min(window_end, day_end_dt)

        if day_window_end <= day_window_start:
            current_day = (day_start_dt + one_day).date()
            continue

        if day_start_dt.weekday() not in allowed_days:
            current_day = (day_start_dt + one_day).date()
            continue

        work_start_dt = dt.datetime.combine(current_day, wd_start, tzinfo=tz)
        work_end_dt = dt.datetime.combine(current_day, wd_end, tzinfo=tz)
        work_start_dt = max(work_start_dt, day_window_start)
        work_end_dt = min(work_end_dt, day_window_end)
        if work_end_dt <= work_start_dt:
            current_day = (day_start_dt + one_day).date()
            continue

        segments: list[Interval] = [Interval(start=work_start_dt, end=work_end_dt)]
        if l_start and l_end:
            lunch_start_dt = dt.datetime.combine(current_day, l_start, tzinfo=tz)
            lunch_end_dt = dt.datetime.combine(current_day, l_end, tzinfo=tz)
            if lunch_end_dt > lunch_start_dt:
                before = Interval(start=work_start_dt, end=lunch_start_dt).clamp(
                    start=work_start_dt, end=work_end_dt
                )
                after = Interval(start=lunch_end_dt, end=work_end_dt).clamp(start=work_start_dt, end=work_end_dt)
                segments = [s for s in (before, after) if s is not None]

        for segment in segments:
            if len(suggested) >= max_suggestions:
                break

            pointer = segment.start
            for b in busy_merged:
                b_clamped = b.clamp(start=segment.start, end=segment.end)
                if b_clamped is None:
                    continue
                if b_clamped.start <= pointer:
                    pointer = max(pointer, b_clamped.end)
                    continue

                while pointer + duration <= min(b_clamped.start, segment.end) and len(suggested) < max_suggestions:
                    slot_start = pointer
                    slot_end = slot_start + duration
                    suggested.append({"start": slot_start.isoformat(), "end": slot_end.isoformat()})
                    pointer = slot_end

                pointer = max(pointer, b_clamped.end)
                if pointer >= segment.end:
                    break

            while pointer + duration <= segment.end and len(suggested) < max_suggestions:
                slot_start = pointer
                slot_end = slot_start + duration
                suggested.append({"start": slot_start.isoformat(), "end": slot_end.isoformat()})
                pointer = slot_end

        current_day = (day_start_dt + one_day).date()

    return {
        "suggested_slots": suggested,
        "rationale": {
            "time_zone": time_zone,
            "workday_start": wd_start.strftime("%H:%M"),
            "workday_end": wd_end.strftime("%H:%M"),
            "lunch_start": l_start.strftime("%H:%M") if l_start else None,
            "lunch_end": l_end.strftime("%H:%M") if l_end else None,
            "workweek_days": sorted([k for k, v in WEEKDAY_TO_INT.items() if v in allowed_days], key=lambda d: WEEKDAY_TO_INT[d]),
            "buffer_minutes": max(0, buffer_minutes),
            "max_suggestions": max_suggestions,
        },
    }
