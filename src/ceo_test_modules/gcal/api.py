from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ceo_test_modules.gcal.normalize import normalize_event


def _notify_to_send_updates(notify: str | None) -> str | None:
    if notify in (None, ""):
        return None
    if notify in ("all", "externalOnly", "none"):
        return notify
    raise ValueError("notify must be one of: all, externalOnly, none")


@dataclass
class GoogleApiCall:
    endpoint: str
    params: dict[str, Any]
    response_metadata: dict[str, Any] | None = None
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"endpoint": self.endpoint, "params": self.params}
        if self.response_metadata is not None:
            out["response_metadata"] = self.response_metadata
        if self.error is not None:
            out["error"] = self.error
        return out


class GCalClient:
    def __init__(self, *, credentials: Any, google_api_calls: list[dict[str, Any]] | None = None):
        self._service = build("calendar", "v3", credentials=credentials, cache_discovery=False)
        self._google_api_calls = google_api_calls

    def _record(self, call: GoogleApiCall) -> None:
        if self._google_api_calls is None:
            return
        self._google_api_calls.append(call.to_dict())

    def list_events(
        self,
        *,
        calendar_id: str,
        time_min_rfc3339: str,
        time_max_rfc3339: str,
        q: str | None = None,
        max_results: int | None = None,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="events.list",
            params={
                "calendarId": calendar_id,
                "timeMin": time_min_rfc3339,
                "timeMax": time_max_rfc3339,
                "q": q,
                "maxResults": max_results,
                "pageToken": page_token,
                "singleEvents": True,
                "orderBy": "startTime",
                "conferenceDataVersion": 1,
            },
        )
        try:
            try:
                resp = (
                    self._service.events()
                    .list(
                        calendarId=calendar_id,
                        timeMin=time_min_rfc3339,
                        timeMax=time_max_rfc3339,
                        q=q,
                        maxResults=max_results,
                        pageToken=page_token,
                        singleEvents=True,
                        orderBy="startTime",
                        conferenceDataVersion=1,
                    )
                    .execute()
                )
            except TypeError:
                # Some older discovery docs / client versions don't expose conferenceDataVersion on events.list.
                call.params.pop("conferenceDataVersion", None)
                resp = (
                    self._service.events()
                    .list(
                        calendarId=calendar_id,
                        timeMin=time_min_rfc3339,
                        timeMax=time_max_rfc3339,
                        q=q,
                        maxResults=max_results,
                        pageToken=page_token,
                        singleEvents=True,
                        orderBy="startTime",
                    )
                    .execute()
                )
            items = resp.get("items", [])
            events = [normalize_event(e) for e in items if isinstance(e, Mapping)]
            call.response_metadata = {"items_count": len(events), "nextPageToken": resp.get("nextPageToken")}
            self._record(call)
            return {"events": events, "next_page_token": resp.get("nextPageToken")}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def get_event(self, *, calendar_id: str, event_id: str) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="events.get", params={"calendarId": calendar_id, "eventId": event_id, "conferenceDataVersion": 1}
        )
        try:
            try:
                resp = (
                    self._service.events()
                    .get(calendarId=calendar_id, eventId=event_id, conferenceDataVersion=1)
                    .execute()
                )
            except TypeError:
                call.params.pop("conferenceDataVersion", None)
                resp = self._service.events().get(calendarId=calendar_id, eventId=event_id).execute()
            event = normalize_event(resp) if isinstance(resp, Mapping) else normalize_event({})
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"event": event}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def get_event_raw(self, *, calendar_id: str, event_id: str) -> dict[str, Any]:
        call = GoogleApiCall(endpoint="events.get(raw)", params={"calendarId": calendar_id, "eventId": event_id})
        try:
            try:
                resp = (
                    self._service.events()
                    .get(calendarId=calendar_id, eventId=event_id, conferenceDataVersion=1)
                    .execute()
                )
            except TypeError:
                resp = self._service.events().get(calendarId=calendar_id, eventId=event_id).execute()
            call.response_metadata = {"ok": True}
            self._record(call)
            return dict(resp) if isinstance(resp, Mapping) else {}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def search_events(
        self,
        *,
        calendar_id: str,
        query_text: str,
        time_min_rfc3339: str | None = None,
        time_max_rfc3339: str | None = None,
        max_results: int | None = None,
    ) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="events.list(search)",
            params={
                "calendarId": calendar_id,
                "q": query_text,
                "timeMin": time_min_rfc3339,
                "timeMax": time_max_rfc3339,
                "maxResults": max_results,
                "singleEvents": True,
                "orderBy": "startTime",
                "conferenceDataVersion": 1,
            },
        )
        try:
            try:
                resp = (
                    self._service.events()
                    .list(
                        calendarId=calendar_id,
                        q=query_text,
                        timeMin=time_min_rfc3339,
                        timeMax=time_max_rfc3339,
                        maxResults=max_results,
                        singleEvents=True,
                        orderBy="startTime",
                        conferenceDataVersion=1,
                    )
                    .execute()
                )
            except TypeError:
                call.params.pop("conferenceDataVersion", None)
                resp = (
                    self._service.events()
                    .list(
                        calendarId=calendar_id,
                        q=query_text,
                        timeMin=time_min_rfc3339,
                        timeMax=time_max_rfc3339,
                        maxResults=max_results,
                        singleEvents=True,
                        orderBy="startTime",
                    )
                    .execute()
                )
            items = resp.get("items", [])
            matches = [normalize_event(e) for e in items if isinstance(e, Mapping)]
            call.response_metadata = {"items_count": len(matches)}
            self._record(call)
            return {"matches": matches, "match_count": len(matches)}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def freebusy_query(
        self,
        *,
        time_min_rfc3339: str,
        time_max_rfc3339: str,
        items: list[dict[str, str]],
        time_zone: str | None = None,
    ) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="freebusy.query",
            params={
                "timeMin": time_min_rfc3339,
                "timeMax": time_max_rfc3339,
                "timeZone": time_zone,
                "items": items,
            },
        )
        try:
            body: dict[str, Any] = {"timeMin": time_min_rfc3339, "timeMax": time_max_rfc3339, "items": items}
            if time_zone:
                body["timeZone"] = time_zone
            resp = self._service.freebusy().query(body=body).execute()
            call.response_metadata = {
                "calendars": list(resp.get("calendars", {}).keys())
                if isinstance(resp.get("calendars"), dict)
                else None
            }
            self._record(call)
            return resp
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def list_calendars(self) -> dict[str, Any]:
        call = GoogleApiCall(endpoint="calendarList.list", params={"minAccessRole": "reader"})
        try:
            resp = self._service.calendarList().list(minAccessRole="reader").execute()
            items = resp.get("items", [])
            calendars: list[dict[str, Any]] = []
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, Mapping):
                        continue
                    calendars.append(
                        {
                            "id": item.get("id") if isinstance(item.get("id"), str) else None,
                            "summary": item.get("summary") if isinstance(item.get("summary"), str) else None,
                            "primary": bool(item.get("primary")) if item.get("primary") is not None else False,
                            "time_zone": item.get("timeZone") if isinstance(item.get("timeZone"), str) else None,
                            "access_role": item.get("accessRole") if isinstance(item.get("accessRole"), str) else None,
                        }
                    )
            call.response_metadata = {"items_count": len(calendars), "nextPageToken": resp.get("nextPageToken")}
            self._record(call)
            return {"calendars": calendars, "next_page_token": resp.get("nextPageToken")}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def create_event(
        self,
        *,
        calendar_id: str,
        summary: str,
        start_rfc3339: str,
        end_rfc3339: str,
        time_zone: str,
        description: str | None = None,
        location: str | None = None,
        attendees: list[str] | None = None,
        add_google_meet: bool = False,
        notify: str | None = None,
    ) -> dict[str, Any]:
        send_updates = _notify_to_send_updates(notify)
        call = GoogleApiCall(
            endpoint="events.insert",
            params={
                "calendarId": calendar_id,
                "sendUpdates": send_updates,
                "conferenceDataVersion": 1 if add_google_meet else 0,
            },
        )
        try:
            body: dict[str, Any] = {
                "summary": summary,
                "start": {"dateTime": start_rfc3339, "timeZone": time_zone},
                "end": {"dateTime": end_rfc3339, "timeZone": time_zone},
            }
            if description:
                body["description"] = description
            if location:
                body["location"] = location
            if attendees:
                body["attendees"] = [{"email": e} for e in attendees]
            if add_google_meet:
                body["conferenceData"] = {
                    "createRequest": {"requestId": uuid.uuid4().hex, "conferenceSolutionKey": {"type": "hangoutsMeet"}}
                }

            try:
                resp = (
                    self._service.events()
                    .insert(
                        calendarId=calendar_id,
                        body=body,
                        sendUpdates=send_updates,
                        conferenceDataVersion=1 if add_google_meet else 0,
                    )
                    .execute()
                )
            except TypeError:
                # Some older discovery docs / client versions don't expose conferenceDataVersion on events.insert.
                call.params.pop("conferenceDataVersion", None)
                resp = self._service.events().insert(calendarId=calendar_id, body=body, sendUpdates=send_updates).execute()
            created = normalize_event(resp) if isinstance(resp, Mapping) else normalize_event({})
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"created_event": created}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def patch_event(
        self,
        *,
        calendar_id: str,
        event_id: str,
        patch: dict[str, Any],
        notify: str | None = None,
        conference_data_version: int | None = None,
    ) -> dict[str, Any]:
        send_updates = _notify_to_send_updates(notify)
        call = GoogleApiCall(
            endpoint="events.patch",
            params={
                "calendarId": calendar_id,
                "eventId": event_id,
                "sendUpdates": send_updates,
                "conferenceDataVersion": conference_data_version,
            },
        )
        try:
            try:
                before_resp = (
                    self._service.events()
                    .get(calendarId=calendar_id, eventId=event_id, conferenceDataVersion=1)
                    .execute()
                )
            except TypeError:
                before_resp = self._service.events().get(calendarId=calendar_id, eventId=event_id).execute()
            before = normalize_event(before_resp) if isinstance(before_resp, Mapping) else normalize_event({})
            patch_kwargs: dict[str, Any] = {
                "calendarId": calendar_id,
                "eventId": event_id,
                "body": patch,
                "sendUpdates": send_updates,
            }
            if conference_data_version is not None:
                patch_kwargs["conferenceDataVersion"] = conference_data_version
            try:
                after_resp = self._service.events().patch(**patch_kwargs).execute()
            except TypeError:
                # Some older discovery docs / client versions don't expose conferenceDataVersion on events.patch.
                patch_kwargs.pop("conferenceDataVersion", None)
                call.params.pop("conferenceDataVersion", None)
                after_resp = self._service.events().patch(**patch_kwargs).execute()
            after = normalize_event(after_resp) if isinstance(after_resp, Mapping) else normalize_event({})
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"before": before, "after": after}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def add_google_meet(
        self,
        *,
        calendar_id: str,
        event_id: str,
        notify: str | None = None,
    ) -> dict[str, Any]:
        """
        Add Google Meet conferencing to an existing event.
        This must use conferenceDataVersion=1 and a createRequest with a unique requestId.
        """
        patch = {
            "conferenceData": {
                "createRequest": {
                    "requestId": uuid.uuid4().hex,
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            }
        }
        return self.patch_event(
            calendar_id=calendar_id,
            event_id=event_id,
            patch=patch,
            notify=notify,
            conference_data_version=1,
        )

    def delete_event(
        self,
        *,
        calendar_id: str,
        event_id: str,
        notify: str | None = None,
    ) -> dict[str, Any]:
        send_updates = _notify_to_send_updates(notify)
        call = GoogleApiCall(
            endpoint="events.delete",
            params={"calendarId": calendar_id, "eventId": event_id, "sendUpdates": send_updates},
        )
        try:
            self._service.events().delete(calendarId=calendar_id, eventId=event_id, sendUpdates=send_updates).execute()
            call.response_metadata = {"deleted": True}
            self._record(call)
            return {"deleted": True, "event_id": event_id}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise
