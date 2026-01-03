from ceo_test_modules.gcal.normalize import normalize_event


def test_normalize_event_datetime_and_attendees_and_meet() -> None:
    raw = {
        "id": "abc123",
        "summary": "Standup",
        "start": {"dateTime": "2026-01-03T09:00:00-08:00", "timeZone": "America/Los_Angeles"},
        "end": {"dateTime": "2026-01-03T09:15:00-08:00", "timeZone": "America/Los_Angeles"},
        "status": "confirmed",
        "location": "Zoom",
        "organizer": {"email": "me@example.com"},
        "attendees": [{"email": "a@example.com", "responseStatus": "accepted"}],
        "htmlLink": "https://calendar.google.com/event?eid=abc123",
        "conferenceData": {
            "entryPoints": [
                {"entryPointType": "video", "uri": "https://meet.google.com/xyz"},
                {
                    "entryPointType": "phone",
                    "uri": "tel:+1-650-555-1234",
                    "label": "+1 650-555-1234",
                    "pin": "123456789",
                    "accessCode": "123456",
                },
            ]
        },
        "updated": "2026-01-02T10:00:00Z",
    }
    out = normalize_event(raw)
    assert out["id"] == "abc123"
    assert out["start"] == "2026-01-03T09:00:00-08:00"
    assert out["end"] == "2026-01-03T09:15:00-08:00"
    assert out["time_zone"] == "America/Los_Angeles"
    assert out["organizer_email"] == "me@example.com"
    assert out["attendees"] == [{"email": "a@example.com", "response_status": "accepted"}]
    assert out["meet_link"] == "https://meet.google.com/xyz"
    assert out["meet_dial_in"] == [
        {"uri": "tel:+1-650-555-1234", "label": "+1 650-555-1234", "pin": "123456789", "access_code": "123456"}
    ]


def test_normalize_event_all_day() -> None:
    raw = {
        "id": "allday1",
        "summary": "Vacation",
        "start": {"date": "2026-01-03"},
        "end": {"date": "2026-01-04"},
    }
    out = normalize_event(raw)
    assert out["start"] == "2026-01-03"
    assert out["end"] == "2026-01-04"
