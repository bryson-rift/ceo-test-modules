from __future__ import annotations

import base64

from ceo_test_modules.gmail.body import extract_message_bodies


def _b64url(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii").rstrip("=")


def test_extract_message_bodies_plain_and_html() -> None:
    msg = {
        "payload": {
            "mimeType": "multipart/alternative",
            "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64url("hello plain")}},
                {"mimeType": "text/html", "body": {"data": _b64url("<b>hello</b>")}},
            ],
        }
    }
    out = extract_message_bodies(msg, max_chars=1000)
    assert out["plain"] == "hello plain"
    assert out["html"] == "<b>hello</b>"
    assert out["truncated_plain"] is False
    assert out["truncated_html"] is False


def test_extract_message_bodies_truncates() -> None:
    msg = {"payload": {"mimeType": "text/plain", "body": {"data": _b64url("a" * 10)}}}
    out = extract_message_bodies(msg, max_chars=5)
    assert out["plain"] == "aaaaa"
    assert out["truncated_plain"] is True

