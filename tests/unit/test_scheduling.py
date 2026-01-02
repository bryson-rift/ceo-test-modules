from ceo_test_modules.gcal.scheduling import suggest_slots


def test_suggest_slots_respects_busy_and_workday() -> None:
    busy = [
        {"start": "2026-01-03T10:00:00-08:00", "end": "2026-01-03T11:00:00-08:00"},
        {"start": "2026-01-03T15:00:00-08:00", "end": "2026-01-03T15:30:00-08:00"},
    ]
    out = suggest_slots(
        busy=busy,
        window_start_rfc3339="2026-01-03T09:00:00-08:00",
        window_end_rfc3339="2026-01-03T17:00:00-08:00",
        duration_minutes=30,
        time_zone="America/Los_Angeles",
        workday_start="09:00",
        workday_end="17:00",
        lunch_start="12:00",
        lunch_end="13:00",
        workweek_days=["Sat"],  # 2026-01-03 is a Saturday
        max_suggestions=3,
    )
    assert len(out["suggested_slots"]) == 3
    first = out["suggested_slots"][0]
    assert first["start"].startswith("2026-01-03T09:00:00")
    assert first["end"].startswith("2026-01-03T09:30:00")


def test_suggest_slots_skips_lunch() -> None:
    out = suggest_slots(
        busy=[],
        window_start_rfc3339="2026-01-06T11:30:00-08:00",
        window_end_rfc3339="2026-01-06T14:00:00-08:00",
        duration_minutes=60,
        time_zone="America/Los_Angeles",
        workday_start="09:00",
        workday_end="17:00",
        lunch_start="12:00",
        lunch_end="13:00",
        workweek_days=["Tue"],
        max_suggestions=2,
    )
    assert len(out["suggested_slots"]) == 1
    assert out["suggested_slots"][0]["start"].startswith("2026-01-06T13:00:00")
