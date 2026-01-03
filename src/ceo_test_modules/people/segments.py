from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SegmentResult:
    name: str
    people: list[dict[str, Any]]


def _now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def _parse_utc_z(value: str) -> dt.datetime | None:
    v = value.strip()
    if not v:
        return None
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(v)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc).replace(microsecond=0)


def _as_people_list(store_data: dict[str, Any]) -> list[dict[str, Any]]:
    people = store_data.get("people")
    if not isinstance(people, dict):
        return []
    out: list[dict[str, Any]] = []
    for _, p in people.items():
        if isinstance(p, dict):
            out.append(p)
    return out


def segment_carbon_employees(*, store_data: dict[str, Any], domain: str) -> SegmentResult:
    dom = domain.strip().lower()
    people = _as_people_list(store_data)
    members = []
    for p in people:
        email = p.get("email")
        if isinstance(email, str) and email.lower().endswith("@" + dom):
            members.append(p)
    members.sort(key=lambda x: str(x.get("email") or "").lower())
    return SegmentResult(name="carbon_employees", people=members)


def segment_recency_buckets(*, store_data: dict[str, Any], now: dt.datetime | None = None) -> dict[str, SegmentResult]:
    """
    Buckets are computed from `last_calendar_seen_at` (UTC Z) if present:
    - recency_0_30d, recency_31_60d, recency_61_90d, recency_over_90d, recency_unknown
    """
    now_dt = now or _now_utc()
    buckets: dict[str, list[dict[str, Any]]] = {
        "recency_0_30d": [],
        "recency_31_60d": [],
        "recency_61_90d": [],
        "recency_over_90d": [],
        "recency_unknown": [],
    }
    for p in _as_people_list(store_data):
        last_seen_s = p.get("last_calendar_seen_at")
        if not isinstance(last_seen_s, str) or not last_seen_s.strip():
            buckets["recency_unknown"].append(p)
            continue
        last_seen = _parse_utc_z(last_seen_s)
        if last_seen is None:
            buckets["recency_unknown"].append(p)
            continue
        delta_days = (now_dt - last_seen).days
        if delta_days <= 30:
            buckets["recency_0_30d"].append(p)
        elif delta_days <= 60:
            buckets["recency_31_60d"].append(p)
        elif delta_days <= 90:
            buckets["recency_61_90d"].append(p)
        else:
            buckets["recency_over_90d"].append(p)

    out: dict[str, SegmentResult] = {}
    for name, people in buckets.items():
        people.sort(key=lambda x: str(x.get("email") or "").lower())
        out[name] = SegmentResult(name=name, people=people)
    return out


def segment_members(
    *,
    store_data: dict[str, Any],
    segment: str,
    domain: str,
) -> SegmentResult:
    segment = segment.strip()
    if segment == "carbon_employees":
        return segment_carbon_employees(store_data=store_data, domain=domain)

    buckets = segment_recency_buckets(store_data=store_data)
    if segment in buckets:
        return buckets[segment]

    raise ValueError(
        "unknown segment; expected one of: carbon_employees, recency_0_30d, recency_31_60d, recency_61_90d, recency_over_90d, recency_unknown"
    )


def segment_summary(*, store_data: dict[str, Any], domain: str) -> dict[str, Any]:
    carbon = segment_carbon_employees(store_data=store_data, domain=domain)
    buckets = segment_recency_buckets(store_data=store_data)
    return {
        "carbon_employees": len(carbon.people),
        **{k: len(v.people) for k, v in buckets.items()},
    }

