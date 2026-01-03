from __future__ import annotations

from collections.abc import Mapping


def _first_email(person: Mapping[str, object]) -> str | None:
    emails = person.get("emailAddresses")
    if not isinstance(emails, list):
        return None
    for e in emails:
        if not isinstance(e, Mapping):
            continue
        value = e.get("value")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _best_name(person: Mapping[str, object]) -> dict[str, str | None]:
    names = person.get("names")
    if not isinstance(names, list):
        return {"display_name": None, "given_name": None, "family_name": None}
    for n in names:
        if not isinstance(n, Mapping):
            continue
        display = n.get("displayName")
        given = n.get("givenName")
        family = n.get("familyName")
        return {
            "display_name": display if isinstance(display, str) and display.strip() else None,
            "given_name": given if isinstance(given, str) and given.strip() else None,
            "family_name": family if isinstance(family, str) and family.strip() else None,
        }
    return {"display_name": None, "given_name": None, "family_name": None}


def normalize_person_contact(person: Mapping[str, object], *, source: str = "contacts") -> dict[str, object]:
    email = _first_email(person)
    name = _best_name(person)
    resource_name = person.get("resourceName") if isinstance(person.get("resourceName"), str) else None
    out: dict[str, object] = {
        "resource_name": resource_name,
        "email": email,
        "display_name": name["display_name"],
        "given_name": name["given_name"],
        "family_name": name["family_name"],
        "source": source,
    }
    return out
