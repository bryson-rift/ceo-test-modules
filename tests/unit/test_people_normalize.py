from ceo_test_modules.people.normalize import normalize_person_contact


def test_normalize_person_contact() -> None:
    raw = {
        "resourceName": "people/c123",
        "names": [{"displayName": "Alex Rivera", "givenName": "Alex", "familyName": "Rivera"}],
        "emailAddresses": [{"value": "alex@carbonrobotics.com"}],
    }
    out = normalize_person_contact(raw)
    assert out["resource_name"] == "people/c123"
    assert out["email"] == "alex@carbonrobotics.com"
    assert out["display_name"] == "Alex Rivera"
    assert out["given_name"] == "Alex"
    assert out["family_name"] == "Rivera"
    assert out["source"] == "contacts"


def test_normalize_person_contact_source_override() -> None:
    raw = {
        "resourceName": "people/c123",
        "names": [{"displayName": "Alex Rivera"}],
        "emailAddresses": [{"value": "alex@carbonrobotics.com"}],
    }
    out = normalize_person_contact(raw, source="other_contacts")
    assert out["source"] == "other_contacts"
