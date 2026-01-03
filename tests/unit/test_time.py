from ceo_test_modules.util.time import ensure_rfc3339_datetime


def test_ensure_rfc3339_datetime_adds_offset_from_timezone() -> None:
    out = ensure_rfc3339_datetime("2026-01-03T11:00:00", time_zone="America/Los_Angeles")
    assert out == "2026-01-03T11:00:00-08:00"


def test_ensure_rfc3339_datetime_handles_z() -> None:
    out = ensure_rfc3339_datetime("2026-01-03T19:00:00Z", time_zone="America/Los_Angeles")
    assert out == "2026-01-03T19:00:00+00:00"

