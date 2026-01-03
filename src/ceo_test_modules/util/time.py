from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo


def iso_to_utc_z(value: str, *, default_time_zone: str) -> str:
    """
    Convert an ISO/RFC3339-like date or datetime string to UTC "Z" format.

    Accepts:
    - YYYY-MM-DD (treated as 00:00:00 in default_time_zone)
    - RFC3339 with offset (converted to UTC)
    - ISO datetime without offset (treated as default_time_zone)
    """
    v = value.strip()
    if not v:
        raise ValueError("empty datetime")

    if len(v) == 10 and v[4] == "-" and v[7] == "-":
        day = dt.date.fromisoformat(v)
        parsed = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ZoneInfo(default_time_zone))
    else:
        if v.endswith("Z"):
            v = v[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(v)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=ZoneInfo(default_time_zone))

    utc = parsed.astimezone(dt.timezone.utc)
    return utc.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def ensure_rfc3339_datetime(value: str, *, time_zone: str) -> str:
    """
    Accepts:
    - RFC3339 with offset, e.g. 2026-01-03T11:00:00-08:00
    - RFC3339 with Z, e.g. 2026-01-03T19:00:00Z
    - ISO datetime without offset, e.g. 2026-01-03T11:00:00 (treated as local time_zone)
    Returns RFC3339 with offset.
    """
    v = value.strip()
    if not v:
        raise ValueError("empty datetime")

    if v.endswith("Z"):
        v = v[:-1] + "+00:00"

    parsed = dt.datetime.fromisoformat(v)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(time_zone))

    return parsed.isoformat(timespec="seconds")


def coerce_google_event_datetime_dict(value: object, *, default_time_zone: str) -> object:
    """
    If `value` looks like Google's {"dateTime": "...", "timeZone": "..."} dict,
    ensure dateTime is RFC3339 with offset.
    """
    if isinstance(value, str) and value.strip():
        # Allow shorthand patches like {"start": "2026-01-03T11:00:00-08:00"} by
        # converting to Google's expected object form.
        return coerce_google_event_datetime_dict(
            {"dateTime": value.strip(), "timeZone": default_time_zone},
            default_time_zone=default_time_zone,
        )
    if not isinstance(value, dict):
        return value
    date_time = value.get("dateTime")
    tz = value.get("timeZone") or default_time_zone
    if isinstance(date_time, str) and isinstance(tz, str) and tz:
        value = dict(value)
        value["dateTime"] = ensure_rfc3339_datetime(date_time, time_zone=tz)
        value["timeZone"] = tz
    return value
