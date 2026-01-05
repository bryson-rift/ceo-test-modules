from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ceo_test_modules.util.trace import now_epoch_ms


LOG_SCHEMA_VERSION = "workflow_nudge_log_v1"


@dataclass(frozen=True)
class NudgeLogEntry:
    event_id: str
    attendee_email: str
    sent_at_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": LOG_SCHEMA_VERSION,
            "event_id": self.event_id,
            "attendee_email": self.attendee_email,
            "sent_at_ms": self.sent_at_ms,
        }


def _iter_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def should_send_nudge(*, log_path: Path, event_id: str, attendee_email: str, cooldown_hours: int) -> bool:
    cooldown_hours = max(0, int(cooldown_hours))
    if cooldown_hours == 0:
        return True
    cutoff = now_epoch_ms() - int(cooldown_hours * 3600 * 1000)
    for rec in _iter_jsonl(log_path):
        if rec.get("schema_version") != LOG_SCHEMA_VERSION:
            continue
        if rec.get("event_id") != event_id:
            continue
        if str(rec.get("attendee_email") or "").strip().lower() != attendee_email.strip().lower():
            continue
        sent_at = rec.get("sent_at_ms")
        if isinstance(sent_at, int) and sent_at >= cutoff:
            return False
    return True


def append_nudge_log(*, log_path: Path, event_id: str, attendee_email: str) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = NudgeLogEntry(event_id=event_id, attendee_email=attendee_email.strip().lower(), sent_at_ms=now_epoch_ms())
    with log_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
    try:
        log_path.chmod(0o600)
    except OSError:
        pass

