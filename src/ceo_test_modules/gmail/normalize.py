from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def _headers_map(headers: Any) -> dict[str, str]:
    if not isinstance(headers, list):
        return {}
    out: dict[str, str] = {}
    for h in headers:
        if not isinstance(h, Mapping):
            continue
        name = h.get("name")
        value = h.get("value")
        if isinstance(name, str) and isinstance(value, str):
            out[name.lower()] = value
    return out


def _iter_parts(payload: Any) -> list[Mapping[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    out: list[Mapping[str, Any]] = []
    stack: list[Any] = [payload]
    while stack:
        p = stack.pop()
        if not isinstance(p, Mapping):
            continue
        out.append(p)
        parts = p.get("parts")
        if isinstance(parts, list):
            for child in parts:
                stack.append(child)
    return out


def normalize_message(message: Mapping[str, Any]) -> dict[str, Any]:
    payload = message.get("payload") if isinstance(message.get("payload"), Mapping) else {}
    headers = _headers_map(payload.get("headers"))
    label_ids = message.get("labelIds")
    labels_out = [x for x in label_ids if isinstance(x, str)] if isinstance(label_ids, list) else []

    attachments: list[dict[str, Any]] = []
    for part in _iter_parts(payload):
        filename = part.get("filename")
        body = part.get("body") if isinstance(part.get("body"), Mapping) else {}
        attachment_id = body.get("attachmentId")
        if isinstance(filename, str) and filename.strip() and isinstance(attachment_id, str) and attachment_id.strip():
            attachments.append(
                {
                    "filename": filename,
                    "mime_type": part.get("mimeType") if isinstance(part.get("mimeType"), str) else None,
                    "size": body.get("size") if isinstance(body.get("size"), int) else None,
                    "attachment_id": attachment_id,
                    "part_id": part.get("partId") if isinstance(part.get("partId"), str) else None,
                }
            )

    return {
        "id": message.get("id") if isinstance(message.get("id"), str) else None,
        "thread_id": message.get("threadId") if isinstance(message.get("threadId"), str) else None,
        "snippet": message.get("snippet") if isinstance(message.get("snippet"), str) else None,
        "internal_date_ms": int(message["internalDate"]) if str(message.get("internalDate", "")).isdigit() else None,
        "label_ids": labels_out,
        "headers": {
            "from": headers.get("from"),
            "to": headers.get("to"),
            "cc": headers.get("cc"),
            "bcc": headers.get("bcc"),
            "reply_to": headers.get("reply-to"),
            "subject": headers.get("subject"),
            "date": headers.get("date"),
            "message_id": headers.get("message-id"),
            "in_reply_to": headers.get("in-reply-to"),
            "references": headers.get("references"),
        },
        "attachments": attachments,
    }


def normalize_thread(thread: Mapping[str, Any]) -> dict[str, Any]:
    messages = thread.get("messages")
    out_messages: list[dict[str, Any]] = []
    if isinstance(messages, list):
        for m in messages:
            if isinstance(m, Mapping):
                out_messages.append(normalize_message(m))
    return {
        "id": thread.get("id") if isinstance(thread.get("id"), str) else None,
        "history_id": thread.get("historyId") if isinstance(thread.get("historyId"), str) else None,
        "message_count": len(out_messages),
        "messages": out_messages,
    }

