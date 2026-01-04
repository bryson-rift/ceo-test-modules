from __future__ import annotations

import base64
from email.message import EmailMessage
from email.policy import SMTP
from typing import Iterable


def _norm_addr_list(values: Iterable[str] | None) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for v in values:
        if not isinstance(v, str):
            continue
        s = v.strip()
        if s:
            out.append(s)
    return out


def build_raw_message(
    *,
    to: list[str],
    subject: str,
    body_text: str | None = None,
    body_html: str | None = None,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
    from_addr: str | None = None,
    reply_to: str | None = None,
    in_reply_to: str | None = None,
    references: list[str] | None = None,
) -> str:
    """
    Build a Gmail API `raw` message (base64url encoded RFC 5322 bytes).

    Gmail will send with the authenticated user's account; `from_addr` is optional and may be ignored
    unless the account has configured "send as" aliases.
    """
    to_list = _norm_addr_list(to)
    if not to_list:
        raise ValueError("to must contain at least one recipient")
    subj = (subject or "").strip()
    if not subj:
        raise ValueError("subject must be non-empty")

    msg = EmailMessage(policy=SMTP)
    msg["To"] = ", ".join(to_list)
    msg["Subject"] = subj

    cc_list = _norm_addr_list(cc)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    bcc_list = _norm_addr_list(bcc)
    if bcc_list:
        msg["Bcc"] = ", ".join(bcc_list)

    if isinstance(from_addr, str) and from_addr.strip():
        msg["From"] = from_addr.strip()
    if isinstance(reply_to, str) and reply_to.strip():
        msg["Reply-To"] = reply_to.strip()

    if isinstance(in_reply_to, str) and in_reply_to.strip():
        msg["In-Reply-To"] = in_reply_to.strip()
    refs = _norm_addr_list(references)
    if refs:
        msg["References"] = " ".join(refs)

    text = (body_text or "").strip()
    html = (body_html or "").strip()
    if not text and not html:
        raise ValueError("body_text or body_html must be provided")

    if html and text:
        msg.set_content(text)
        msg.add_alternative(html, subtype="html")
    elif html:
        msg.add_alternative(html, subtype="html")
    else:
        msg.set_content(text)

    raw_bytes = msg.as_bytes()
    return base64.urlsafe_b64encode(raw_bytes).decode("ascii")

