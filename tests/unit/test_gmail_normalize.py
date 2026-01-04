from __future__ import annotations

from ceo_test_modules.gmail.normalize import normalize_message, normalize_thread


def test_normalize_message_extracts_headers_and_attachments() -> None:
    msg = {
        "id": "m1",
        "threadId": "t1",
        "snippet": "hello",
        "internalDate": "1700000000000",
        "labelIds": ["INBOX", "UNREAD"],
        "payload": {
            "headers": [
                {"name": "From", "value": "Alice <alice@example.com>"},
                {"name": "To", "value": "Bob <bob@example.com>"},
                {"name": "Subject", "value": "Test"},
            ],
            "mimeType": "multipart/mixed",
            "parts": [
                {"mimeType": "text/plain", "filename": "", "body": {"size": 10}},
                {
                    "mimeType": "application/pdf",
                    "filename": "file.pdf",
                    "partId": "p2",
                    "body": {"size": 1234, "attachmentId": "a1"},
                },
            ],
        },
    }
    out = normalize_message(msg)
    assert out["id"] == "m1"
    assert out["thread_id"] == "t1"
    assert out["headers"]["subject"] == "Test"
    assert out["headers"]["from"].startswith("Alice")
    assert out["label_ids"] == ["INBOX", "UNREAD"]
    assert out["attachments"] == [
        {
            "filename": "file.pdf",
            "mime_type": "application/pdf",
            "size": 1234,
            "attachment_id": "a1",
            "part_id": "p2",
        }
    ]


def test_normalize_thread_counts_messages() -> None:
    thread = {"id": "t1", "messages": [{"id": "m1", "payload": {"headers": []}}]}
    out = normalize_thread(thread)
    assert out["id"] == "t1"
    assert out["message_count"] == 1

