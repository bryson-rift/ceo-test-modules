from __future__ import annotations

from pathlib import Path

from ceo_test_modules.workflows.nudge_log import append_nudge_log, should_send_nudge


def test_nudge_log_cooldown(tmp_path: Path) -> None:
    log = tmp_path / "nudge.jsonl"
    assert should_send_nudge(log_path=log, event_id="e1", attendee_email="a@b.com", cooldown_hours=24) is True
    append_nudge_log(log_path=log, event_id="e1", attendee_email="a@b.com")
    assert should_send_nudge(log_path=log, event_id="e1", attendee_email="a@b.com", cooldown_hours=24) is False

