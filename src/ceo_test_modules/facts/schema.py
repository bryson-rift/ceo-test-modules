from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from ceo_test_modules.util.trace import now_epoch_ms


FACT_SCHEMA_VERSION = "fact_v1"


def stable_fact_id(*, source: str, type: str, value: dict[str, Any], evidence: dict[str, Any]) -> str:
    payload = {
        "source": source,
        "type": type,
        "value": value,
        "evidence": evidence,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class FactRecord:
    id: str
    type: str
    source: str
    value: dict[str, Any]
    evidence: dict[str, Any]
    confidence: str = "high"
    created_at_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FACT_SCHEMA_VERSION,
            "id": self.id,
            "type": self.type,
            "source": self.source,
            "value": self.value,
            "evidence": self.evidence,
            "confidence": self.confidence,
            "created_at_ms": self.created_at_ms or now_epoch_ms(),
        }

