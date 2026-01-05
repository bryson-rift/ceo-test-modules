from __future__ import annotations

import pytest

from ceo_test_modules.workflows.common import TEST_EMAILS, compute_time_window, enforce_test_recipients, normalize_emails


def test_normalize_emails_dedupes_and_lowercases() -> None:
    out = normalize_emails([" A@B.com ", "a@b.com", ""])
    assert out == ["a@b.com"]


def test_enforce_test_recipients_blocks_by_default() -> None:
    with pytest.raises(ValueError):
        enforce_test_recipients(["not-test@example.com"], allow_non_test=False)


def test_enforce_test_recipients_allows_test_set() -> None:
    enforce_test_recipients(list(TEST_EMAILS), allow_non_test=False)


def test_compute_time_window_rejects_both_start_and_in_minutes() -> None:
    with pytest.raises(ValueError):
        compute_time_window(time_zone="America/Los_Angeles", start_rfc3339="2026-01-01T10:00:00-08:00", in_minutes=30, duration_minutes=15)


def test_compute_time_window_returns_rfc3339() -> None:
    w = compute_time_window(time_zone="America/Los_Angeles", start_rfc3339="2026-01-01T10:00:00-08:00", in_minutes=None, duration_minutes=15)
    assert w.start_rfc3339.startswith("2026-01-01T10:00:00")
    assert "T" in w.end_rfc3339

