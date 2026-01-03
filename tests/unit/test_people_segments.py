from __future__ import annotations

import datetime as dt

from ceo_test_modules.people.segments import segment_members, segment_summary


def test_segments_carbon_and_recency() -> None:
    store_data = {
        "people": {
            "a@carbonrobotics.com": {
                "email": "a@carbonrobotics.com",
                "last_calendar_seen_at": "2026-01-01T00:00:00Z",
            },
            "b@example.com": {
                "email": "b@example.com",
                "last_calendar_seen_at": "2025-09-01T00:00:00Z",
            },
            "c@carbonrobotics.com": {
                "email": "c@carbonrobotics.com",
            },
        }
    }

    summary = segment_summary(store_data=store_data, domain="carbonrobotics.com")
    assert summary["carbon_employees"] == 2

    seg = segment_members(store_data=store_data, segment="carbon_employees", domain="carbonrobotics.com")
    assert len(seg.people) == 2

    # Force a fixed "now" by calling the bucketed segment directly via segment_members (uses real now),
    # so just validate that the "unknown" bucket includes the missing timestamp.
    unknown = segment_members(store_data=store_data, segment="recency_unknown", domain="carbonrobotics.com")
    assert any(p.get("email") == "c@carbonrobotics.com" for p in unknown.people)

