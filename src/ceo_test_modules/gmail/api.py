from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from ceo_test_modules.gmail.mime import build_raw_message
from ceo_test_modules.gmail.normalize import normalize_message, normalize_thread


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


class GmailClient:
    def __init__(self, *, credentials: Any, google_api_calls: list[dict[str, Any]] | None = None, user_id: str = "me"):
        self._service = build("gmail", "v1", credentials=credentials, cache_discovery=False)
        self._google_api_calls = google_api_calls
        self._user_id = user_id

    def _record(self, call: GoogleApiCall) -> None:
        if self._google_api_calls is None:
            return
        self._google_api_calls.append(call.to_dict())

    def list_labels(self) -> dict[str, Any]:
        call = GoogleApiCall(endpoint="users.labels.list", params={"userId": self._user_id})
        try:
            resp = self._service.users().labels().list(userId=self._user_id).execute()
            labels = resp.get("labels", [])
            out: list[dict[str, Any]] = []
            if isinstance(labels, list):
                for l in labels:
                    if not isinstance(l, Mapping):
                        continue
                    out.append(
                        {
                            "id": l.get("id") if isinstance(l.get("id"), str) else None,
                            "name": l.get("name") if isinstance(l.get("name"), str) else None,
                            "type": l.get("type") if isinstance(l.get("type"), str) else None,
                        }
                    )
            call.response_metadata = {"items_count": len(out)}
            self._record(call)
            return {"labels": out}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def search_threads(self, *, query: str, max_results: int = 20, page_token: str | None = None) -> dict[str, Any]:
        max_results = max(1, min(int(max_results), 100))
        call = GoogleApiCall(
            endpoint="users.threads.list",
            params={"userId": self._user_id, "q": query, "maxResults": max_results, "pageToken": page_token},
        )
        try:
            resp = (
                self._service.users()
                .threads()
                .list(userId=self._user_id, q=query, maxResults=max_results, pageToken=page_token)
                .execute()
            )
            threads = resp.get("threads", [])
            out: list[dict[str, Any]] = []
            if isinstance(threads, list):
                for t in threads:
                    if not isinstance(t, Mapping):
                        continue
                    tid = t.get("threadId") if isinstance(t.get("threadId"), str) else None
                    mid = t.get("id") if isinstance(t.get("id"), str) else None
                    out.append(
                        {
                            # For threads.list results, `id` is the thread id. Some payloads do not include `threadId`.
                            "id": mid,
                            "thread_id": tid or mid,
                        }
                    )
            call.response_metadata = {"items_count": len(out), "nextPageToken": resp.get("nextPageToken")}
            self._record(call)
            return {"threads": out, "next_page_token": resp.get("nextPageToken")}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def search_messages(
        self,
        *,
        query: str,
        max_results: int = 100,
        page_token: str | None = None,
        include_spam_trash: bool = False,
    ) -> dict[str, Any]:
        """
        Search Gmail messages using Gmail query syntax and return message ids + thread ids.
        Use this for backfill/export/ingestion workflows where message-level iteration is required.
        """
        max_results = max(1, min(int(max_results), 500))
        call = GoogleApiCall(
            endpoint="users.messages.list",
            params={
                "userId": self._user_id,
                "q": query,
                "maxResults": max_results,
                "pageToken": page_token,
                "includeSpamTrash": include_spam_trash,
            },
        )
        try:
            resp = (
                self._service.users()
                .messages()
                .list(
                    userId=self._user_id,
                    q=query,
                    maxResults=max_results,
                    pageToken=page_token,
                    includeSpamTrash=include_spam_trash,
                )
                .execute()
            )
            msgs = resp.get("messages", [])
            out: list[dict[str, Any]] = []
            if isinstance(msgs, list):
                for m in msgs:
                    if not isinstance(m, Mapping):
                        continue
                    mid = m.get("id") if isinstance(m.get("id"), str) else None
                    tid = m.get("threadId") if isinstance(m.get("threadId"), str) else None
                    if mid:
                        out.append({"id": mid, "thread_id": tid})
            call.response_metadata = {
                "items_count": len(out),
                "nextPageToken": resp.get("nextPageToken"),
                "resultSizeEstimate": resp.get("resultSizeEstimate"),
            }
            self._record(call)
            return {
                "messages": out,
                "message_count": len(out),
                "next_page_token": resp.get("nextPageToken"),
                "result_size_estimate": resp.get("resultSizeEstimate"),
            }
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def get_thread(self, *, thread_id: str, format: str = "full", metadata_headers: list[str] | None = None) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="users.threads.get",
            params={"userId": self._user_id, "id": thread_id, "format": format, "metadataHeaders": metadata_headers},
        )
        try:
            kwargs: dict[str, Any] = {"userId": self._user_id, "id": thread_id, "format": format}
            if metadata_headers:
                kwargs["metadataHeaders"] = metadata_headers
            resp = self._service.users().threads().get(**kwargs).execute()
            normalized = normalize_thread(resp) if isinstance(resp, Mapping) else normalize_thread({})
            call.response_metadata = {"ok": True, "message_count": normalized.get("message_count")}
            self._record(call)
            return {"thread": normalized}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def get_message(self, *, message_id: str, format: str = "full", metadata_headers: list[str] | None = None) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="users.messages.get",
            params={"userId": self._user_id, "id": message_id, "format": format, "metadataHeaders": metadata_headers},
        )
        try:
            kwargs: dict[str, Any] = {"userId": self._user_id, "id": message_id, "format": format}
            if metadata_headers:
                kwargs["metadataHeaders"] = metadata_headers
            resp = self._service.users().messages().get(**kwargs).execute()
            normalized = normalize_message(resp) if isinstance(resp, Mapping) else normalize_message({})
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"message": normalized}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def get_message_raw(self, *, message_id: str, format: str = "full", metadata_headers: list[str] | None = None) -> dict[str, Any]:
        """
        Return the raw Gmail message resource for deterministic ingestion/parsing.
        """
        call = GoogleApiCall(
            endpoint="users.messages.get_raw",
            params={"userId": self._user_id, "id": message_id, "format": format, "metadataHeaders": metadata_headers},
        )
        try:
            kwargs: dict[str, Any] = {"userId": self._user_id, "id": message_id, "format": format}
            if metadata_headers:
                kwargs["metadataHeaders"] = metadata_headers
            resp = self._service.users().messages().get(**kwargs).execute()
            call.response_metadata = {"ok": True}
            self._record(call)
            return resp if isinstance(resp, dict) else {}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def create_draft(
        self,
        *,
        to: list[str],
        subject: str,
        body_text: str | None = None,
        body_html: str | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        references: list[str] | None = None,
    ) -> dict[str, Any]:
        raw = build_raw_message(
            to=to,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            cc=cc,
            bcc=bcc,
            in_reply_to=in_reply_to,
            references=references,
        )
        call = GoogleApiCall(
            endpoint="users.drafts.create",
            params={"userId": self._user_id, "threadId": thread_id},
        )
        try:
            body: dict[str, Any] = {"message": {"raw": raw}}
            if thread_id:
                body["message"]["threadId"] = thread_id
            resp = self._service.users().drafts().create(userId=self._user_id, body=body).execute()
            draft_id = resp.get("id") if isinstance(resp, Mapping) else None
            msg = resp.get("message") if isinstance(resp, Mapping) else None
            normalized = normalize_message(msg) if isinstance(msg, Mapping) else None
            call.response_metadata = {"ok": True, "draft_id": draft_id}
            self._record(call)
            return {"draft_id": draft_id, "message": normalized}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def send_draft(self, *, draft_id: str) -> dict[str, Any]:
        call = GoogleApiCall(endpoint="users.drafts.send", params={"userId": self._user_id, "id": draft_id})
        try:
            resp = self._service.users().drafts().send(userId=self._user_id, body={"id": draft_id}).execute()
            normalized = normalize_message(resp) if isinstance(resp, Mapping) else normalize_message({})
            # drafts.send response may not include useful headers; fetch metadata for better CLI display.
            msg_id = normalized.get("id") if isinstance(normalized, dict) else None
            if isinstance(msg_id, str) and msg_id:
                try:
                    meta = self.get_message(
                        message_id=msg_id,
                        format="metadata",
                        metadata_headers=["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References"],
                    )
                    if isinstance(meta, dict) and isinstance(meta.get("message"), dict):
                        normalized = meta["message"]
                except Exception:  # noqa: BLE001
                    pass
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"sent_message": normalized}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def send_message(
        self,
        *,
        to: list[str],
        subject: str,
        body_text: str | None = None,
        body_html: str | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        thread_id: str | None = None,
        in_reply_to: str | None = None,
        references: list[str] | None = None,
    ) -> dict[str, Any]:
        raw = build_raw_message(
            to=to,
            subject=subject,
            body_text=body_text,
            body_html=body_html,
            cc=cc,
            bcc=bcc,
            in_reply_to=in_reply_to,
            references=references,
        )
        call = GoogleApiCall(endpoint="users.messages.send", params={"userId": self._user_id, "threadId": thread_id})
        try:
            body: dict[str, Any] = {"raw": raw}
            if thread_id:
                body["threadId"] = thread_id
            resp = self._service.users().messages().send(userId=self._user_id, body=body).execute()
            normalized = normalize_message(resp) if isinstance(resp, Mapping) else normalize_message({})
            msg_id = normalized.get("id") if isinstance(normalized, dict) else None
            if isinstance(msg_id, str) and msg_id:
                try:
                    meta = self.get_message(
                        message_id=msg_id,
                        format="metadata",
                        metadata_headers=["From", "To", "Cc", "Bcc", "Subject", "Date", "Message-Id", "In-Reply-To", "References"],
                    )
                    if isinstance(meta, dict) and isinstance(meta.get("message"), dict):
                        normalized = meta["message"]
                except Exception:  # noqa: BLE001
                    pass
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"sent_message": normalized}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def modify_thread_labels(
        self,
        *,
        thread_id: str,
        add_label_ids: list[str] | None = None,
        remove_label_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        add_ids = [x for x in (add_label_ids or []) if isinstance(x, str) and x.strip()]
        rem_ids = [x for x in (remove_label_ids or []) if isinstance(x, str) and x.strip()]
        call = GoogleApiCall(
            endpoint="users.threads.modify",
            params={"userId": self._user_id, "id": thread_id, "addLabelIds": add_ids, "removeLabelIds": rem_ids},
        )
        try:
            resp = (
                self._service.users()
                .threads()
                .modify(userId=self._user_id, id=thread_id, body={"addLabelIds": add_ids, "removeLabelIds": rem_ids})
                .execute()
            )
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"ok": True, "thread_id": thread_id, "result": resp}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def trash_thread(self, *, thread_id: str) -> dict[str, Any]:
        call = GoogleApiCall(endpoint="users.threads.trash", params={"userId": self._user_id, "id": thread_id})
        try:
            resp = self._service.users().threads().trash(userId=self._user_id, id=thread_id).execute()
            call.response_metadata = {"ok": True}
            self._record(call)
            return {"ok": True, "thread_id": thread_id, "result": resp}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise

    def get_attachment(self, *, message_id: str, attachment_id: str) -> dict[str, Any]:
        call = GoogleApiCall(
            endpoint="users.messages.attachments.get",
            params={"userId": self._user_id, "messageId": message_id, "id": attachment_id},
        )
        try:
            resp = (
                self._service.users()
                .messages()
                .attachments()
                .get(userId=self._user_id, messageId=message_id, id=attachment_id)
                .execute()
            )
            call.response_metadata = {"ok": True}
            self._record(call)
            return resp if isinstance(resp, dict) else {}
        except HttpError as exc:
            call.error = {"message": str(exc), "status": getattr(exc, "status_code", None)}
            self._record(call)
            raise
