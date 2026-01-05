from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from ceo_test_modules.workflows.slots import BusyInterval, suggest_slots


def test_suggest_slots_skips_busy() -> None:
    tz = ZoneInfo("America/Los_Angeles")
    busy = [
        BusyInterval(
            start=dt.datetime(2026, 1, 1, 10, 0, tzinfo=tz),
            end=dt.datetime(2026, 1, 1, 11, 0, tzinfo=tz),
        )
    ]
    slots = suggest_slots(
        desired_start_rfc3339="2026-01-01T10:15:00-08:00",
        duration_minutes=30,
        busy=busy,
        time_zone="America/Los_Angeles",
        stride_minutes=15,
        max_candidates=1,
    )
    assert slots[0][0].startswith("2026-01-01T11:00:00")

