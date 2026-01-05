from __future__ import annotations

from email.utils import getaddresses


def parse_email_addresses(header_value: str) -> list[tuple[str | None, str]]:
    """
    Parse a single RFC-ish header string into (display_name, email) tuples.
    """
    pairs: list[tuple[str | None, str]] = []
    for name, addr in getaddresses([header_value or ""]):
        email = (addr or "").strip()
        if not email:
            continue
        display = (name or "").strip()
        pairs.append((display if display else None, email))
    return pairs


def first_address(header_value: str) -> str | None:
    for _, email in parse_email_addresses(header_value):
        if email:
            return email
    return None


def split_references(header_value: str) -> list[str]:
    """
    Extract message-id-ish tokens from a References header.
    """
    s = (header_value or "").strip()
    if not s:
        return []
    out: list[str] = []
    for tok in s.replace("\n", " ").replace("\r", " ").split():
        t = tok.strip()
        if not t:
            continue
        out.append(t)
    return out

