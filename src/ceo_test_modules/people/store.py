from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ceo_test_modules.util.time import iso_to_utc_z


def _now_iso() -> str:
    # Keep it simple and timezone-safe; consumers can parse as needed.
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _max_utc_z(a: str | None, b: str | None) -> str | None:
    if not a and not b:
        return None
    if not a:
        return b
    if not b:
        return a
    return b if b > a else a


def _min_utc_z(a: str | None, b: str | None) -> str | None:
    if not a and not b:
        return None
    if not a:
        return b
    if not b:
        return a
    return b if b < a else a


@dataclass
class PeopleStore:
    path: Path

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"people": {}}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or not isinstance(raw.get("people"), dict):
            return {"people": {}}
        return raw

    def save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")

    def upsert(self, person: dict[str, Any]) -> dict[str, Any] | None:
        email = person.get("email")
        if not isinstance(email, str) or not email.strip():
            return None
        key = _normalize_email(email)

        data = self.load()
        people = data.setdefault("people", {})
        if not isinstance(people, dict):
            data["people"] = {}
            people = data["people"]

        existing = people.get(key)
        if not isinstance(existing, dict):
            existing = {}

        merged = dict(existing)
        merged["email"] = email.strip()
        merged.setdefault("created_at", _now_iso())
        merged["updated_at"] = _now_iso()

        for field in ("display_name", "given_name", "family_name", "resource_name"):
            v = person.get(field)
            if isinstance(v, str) and v.strip():
                if not merged.get(field):
                    merged[field] = v.strip()
                else:
                    # Keep the first non-empty value to avoid thrash across sources.
                    pass

        source = person.get("source")
        if isinstance(source, str) and source.strip():
            merged.setdefault("sources", [])
            if isinstance(merged["sources"], list) and source not in merged["sources"]:
                merged["sources"].append(source)

        last_calendar_seen_at = person.get("last_calendar_seen_at")
        if isinstance(last_calendar_seen_at, str) and last_calendar_seen_at.strip():
            try:
                normalized = iso_to_utc_z(last_calendar_seen_at, default_time_zone="UTC")
                merged["last_calendar_seen_at"] = _max_utc_z(merged.get("last_calendar_seen_at"), normalized)
            except Exception:  # noqa: BLE001
                # Ignore malformed timestamps; keep store resilient.
                pass

        next_calendar_event_at = person.get("next_calendar_event_at")
        if isinstance(next_calendar_event_at, str) and next_calendar_event_at.strip():
            try:
                normalized_next = iso_to_utc_z(next_calendar_event_at, default_time_zone="UTC")
                merged["next_calendar_event_at"] = _min_utc_z(merged.get("next_calendar_event_at"), normalized_next)
            except Exception:  # noqa: BLE001
                pass

        last_email_seen_at = person.get("last_email_seen_at")
        if isinstance(last_email_seen_at, str) and last_email_seen_at.strip():
            try:
                normalized_email_seen = iso_to_utc_z(last_email_seen_at, default_time_zone="UTC")
                merged["last_email_seen_at"] = _max_utc_z(merged.get("last_email_seen_at"), normalized_email_seen)
            except Exception:  # noqa: BLE001
                pass

        people[key] = merged
        self.save(data)
        return merged

    def upsert_many(self, persons: list[dict[str, Any]]) -> dict[str, Any]:
        inserted = 0
        for p in persons:
            if not isinstance(p, dict):
                continue
            if self.upsert(p) is not None:
                inserted += 1
        return {"ok": True, "upserted": inserted}

    def search(self, *, query_text: str, max_results: int = 10, domain_hint: str | None = None) -> dict[str, Any]:
        q = " ".join(query_text.strip().lower().split())
        if not q:
            return {"matches": [], "match_count": 0}
        data = self.load()
        people = data.get("people")
        if not isinstance(people, dict):
            return {"matches": [], "match_count": 0}

        matches: list[dict[str, Any]] = []
        for _, person in people.items():
            if not isinstance(person, dict):
                continue
            email = person.get("email")
            if not isinstance(email, str):
                continue
            if isinstance(domain_hint, str) and domain_hint.strip():
                if not email.lower().endswith("@" + domain_hint.strip().lower()):
                    continue

            hay = " ".join(
                [
                    str(person.get("display_name") or ""),
                    str(person.get("given_name") or ""),
                    str(person.get("family_name") or ""),
                    email,
                ]
            ).lower()
            if q in hay:
                matches.append(person)

        matches = matches[: max(1, min(max_results, 50))]
        return {"matches": matches, "match_count": len(matches)}

    def stats(self) -> dict[str, Any]:
        data = self.load()
        people = data.get("people")
        if not isinstance(people, dict):
            people = {}

        total = 0
        sources_count: dict[str, int] = {}
        latest_updated_at: str | None = None
        for _, person in people.items():
            if not isinstance(person, dict):
                continue
            total += 1
            updated_at = person.get("updated_at")
            if isinstance(updated_at, str) and updated_at:
                if latest_updated_at is None or updated_at > latest_updated_at:
                    latest_updated_at = updated_at
            sources = person.get("sources")
            if isinstance(sources, list):
                for s in sources:
                    if not isinstance(s, str) or not s:
                        continue
                    sources_count[s] = sources_count.get(s, 0) + 1

        return {
            "ok": True,
            "path": str(self.path),
            "total": total,
            "sources_count": sources_count,
            "latest_updated_at": latest_updated_at,
        }
