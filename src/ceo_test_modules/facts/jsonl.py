from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable


def iter_jsonl_dicts(path: Path) -> Iterable[dict[str, Any]]:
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


def iter_existing_ids(path: Path) -> set[str]:
    seen: set[str] = set()
    for obj in iter_jsonl_dicts(path):
        fid = obj.get("id")
        if isinstance(fid, str) and fid:
            seen.add(fid)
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
