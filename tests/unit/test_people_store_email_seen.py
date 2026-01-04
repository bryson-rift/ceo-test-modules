from __future__ import annotations

from pathlib import Path

from ceo_test_modules.people.store import PeopleStore


def test_people_store_tracks_last_email_seen_at(tmp_path: Path) -> None:
    store = PeopleStore(path=tmp_path / "people.json")
    store.upsert({"email": "a@example.com", "source": "gmail_seen", "last_email_seen_at": "2026-01-01T00:00:00Z"})
    store.upsert({"email": "a@example.com", "source": "gmail_seen", "last_email_seen_at": "2026-01-02T00:00:00Z"})
    data = store.load()
    person = data["people"]["a@example.com"]
    assert person["last_email_seen_at"] == "2026-01-02T00:00:00Z"

