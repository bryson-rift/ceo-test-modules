from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from ceo_test_modules.util.trace import now_epoch_ms


@dataclass
class GcalIngestCheckpoint:
    schema_version: str
    calendar_id: str
    time_min: str
    time_max: str
    out_path: str
    next_page_token: str | None
    processed: int
    updated_at_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "calendar_id": self.calendar_id,
            "time_min": self.time_min,
            "time_max": self.time_max,
            "out_path": self.out_path,
            "next_page_token": self.next_page_token,
            "processed": self.processed,
            "updated_at_ms": self.updated_at_ms,
        }


CHECKPOINT_SCHEMA_VERSION = "gcal_ingest_checkpoint_v1"


def load_checkpoint(path: Path) -> GcalIngestCheckpoint | None:
    if not path.exists():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return None
    if raw.get("schema_version") != CHECKPOINT_SCHEMA_VERSION:
        return None

    calendar_id = raw.get("calendar_id")
    time_min = raw.get("time_min")
    time_max = raw.get("time_max")
    out_path = raw.get("out_path")
    processed = raw.get("processed")
    updated_at_ms = raw.get("updated_at_ms")
    next_page_token = raw.get("next_page_token")
    if (
        not isinstance(calendar_id, str)
        or not isinstance(time_min, str)
        or not isinstance(time_max, str)
        or not isinstance(out_path, str)
        or not isinstance(processed, int)
        or not isinstance(updated_at_ms, int)
    ):
        return None
    if next_page_token is not None and not isinstance(next_page_token, str):
        next_page_token = None
    return GcalIngestCheckpoint(
        schema_version=CHECKPOINT_SCHEMA_VERSION,
        calendar_id=calendar_id,
        time_min=time_min,
        time_max=time_max,
        out_path=out_path,
        next_page_token=next_page_token,
        processed=processed,
        updated_at_ms=updated_at_ms,
    )


def save_checkpoint(path: Path, ckpt: GcalIngestCheckpoint) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(ckpt.to_dict(), ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def iter_existing_event_ids(path: Path) -> set[str]:
    if not path.exists():
        return set()
    seen: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if not isinstance(obj, dict):
            continue
        event = obj.get("event")
        if isinstance(event, dict):
            eid = event.get("id")
            if isinstance(eid, str) and eid:
                seen.add(eid)
    return seen


def append_jsonl(path: Path, records: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
            count += 1
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return count


def new_checkpoint(
    *,
    calendar_id: str,
    time_min: str,
    time_max: str,
    out_path: Path,
    next_page_token: str | None,
    processed: int,
) -> GcalIngestCheckpoint:
    return GcalIngestCheckpoint(
        schema_version=CHECKPOINT_SCHEMA_VERSION,
        calendar_id=calendar_id,
        time_min=time_min,
        time_max=time_max,
        out_path=str(out_path),
        next_page_token=next_page_token,
        processed=processed,
        updated_at_ms=now_epoch_ms(),
    )

