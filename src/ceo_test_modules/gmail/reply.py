from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ceo_test_modules.gmail.headers import first_address, split_references


@dataclass(frozen=True)
class ReplyDraftPlan:
    to: list[str]
    cc: list[str]
    subject: str
    thread_id: str
    in_reply_to: str | None
    references: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "to": self.to,
            "cc": self.cc,
            "subject": self.subject,
            "thread_id": self.thread_id,
            "in_reply_to": self.in_reply_to,
            "references": self.references,
        }


def _normalize_email(s: str) -> str:
    return (s or "").strip().lower()


def build_reply_plan(
    *,
    thread_id: str,
    latest_message_headers: dict[str, Any],
    self_email: str | None,
    reply_all: bool,
    subject_override: str | None,
) -> ReplyDraftPlan:
    hdrs = latest_message_headers or {}
    subject = subject_override or (hdrs.get("subject") if isinstance(hdrs.get("subject"), str) else "") or "Re:"
    subject = subject.strip()
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    self_e = _normalize_email(self_email or "")

    reply_to = hdrs.get("reply_to") if isinstance(hdrs.get("reply_to"), str) else ""
    from_hdr = hdrs.get("from") if isinstance(hdrs.get("from"), str) else ""
    to_hdr = hdrs.get("to") if isinstance(hdrs.get("to"), str) else ""
    cc_hdr = hdrs.get("cc") if isinstance(hdrs.get("cc"), str) else ""

    primary = first_address(reply_to) or first_address(from_hdr)
    to_list: list[str] = []
    if primary:
        to_list.append(primary)

    cc_list: list[str] = []
    if reply_all:
        for v in (to_hdr, cc_hdr):
            for addr in v.split(","):
                email = first_address(addr) if ("@" in addr) else None
                if email:
                    cc_list.append(email)

    def dedupe(items: list[str]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for x in items:
            e = _normalize_email(x)
            if not e or e in seen:
                continue
            if self_e and e == self_e:
                continue
            seen.add(e)
            out.append(e)
        return out

    to_list = dedupe(to_list)
    cc_list = dedupe(cc_list)

    msg_id = hdrs.get("message_id") if isinstance(hdrs.get("message_id"), str) else None
    in_reply_to = msg_id.strip() if isinstance(msg_id, str) and msg_id.strip() else None

    references: list[str] = []
    refs_hdr = hdrs.get("references") if isinstance(hdrs.get("references"), str) else ""
    if refs_hdr:
        references.extend(split_references(refs_hdr))
    if in_reply_to and in_reply_to not in references:
        references.append(in_reply_to)

    return ReplyDraftPlan(
        to=to_list,
        cc=cc_list,
        subject=subject,
        thread_id=thread_id,
        in_reply_to=in_reply_to,
        references=references,
    )

