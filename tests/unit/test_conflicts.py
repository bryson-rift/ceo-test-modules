from ceo_test_modules.gcal.scheduling import overlaps_any


def test_overlaps_any_detects_overlap() -> None:
    event = {
        "start": "2026-01-03T11:00:00-08:00",
        "end": "2026-01-03T12:00:00-08:00",
    }
    assert overlaps_any(
        event,
        start_rfc3339="2026-01-03T11:30:00-08:00",
        end_rfc3339="2026-01-03T12:30:00-08:00",
        time_zone="America/Los_Angeles",
    )


def test_overlaps_any_non_overlap() -> None:
    event = {
        "start": "2026-01-03T11:00:00-08:00",
        "end": "2026-01-03T12:00:00-08:00",
    }
    assert not overlaps_any(
        event,
        start_rfc3339="2026-01-03T12:00:00-08:00",
        end_rfc3339="2026-01-03T12:30:00-08:00",
        time_zone="America/Los_Angeles",
    )

