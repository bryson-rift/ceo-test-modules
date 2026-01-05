from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from zoneinfo import ZoneInfo


TEST_EMAILS = {"bryson@carbonrobotics.com", "bryson96790@gmail.com"}


def normalize_emails(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        s = (v or "").strip().lower()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


def enforce_test_recipients(emails: list[str], *, allow_non_test: bool) -> None:
    if allow_non_test:
        return
    bad = [e for e in emails if e.lower() not in TEST_EMAILS]
    if bad:
        raise ValueError(f"Non-test recipients blocked: {', '.join(bad)}")


@dataclass(frozen=True)
class TimeWindow:
    start_rfc3339: str
    end_rfc3339: str


def compute_time_window(
    *,
    time_zone: str,
    start_rfc3339: str | None,
    in_minutes: int | None,
    duration_minutes: int,
) -> TimeWindow:
    tz = ZoneInfo(time_zone)
    duration_minutes = max(1, int(duration_minutes))

    if start_rfc3339 and in_minutes:
        raise ValueError("Provide only one of start_rfc3339 or in_minutes")

    if start_rfc3339:
        try:
            start_dt = dt.datetime.fromisoformat(start_rfc3339.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Invalid start_rfc3339") from exc
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=tz)
        start_local = start_dt.astimezone(tz)
    else:
        mins = int(in_minutes or 0)
        if mins < 0:
            raise ValueError("in_minutes must be >= 0")
        start_local = dt.datetime.now(tz=tz) + dt.timedelta(minutes=mins)

    end_local = start_local + dt.timedelta(minutes=duration_minutes)
    return TimeWindow(start_rfc3339=start_local.isoformat(), end_rfc3339=end_local.isoformat())


def format_meeting_time_human(*, start_rfc3339: str, end_rfc3339: str, time_zone: str) -> str:
    tz = ZoneInfo(time_zone)
    start_dt = dt.datetime.fromisoformat(start_rfc3339.replace("Z", "+00:00"))
    end_dt = dt.datetime.fromisoformat(end_rfc3339.replace("Z", "+00:00"))
    if start_dt.tzinfo is None:
        start_dt = start_dt.replace(tzinfo=tz)
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=tz)
    start_local = start_dt.astimezone(tz)
    end_local = end_dt.astimezone(tz)
    return f"{start_local.strftime('%a %b %d, %Y %I:%M %p')} – {end_local.strftime('%I:%M %p %Z')}"

