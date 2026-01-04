from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import getaddresses
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


def iter_jsonl_dicts(path: Path) -> Iterator[dict[str, Any]]:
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


def _headers_lower(headers: Any) -> dict[str, str]:
    if not isinstance(headers, Mapping):
        return {}
    out: dict[str, str] = {}
    for k, v in headers.items():
        if isinstance(k, str) and isinstance(v, str):
            out[k.lower()] = v
    return out


def _parse_addresses(header_value: str) -> list[tuple[str | None, str]]:
    pairs: list[tuple[str | None, str]] = []
    for name, addr in getaddresses([header_value]):
        email = (addr or "").strip().lower()
        if not email:
            continue
        display = (name or "").strip()
        pairs.append((display if display else None, email))
    return pairs


def _emails_from_headers(headers: dict[str, str], keys: Iterable[str]) -> set[str]:
    out: set[str] = set()
    for k in keys:
        v = headers.get(k)
        if not isinstance(v, str) or not v.strip():
            continue
        for _, email in _parse_addresses(v):
            out.add(email)
    return out


def _email_domain(email: str) -> str | None:
    if "@" not in email:
        return None
    return email.split("@", 1)[1].lower()


def _parse_time_to_epoch_ms(value: str, *, time_zone: str) -> int | None:
    s = value.strip()
    if not s:
        return None
    tz = ZoneInfo(time_zone)

    # Date-only
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        try:
            d = datetime.fromisoformat(s)
        except ValueError:
            return None
        if d.tzinfo is None:
            d = d.replace(tzinfo=tz)
        return int(d.timestamp() * 1000)

    # RFC3339-ish
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return int(dt.astimezone(timezone.utc).timestamp() * 1000)


def _epoch_ms_to_utc_z(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ChunkHit:
    id: str
    message_id: str | None
    thread_id: str | None
    internal_date_ms: int | None
    from_email: str | None
    subject: str | None
    text: str
    score: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "message_id": self.message_id,
            "thread_id": self.thread_id,
            "internal_date_ms": self.internal_date_ms,
            "internal_date": _epoch_ms_to_utc_z(self.internal_date_ms) if isinstance(self.internal_date_ms, int) else None,
            "from_email": self.from_email,
            "subject": self.subject,
            "text": self.text,
            "score": self.score,
        }


def search_chunks(
    chunks_path: Path,
    *,
    query_text: str | None = None,
    from_email: str | None = None,
    from_domain: str | None = None,
    to_email: str | None = None,
    to_domain: str | None = None,
    subject_contains: str | None = None,
    has_attachments: bool | None = None,
    after: str | None = None,
    before: str | None = None,
    time_zone: str,
    limit: int = 50,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 5000))

    after_ms = _parse_time_to_epoch_ms(after, time_zone=time_zone) if isinstance(after, str) else None
    before_ms = _parse_time_to_epoch_ms(before, time_zone=time_zone) if isinstance(before, str) else None

    q = query_text.strip().lower() if isinstance(query_text, str) and query_text.strip() else None
    subj_q = subject_contains.strip().lower() if isinstance(subject_contains, str) and subject_contains.strip() else None

    from_email_n = from_email.strip().lower() if isinstance(from_email, str) and from_email.strip() else None
    to_email_n = to_email.strip().lower() if isinstance(to_email, str) and to_email.strip() else None
    from_domain_n = from_domain.strip().lower() if isinstance(from_domain, str) and from_domain.strip() else None
    to_domain_n = to_domain.strip().lower() if isinstance(to_domain, str) and to_domain.strip() else None

    hits: list[ChunkHit] = []
    scanned = 0

    for c in iter_jsonl_dicts(chunks_path):
        scanned += 1
        cid = c.get("id")
        if not isinstance(cid, str) or not cid:
            continue
        text = c.get("text")
        if not isinstance(text, str) or not text.strip():
            continue

        internal_date_ms = c.get("internal_date_ms")
        internal_date_ms_i = internal_date_ms if isinstance(internal_date_ms, int) else None
        if internal_date_ms_i is not None:
            if after_ms is not None and internal_date_ms_i < after_ms:
                continue
            if before_ms is not None and internal_date_ms_i > before_ms:
                continue

        if has_attachments is not None:
            ha = c.get("has_attachments")
            if bool(ha) != bool(has_attachments):
                continue

        headers = _headers_lower(c.get("message_headers"))
        subject = headers.get("subject")
        if subj_q and (not subject or subj_q not in subject.lower()):
            continue

        from_hdr = headers.get("from") or ""
        from_set = _emails_from_headers(headers, keys=["from"])
        from_one = next(iter(from_set), None)
        if from_email_n and (from_one != from_email_n):
            continue
        if from_domain_n and (not from_one or _email_domain(from_one) != from_domain_n):
            continue

        to_set = _emails_from_headers(headers, keys=["to", "cc", "bcc"])
        if to_email_n and (to_email_n not in to_set):
            continue
        if to_domain_n and (not any(_email_domain(e) == to_domain_n for e in to_set)):
            continue

        score = 0
        if q:
            t = text.lower()
            if q in t:
                score += 1
            if subject and q in subject.lower():
                score += 10
            if from_hdr and q in from_hdr.lower():
                score += 5
            if score == 0:
                continue

        hits.append(
            ChunkHit(
                id=cid,
                message_id=c.get("message_id") if isinstance(c.get("message_id"), str) else None,
                thread_id=c.get("thread_id") if isinstance(c.get("thread_id"), str) else None,
                internal_date_ms=internal_date_ms_i,
                from_email=from_one,
                subject=subject,
                text=text[:4000],
                score=score,
            )
        )

    hits.sort(
        key=lambda h: (
            -int(h.score),
            -int(h.internal_date_ms or 0),
            h.id,
        )
    )
    top = hits[:limit]
    return {
        "ok": True,
        "chunks_path": str(chunks_path),
        "scanned": scanned,
        "filters": {
            "query_text": query_text,
            "from_email": from_email_n,
            "from_domain": from_domain_n,
            "to_email": to_email_n,
            "to_domain": to_domain_n,
            "subject_contains": subj_q,
            "has_attachments": has_attachments,
            "after": after,
            "before": before,
        },
        "hit_count": len(top),
        "hits": [h.to_dict() for h in top],
    }


def threads_summary(
    chunks_path: Path,
    *,
    after: str | None,
    before: str | None,
    time_zone: str,
    limit: int = 50,
) -> dict[str, Any]:
    limit = max(1, min(int(limit), 5000))
    after_ms = _parse_time_to_epoch_ms(after, time_zone=time_zone) if isinstance(after, str) else None
    before_ms = _parse_time_to_epoch_ms(before, time_zone=time_zone) if isinstance(before, str) else None

    by_thread: dict[str, dict[str, Any]] = defaultdict(lambda: {"thread_id": None, "message_ids": set(), "chunk_count": 0, "last_internal_date_ms": None})
    scanned = 0

    for c in iter_jsonl_dicts(chunks_path):
        scanned += 1
        tid = c.get("thread_id")
        if not isinstance(tid, str) or not tid:
            continue
        internal_date_ms = c.get("internal_date_ms")
        internal_date_ms_i = internal_date_ms if isinstance(internal_date_ms, int) else None
        if internal_date_ms_i is not None:
            if after_ms is not None and internal_date_ms_i < after_ms:
                continue
            if before_ms is not None and internal_date_ms_i > before_ms:
                continue

        row = by_thread[tid]
        row["thread_id"] = tid
        row["chunk_count"] += 1
        mid = c.get("message_id")
        if isinstance(mid, str) and mid:
            row["message_ids"].add(mid)
        last = row["last_internal_date_ms"]
        if isinstance(internal_date_ms_i, int) and (not isinstance(last, int) or internal_date_ms_i > last):
            row["last_internal_date_ms"] = internal_date_ms_i

    out: list[dict[str, Any]] = []
    for tid, row in by_thread.items():
        out.append(
            {
                "thread_id": tid,
                "message_count": len(row["message_ids"]),
                "chunk_count": row["chunk_count"],
                "last_internal_date_ms": row["last_internal_date_ms"],
                "last_internal_date": _epoch_ms_to_utc_z(row["last_internal_date_ms"])
                if isinstance(row["last_internal_date_ms"], int)
                else None,
            }
        )

    out.sort(key=lambda r: (-int(r.get("last_internal_date_ms") or 0), -int(r.get("message_count") or 0), str(r.get("thread_id") or "")))
    return {
        "ok": True,
        "chunks_path": str(chunks_path),
        "scanned": scanned,
        "after": after,
        "before": before,
        "thread_count": len(out[:limit]),
        "threads": out[:limit],
    }


def thread_brief(messages_metadata_path: Path, *, thread_id: str) -> dict[str, Any]:
    tid = thread_id.strip()
    if not tid:
        return {"ok": False, "error": {"type": "BAD_INPUT", "message": "thread_id is required"}}

    msgs: list[dict[str, Any]] = []
    scanned = 0
    for rec in iter_jsonl_dicts(messages_metadata_path):
        scanned += 1
        msg = rec.get("message") if isinstance(rec.get("message"), Mapping) else rec
        if not isinstance(msg, Mapping):
            continue
        mtid = msg.get("thread_id")
        if mtid != tid:
            continue
        msgs.append(dict(msg))

    msgs.sort(key=lambda m: int(m.get("internal_date_ms") or 0))

    participants: set[str] = set()
    subjects: set[str] = set()
    has_attachments_count = 0
    last_ms: int | None = None

    for m in msgs:
        headers = m.get("headers") if isinstance(m.get("headers"), Mapping) else {}
        h = _headers_lower(headers)
        participants |= _emails_from_headers(h, keys=["from", "to", "cc", "bcc", "reply_to"])
        subj = h.get("subject")
        if isinstance(subj, str) and subj.strip():
            subjects.add(subj.strip())
        attachments = m.get("attachments")
        if isinstance(attachments, list) and attachments:
            has_attachments_count += 1
        internal_ms = m.get("internal_date_ms")
        if isinstance(internal_ms, int) and internal_ms > 0:
            last_ms = internal_ms if last_ms is None else max(last_ms, internal_ms)

    return {
        "ok": True,
        "messages_metadata_path": str(messages_metadata_path),
        "records_scanned": scanned,
        "thread_id": tid,
        "message_count": len(msgs),
        "participants": sorted(participants),
        "subjects": sorted(subjects),
        "last_internal_date_ms": last_ms,
        "last_internal_date": _epoch_ms_to_utc_z(last_ms) if isinstance(last_ms, int) else None,
        "messages": [
            {
                "id": m.get("id"),
                "internal_date_ms": m.get("internal_date_ms"),
                "snippet": m.get("snippet"),
                "headers": m.get("headers"),
                "attachments": m.get("attachments"),
            }
            for m in msgs[-25:]
        ],
        "messages_with_attachments": has_attachments_count,
    }

