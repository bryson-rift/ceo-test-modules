from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ceo_test_modules.facts.jsonl import iter_jsonl_dicts
from ceo_test_modules.facts.schema import FactRecord, stable_fact_id


def extract_facts_from_gmail_chunks(
    *,
    chunks_path: Path,
    max_records: int = 250_000,
    max_facts: int = 1_000_000,
) -> Iterable[FactRecord]:
    """
    Deterministically extract small "mention facts" from `gmail_chunk_v2` records.
    """
    scanned = 0
    emitted = 0
    for rec in iter_jsonl_dicts(chunks_path):
        if scanned >= max_records or emitted >= max_facts:
            break
        scanned += 1
        if rec.get("schema_version") != "gmail_chunk_v2":
            continue
        chunk_id = rec.get("id")
        if not isinstance(chunk_id, str) or not chunk_id:
            continue
        extracted = rec.get("extracted")
        if not isinstance(extracted, Mapping):
            continue

        evidence = {
            "kind": "gmail_chunk",
            "chunk_id": chunk_id,
            "message_id": rec.get("message_id"),
            "thread_id": rec.get("thread_id"),
            "internal_date_ms": rec.get("internal_date_ms"),
            "chunks_path": str(chunks_path),
        }

        for email in extracted.get("emails") if isinstance(extracted.get("emails"), list) else []:
            if not isinstance(email, str) or "@" not in email:
                continue
            value = {"email": email.strip().lower()}
            fid = stable_fact_id(source="gmail", type="email_mention", value=value, evidence={"chunk_id": chunk_id, "email": value["email"]})
            yield FactRecord(id=fid, type="email_mention", source="gmail", value=value, evidence=evidence)
            emitted += 1
            if emitted >= max_facts:
                break

        if emitted >= max_facts:
            break

        for url in extracted.get("urls") if isinstance(extracted.get("urls"), list) else []:
            if not isinstance(url, str) or not url.strip():
                continue
            value = {"url": url.strip()}
            fid = stable_fact_id(source="gmail", type="url_mention", value=value, evidence={"chunk_id": chunk_id, "url": value["url"]})
            yield FactRecord(id=fid, type="url_mention", source="gmail", value=value, evidence=evidence)
            emitted += 1
            if emitted >= max_facts:
                break

        if emitted >= max_facts:
            break

        for dom in extracted.get("domains") if isinstance(extracted.get("domains"), list) else []:
            if not isinstance(dom, str) or not dom.strip():
                continue
            value = {"domain": dom.strip().lower()}
            fid = stable_fact_id(source="gmail", type="domain_mention", value=value, evidence={"chunk_id": chunk_id, "domain": value["domain"]})
            yield FactRecord(id=fid, type="domain_mention", source="gmail", value=value, evidence=evidence)
            emitted += 1
            if emitted >= max_facts:
                break


def summarize_facts(facts: list[FactRecord]) -> dict[str, Any]:
    by_type: dict[str, int] = {}
    for f in facts:
        by_type[f.type] = by_type.get(f.type, 0) + 1
    return {"count": len(facts), "by_type": dict(sorted(by_type.items()))}

