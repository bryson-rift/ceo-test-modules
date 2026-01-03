# Google Calendar Capabilities (Tool Roadmap)

This document tracks what the Calendar API can express on an Event and how we intend to expose it as deterministic tools for the CEO calendar assistant.

## Current (implemented)
- List events: `gcal_list_events`
- Get event: `gcal_get_event`
- Search events: `gcal_search_events`
- Free/busy: `gcal_freebusy_query`
- List calendars: `gcal_list_calendars`
- Suggest slots (deterministic): `gcal_suggest_slots`
- Check conflicts (deterministic): `gcal_check_conflicts`
- Create event: `gcal_create_event` (defaults to add Google Meet unless explicitly disabled)
- Batch create events: `gcal_batch_create_events`
- Add Google Meet: `gcal_add_google_meet`
- Add attendees: `gcal_add_attendees`
- Set reminder: `gcal_set_reminder`
- Set visibility: `gcal_set_visibility`
- Set title: `gcal_set_title`
- Set description: `gcal_set_description`
- Set location: `gcal_set_location`
- Set transparency: `gcal_set_transparency`
- Set color: `gcal_set_color`
- Set guest permissions: `gcal_set_guest_permissions`
- Send standard attendee notifications: `gcal_notify_attendees` (no custom email body; triggers Google Calendar update email)
- Patch event: `gcal_patch_event`
- Batch patch events: `gcal_batch_patch_events`
- Delete event: `gcal_delete_event`
- Batch delete: `gcal_batch_delete_events`
- People (contacts + local cache): `people_search`, `people_sync_contacts` (not org directory; requires People API scopes if enabled)
- People ("Other contacts" + local cache): `people_search_other_contacts`, `people_sync_other_contacts` (auto-saved recipients; requires `contacts.other.readonly`)
- People cache status: `people_status`

## Event fields (high-level)
These are common Google Calendar Event fields we can expose safely (not exhaustive):
- Identity: `id`, `iCalUID`, `status`, `htmlLink`
- Timing: `start`, `end`, `timeZone` (all-day vs dateTime)
- Text: `summary`, `description`, `location`
- People: `organizer`, `creator`, `attendees[]`
- Visibility/behavior: `visibility`, `transparency`, `guestsCanInviteOthers`, `guestsCanModify`, `guestsCanSeeOtherGuests`
- Reminders: `reminders.useDefault`, `reminders.overrides[]`
- Recurrence: `recurrence[]`, `recurringEventId`, instance vs series updates
- Conferencing: `conferenceData` (Meet links) + `hangoutLink`
- Conferencing reads: we request `conferenceDataVersion=1` so Meet entry points are available when present.
- Meet dial-in: when present, phone entry points are normalized onto events as `meet_dial_in[]` (phone URI + optional PIN/access code).
- Metadata: `colorId`, `extendedProperties`, `source`

## Recommended next deterministic tools
### Safer updates (typed helpers)
Rather than letting the model emit arbitrary `patch` payloads, add typed tools:
- `gcal_remove_attendees` (remove one or more emails; preserve others)
- `gcal_set_reminders` (set multiple overrides or revert to default)
- `gcal_set_recurrence` (create/update recurrence rules safely)
- `gcal_set_time` (typed start/end update with conflict check hints)
- `gcal_set_conference` (typed conferencing controls beyond Meet link creation, if needed)

### Batch + planning helpers
To reduce repeated confirmations and improve reliability:
- `gcal_plan_cascade_reschedule` (deterministic plan output; model only confirms/explains)

### Calendar resources / rooms
If the domain uses resource calendars (rooms/equipment):
- `gcal_find_resource` (search by summary/location)
- `gcal_check_resource_freebusy` (freebusy with multiple items)

### “Find a time”
We already have primitives (`freebusy_query` + `suggest_slots`). To make this robust:
- `gcal_suggest_slots` supports a multi-calendar mode via `items=[...]` (union-busy across calendars so suggested slots work for all checked items).
- If any calendars are unavailable (permissions/sharing), `gcal_suggest_slots` returns `unavailable_calendars[]` so the assistant can ask how to proceed.

## Scopes to consider
- `https://www.googleapis.com/auth/calendar` (read/write events)
- `https://www.googleapis.com/auth/calendar.events` (events only; narrower)
- `https://www.googleapis.com/auth/calendar.readonly` (read-only)
