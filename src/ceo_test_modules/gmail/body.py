from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any


def _b64url_decode(data: str) -> bytes:
    s = data.strip()
    if not s:
        return b""
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def _walk_parts(payload: Any) -> list[Mapping[str, Any]]:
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


def extract_message_bodies(
    message: Mapping[str, Any],
    *,
    max_chars: int = 50_000,
) -> dict[str, Any]:
    """
    Extract text/plain and text/html bodies from a Gmail message resource (format=full).

    - Prefers leaf parts with mimeType text/plain and text/html.
    - Truncates outputs deterministically to `max_chars`.
    """
    max_chars = max(0, int(max_chars))
    payload = message.get("payload") if isinstance(message.get("payload"), Mapping) else {}
    parts = _walk_parts(payload)

    plain_chunks: list[str] = []
    html_chunks: list[str] = []

    for p in parts:
        mime = p.get("mimeType")
        if mime not in ("text/plain", "text/html"):
            continue
        body = p.get("body") if isinstance(p.get("body"), Mapping) else {}
        data = body.get("data")
        if not isinstance(data, str) or not data.strip():
            continue
        try:
            decoded = _b64url_decode(data)
            text = decoded.decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            continue
        if mime == "text/plain":
            plain_chunks.append(text)
        else:
            html_chunks.append(text)

    plain = "\n".join([c for c in plain_chunks if c.strip()]).strip()
    html = "\n".join([c for c in html_chunks if c.strip()]).strip()

    truncated_plain = False
    truncated_html = False
    if max_chars and plain and len(plain) > max_chars:
        plain = plain[:max_chars]
        truncated_plain = True
    if max_chars and html and len(html) > max_chars:
        html = html[:max_chars]
        truncated_html = True

    return {
        "plain": plain,
        "html": html,
        "truncated_plain": truncated_plain,
        "truncated_html": truncated_html,
    }

