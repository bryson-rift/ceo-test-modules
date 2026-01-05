from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL_RE = re.compile(r"https?://[^\s<>\")\]]+")


def iter_jsonl_dicts(path: Path) -> Iterator[dict[str, Any]]:
    """
    Best-effort JSONL reader that yields dict objects only.
    """
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(obj, dict):
                yield obj


def _unique_limit(values: Iterable[str], *, limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values:
        s = v.strip()
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def extract_text_signals(text: str, *, max_emails: int = 50, max_urls: int = 50, max_domains: int = 50) -> dict[str, Any]:
    emails = _unique_limit(_EMAIL_RE.findall(text or ""), limit=max(0, int(max_emails)))
    urls = _unique_limit(_URL_RE.findall(text or ""), limit=max(0, int(max_urls)))

    domains: list[str] = []
    for e in emails:
        if "@" in e:
            domains.append(e.split("@", 1)[1].lower())
    for u in urls:
        try:
            host = (urlparse(u).hostname or "").lower().strip(".")
        except Exception:  # noqa: BLE001
            host = ""
        if host:
            domains.append(host)

    domains = _unique_limit(domains, limit=max(0, int(max_domains)))
    return {"emails": emails, "urls": urls, "domains": domains}


def chunk_text(text: str, *, max_chars_per_chunk: int) -> list[str]:
    max_chars_per_chunk = max(1, int(max_chars_per_chunk))
    s = (text or "").strip()
    if not s:
        return []

    paragraphs = [p.strip() for p in s.split("\n\n") if p.strip()]
    if not paragraphs:
        return [s[:max_chars_per_chunk]]

    chunks: list[str] = []
    buf: list[str] = []
    buf_len = 0

    for p in paragraphs:
        sep = "\n\n" if buf else ""
        add_len = len(sep) + len(p)
        if buf and (buf_len + add_len) > max_chars_per_chunk:
            chunks.append("\n\n".join(buf).strip())
            buf = []
            buf_len = 0
            sep = ""
            add_len = len(p)

        if add_len > max_chars_per_chunk:
            for i in range(0, len(p), max_chars_per_chunk):
                part = p[i : i + max_chars_per_chunk].strip()
                if part:
                    chunks.append(part)
            continue

        buf.append(p)
        buf_len += len(sep) + len(p)

    if buf:
        chunks.append("\n\n".join(buf).strip())
    return chunks


def build_chunks_from_gmail_body_record(
    record: Mapping[str, Any],
    *,
    max_chars_per_chunk: int,
    extracted_limits: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """
    Convert a `gmail_message_body_v1` JSONL record into chunk records.

    Output records are deterministic and stable for embedding/extraction steps.
    """
    extracted_limits = extracted_limits or {"emails": 50, "urls": 50, "domains": 50}

    mid = record.get("id")
    if not isinstance(mid, str) or not mid:
        return []

    thread_id = record.get("thread_id") if isinstance(record.get("thread_id"), str) else None
    query = record.get("query") if isinstance(record.get("query"), str) else None

    msg = record.get("message") if isinstance(record.get("message"), Mapping) else {}
    headers = msg.get("headers") if isinstance(msg.get("headers"), Mapping) else {}
    internal_date_ms = msg.get("internal_date_ms") if isinstance(msg.get("internal_date_ms"), int) else None
    attachments = msg.get("attachments") if isinstance(msg.get("attachments"), list) else []
    has_attachments = bool(attachments)

    body = record.get("body") if isinstance(record.get("body"), Mapping) else {}
    plain = body.get("plain") if isinstance(body.get("plain"), str) else ""
    html = body.get("html") if isinstance(body.get("html"), str) else ""

    text = plain.strip() or html.strip()
    text_type = "plain" if plain.strip() else ("html" if html.strip() else "none")
    if not text:
        return []

    chunks = chunk_text(text, max_chars_per_chunk=max_chars_per_chunk)
    out: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks):
        chunk_id = f"{mid}:{idx}"
        extracted = extract_text_signals(
            chunk,
            max_emails=extracted_limits.get("emails", 50),
            max_urls=extracted_limits.get("urls", 50),
            max_domains=extracted_limits.get("domains", 50),
        )
        out.append(
            {
                "schema_version": "gmail_chunk_v2",
                "id": chunk_id,
                "message_id": mid,
                "thread_id": thread_id,
                "query": query,
                "chunk_index": idx,
                "text_type": text_type,
                "text": chunk,
                "message_headers": dict(headers) if isinstance(headers, Mapping) else {},
                "internal_date_ms": internal_date_ms,
                "has_attachments": has_attachments,
                "extracted": extracted,
            }
        )
    return out


def build_chunks_from_gmail_attachment_text_record(
    record: Mapping[str, Any],
    *,
    max_chars_per_chunk: int,
    extracted_limits: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    extracted_limits = extracted_limits or {"emails": 50, "urls": 50, "domains": 50}

    rid = record.get("id")
    if not isinstance(rid, str) or not rid:
        return []
    message_id = record.get("message_id")
    if not isinstance(message_id, str) or not message_id:
        return []

    thread_id = record.get("thread_id") if isinstance(record.get("thread_id"), str) else None
    query = record.get("query") if isinstance(record.get("query"), str) else None
    internal_date_ms = record.get("internal_date_ms") if isinstance(record.get("internal_date_ms"), int) else None
    headers = record.get("message_headers") if isinstance(record.get("message_headers"), Mapping) else {}

    text = record.get("text") if isinstance(record.get("text"), str) else ""
    text = text.strip()
    if not text:
        return []

    sha256 = record.get("sha256") if isinstance(record.get("sha256"), str) else None
    filename = record.get("filename") if isinstance(record.get("filename"), str) else None
    mime_type = record.get("mime_type") if isinstance(record.get("mime_type"), str) else None
    path = record.get("path") if isinstance(record.get("path"), str) else None

    chunks = chunk_text(text, max_chars_per_chunk=max_chars_per_chunk)
    out: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks):
        chunk_id = f"att:{message_id}:{sha256 or rid}:{idx}"
        extracted = extract_text_signals(
            chunk,
            max_emails=extracted_limits.get("emails", 50),
            max_urls=extracted_limits.get("urls", 50),
            max_domains=extracted_limits.get("domains", 50),
        )
        out.append(
            {
                "schema_version": "gmail_chunk_v2",
                "id": chunk_id,
                "message_id": message_id,
                "thread_id": thread_id,
                "query": query,
                "chunk_index": idx,
                "text_type": "attachment",
                "text": chunk,
                "message_headers": dict(headers) if isinstance(headers, Mapping) else {},
                "internal_date_ms": internal_date_ms,
                "has_attachments": True,
                "extracted": extracted,
                "source_type": "attachment",
                "attachment_sha256": sha256,
                "attachment_filename": filename,
                "attachment_mime_type": mime_type,
                "attachment_path": path,
            }
        )
    return out
