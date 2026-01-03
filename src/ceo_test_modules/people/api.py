from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ceo_test_modules.people.normalize import normalize_person_contact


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


class PeopleClient:
    def __init__(self, *, credentials: Any, google_api_calls: list[dict[str, Any]] | None = None):
        self._service = build("people", "v1", credentials=credentials, cache_discovery=False)
        self._google_api_calls = google_api_calls

    def _record(self, call: GoogleApiCall) -> None:
        if self._google_api_calls is None:
            return
        self._google_api_calls.append(call.to_dict())

    def search_contacts(self, *, query_text: str, page_size: int = 10) -> dict[str, Any]:
        """
        Search the authenticated user's contacts via People API.
        This is NOT an org-wide directory search.
        """
        page_size = max(1, min(int(page_size), 30))
        call = GoogleApiCall(
            endpoint="people.people.searchContacts",
            params={"query": query_text, "readMask": "names,emailAddresses", "pageSize": page_size},
        )
        try:
            resp = (
                self._service.people()
                .searchContacts(query=query_text, readMask="names,emailAddresses", pageSize=page_size)
                .execute()
            )
            results = resp.get("results", [])
            matches: list[dict[str, Any]] = []
            if isinstance(results, list):
                for r in results:
                    if not isinstance(r, Mapping):
                        continue
                    person = r.get("person")
                    if isinstance(person, Mapping):
                        matches.append(normalize_person_contact(person, source="contacts"))
            call.response_metadata = {"items_count": len(matches)}
            self._record(call)
            # Only return entries with an email; this keeps it usable for scheduling.
            filtered = [m for m in matches if isinstance(m.get("email"), str) and m.get("email")]
            return {"matches": filtered, "match_count": len(filtered)}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def list_my_contacts(self, *, page_size: int = 100, page_token: str | None = None) -> dict[str, Any]:
        """
        List the authenticated user's connections (contacts).
        """
        page_size = max(1, min(int(page_size), 200))
        call = GoogleApiCall(
            endpoint="people.people.connections.list",
            params={
                "resourceName": "people/me",
                "personFields": "names,emailAddresses",
                "pageSize": page_size,
                "pageToken": page_token,
            },
        )
        try:
            resp = (
                self._service.people()
                .connections()
                .list(
                    resourceName="people/me",
                    personFields="names,emailAddresses",
                    pageSize=page_size,
                    pageToken=page_token,
                )
                .execute()
            )
            connections = resp.get("connections", [])
            people: list[dict[str, Any]] = []
            if isinstance(connections, list):
                for p in connections:
                    if isinstance(p, Mapping):
                        people.append(normalize_person_contact(p, source="contacts"))
            filtered = [m for m in people if isinstance(m.get("email"), str) and m.get("email")]
            call.response_metadata = {"items_count": len(filtered), "nextPageToken": resp.get("nextPageToken")}
            self._record(call)
            return {"people": filtered, "next_page_token": resp.get("nextPageToken")}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def list_other_contacts(self, *, page_size: int = 100, page_token: str | None = None) -> dict[str, Any]:
        """
        List the authenticated user's "Other contacts" (auto-saved recipients).
        Requires scope: https://www.googleapis.com/auth/contacts.other.readonly
        """
        page_size = max(1, min(int(page_size), 200))
        call = GoogleApiCall(
            endpoint="people.otherContacts.list",
            params={
                "readMask": "names,emailAddresses",
                "pageSize": page_size,
                "pageToken": page_token,
            },
        )
        try:
            resp = (
                self._service.otherContacts()
                .list(readMask="names,emailAddresses", pageSize=page_size, pageToken=page_token)
                .execute()
            )
            other_contacts = resp.get("otherContacts", [])
            people: list[dict[str, Any]] = []
            if isinstance(other_contacts, list):
                for p in other_contacts:
                    if isinstance(p, Mapping):
                        people.append(normalize_person_contact(p, source="other_contacts"))
            filtered = [m for m in people if isinstance(m.get("email"), str) and m.get("email")]
            call.response_metadata = {"items_count": len(filtered), "nextPageToken": resp.get("nextPageToken")}
            self._record(call)
            return {"people": filtered, "next_page_token": resp.get("nextPageToken")}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def search_other_contacts(self, *, query_text: str, page_size: int = 10) -> dict[str, Any]:
        """
        Search the authenticated user's "Other contacts".
        Requires scope: https://www.googleapis.com/auth/contacts.other.readonly
        """
        page_size = max(1, min(int(page_size), 30))
        call = GoogleApiCall(
            endpoint="people.otherContacts.search",
            params={"query": query_text, "readMask": "names,emailAddresses", "pageSize": page_size},
        )
        try:
            resp = (
                self._service.otherContacts()
                .search(query=query_text, readMask="names,emailAddresses", pageSize=page_size)
                .execute()
            )
            results = resp.get("results", [])
            matches: list[dict[str, Any]] = []
            if isinstance(results, list):
                for r in results:
                    if not isinstance(r, Mapping):
                        continue
                    person = r.get("person")
                    if isinstance(person, Mapping):
                        matches.append(normalize_person_contact(person, source="other_contacts"))
            filtered = [m for m in matches if isinstance(m.get("email"), str) and m.get("email")]
            call.response_metadata = {"items_count": len(filtered)}
            self._record(call)
            return {"matches": filtered, "match_count": len(filtered)}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise
