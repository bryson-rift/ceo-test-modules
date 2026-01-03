from __future__ import annotations

from collections.abc import Mapping


def _first_video_entry_point(conference_data: object) -> str | None:
    if not isinstance(conference_data, Mapping):
        return None
    entry_points = conference_data.get("entryPoints")
    if not isinstance(entry_points, list):
        return None
    for entry_point in entry_points:
        if not isinstance(entry_point, Mapping):
            continue
        if entry_point.get("entryPointType") == "video":
            uri = entry_point.get("uri")
            if isinstance(uri, str) and uri:
                return uri
    return None


def _dial_in_entry_points(conference_data: object) -> list[dict[str, object]]:
    if not isinstance(conference_data, Mapping):
        return []
    entry_points = conference_data.get("entryPoints")
    if not isinstance(entry_points, list):
        return []
    out: list[dict[str, object]] = []
    for entry_point in entry_points:
        if not isinstance(entry_point, Mapping):
            continue
        if entry_point.get("entryPointType") != "phone":
            continue
        uri = entry_point.get("uri")
        if not isinstance(uri, str) or not uri:
            continue
        label = entry_point.get("label")
        pin = entry_point.get("pin")
        access_code = entry_point.get("accessCode")
        out.append(
            {
                "uri": uri,
                "label": label if isinstance(label, str) else None,
                "pin": pin if isinstance(pin, str) else None,
                "access_code": access_code if isinstance(access_code, str) else None,
            }
        )
    return out


def normalize_event(event: Mapping[str, object]) -> dict[str, object]:
    start_obj = event.get("start") if isinstance(event.get("start"), Mapping) else {}
    end_obj = event.get("end") if isinstance(event.get("end"), Mapping) else {}

    start = None
    if isinstance(start_obj, Mapping):
        start = start_obj.get("dateTime") or start_obj.get("date")
    end = None
    if isinstance(end_obj, Mapping):
        end = end_obj.get("dateTime") or end_obj.get("date")

    time_zone = None
    if isinstance(start_obj, Mapping):
        time_zone = start_obj.get("timeZone")
    if not time_zone and isinstance(event.get("timeZone"), str):
        time_zone = event.get("timeZone")

    attendees_out: list[dict[str, object]] = []
    attendees = event.get("attendees")
    if isinstance(attendees, list):
        for attendee in attendees:
            if not isinstance(attendee, Mapping):
                continue
            email = attendee.get("email")
            response_status = attendee.get("responseStatus")
            attendees_out.append(
                {
                    "email": email if isinstance(email, str) else None,
                    "response_status": response_status if isinstance(response_status, str) else None,
                }
            )

    organizer_email = None
    organizer = event.get("organizer")
    if isinstance(organizer, Mapping):
        email = organizer.get("email")
        if isinstance(email, str):
            organizer_email = email

    meet_link = None
    hangout_link = event.get("hangoutLink")
    if isinstance(hangout_link, str) and hangout_link:
        meet_link = hangout_link
    if not meet_link:
        meet_link = _first_video_entry_point(event.get("conferenceData"))

    dial_in = _dial_in_entry_points(event.get("conferenceData"))

    return {
        "id": event.get("id") if isinstance(event.get("id"), str) else None,
        "summary": event.get("summary") if isinstance(event.get("summary"), str) else None,
        "start": start if isinstance(start, str) else None,
        "end": end if isinstance(end, str) else None,
        "time_zone": time_zone if isinstance(time_zone, str) else None,
        "status": event.get("status") if isinstance(event.get("status"), str) else None,
        "location": event.get("location") if isinstance(event.get("location"), str) else None,
        "organizer_email": organizer_email,
        "attendees": attendees_out,
        "html_link": event.get("htmlLink") if isinstance(event.get("htmlLink"), str) else None,
        "meet_link": meet_link,
        "meet_dial_in": dial_in,
        "recurring_event_id": event.get("recurringEventId")
        if isinstance(event.get("recurringEventId"), str)
        else None,
        "ical_uid": event.get("iCalUID") if isinstance(event.get("iCalUID"), str) else None,
        "updated": event.get("updated") if isinstance(event.get("updated"), str) else None,
    }
