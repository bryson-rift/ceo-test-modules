from pathlib import Path

from ceo_test_modules.people.store import PeopleStore


def test_people_store_upsert_and_search(tmp_path: Path) -> None:
    store = PeopleStore(path=tmp_path / "people.json")
    stats0 = store.stats()
    assert stats0["ok"] is True
    assert stats0["total"] == 0
    out1 = store.upsert(
        {
            "email": "Alex@carbonrobotics.com",
            "display_name": "Alex R",
            "source": "manual",
        }
    )
    assert out1 is not None
    out2 = store.upsert({"email": "sam@carbonrobotics.com", "display_name": "Sam", "source": "calendar_seen"})
    assert out2 is not None
    stats1 = store.stats()
    assert stats1["total"] == 2
    assert stats1["sources_count"]["manual"] == 1
    assert stats1["sources_count"]["calendar_seen"] == 1

    res = store.search(query_text="alex", max_results=10, domain_hint="carbonrobotics.com")
    assert res["match_count"] == 1
    assert res["matches"][0]["email"].lower() == "alex@carbonrobotics.com"
