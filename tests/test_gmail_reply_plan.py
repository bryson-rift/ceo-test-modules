from __future__ import annotations

from ceo_test_modules.gmail.reply import build_reply_plan


def test_build_reply_plan_basic() -> None:
    headers = {
        "from": "Alice <alice@example.com>",
        "reply_to": None,
        "to": "Bryson <bryson@carbonrobotics.com>",
        "cc": None,
        "subject": "Status update",
        "message_id": "<m1@example.com>",
        "references": "<r0@example.com>",
    }
    plan = build_reply_plan(
        thread_id="t1",
        latest_message_headers=headers,
        self_email="bryson@carbonrobotics.com",
        reply_all=False,
        subject_override=None,
    )
    assert plan.to == ["alice@example.com"]
    assert plan.subject.lower().startswith("re:")
    assert plan.in_reply_to == "<m1@example.com>"
    assert "<m1@example.com>" in plan.references

