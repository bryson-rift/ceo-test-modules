from __future__ import annotations


from ceo_test_modules.cli.main import _build_chat_response


def test_injects_people_matches_when_assistant_text_generic() -> None:
    resp = _build_chat_response(
        conversation_id="c1",
        turn_id=1,
        user_input="What is Don Mennie's email?",
        assistant_text="Anything else I can help with?",
        time_zone="America/Los_Angeles",
        tool_calls=[{"name": "people_search", "tool_use_id": "t1", "input": {"query_text": "Don Mennie"}}],
        tool_results=[
            {
                "name": "people_search",
                "tool_use_id": "t1",
                "is_error": False,
                "output": {
                    "matches": [{"display_name": "Mennie, Don", "email": "dmennie@spencerfluidpower.com"}],
                    "match_count": 1,
                },
            }
        ],
    )
    assert "dmennie@spencerfluidpower.com" in resp["assistant_text"]


def test_injects_event_list_when_assistant_text_generic() -> None:
    resp = _build_chat_response(
        conversation_id="c1",
        turn_id=1,
        user_input="What does my schedule look like tomorrow?",
        assistant_text="Anything else?",
        time_zone="America/Los_Angeles",
        tool_calls=[{"name": "gcal_list_events", "tool_use_id": "t1", "input": {"time_min_rfc3339": "...", "time_max_rfc3339": "..."}}],
        tool_results=[
            {
                "name": "gcal_list_events",
                "tool_use_id": "t1",
                "is_error": False,
                "output": {
                    "events": [
                        {"start": "2026-01-04T09:00:00-08:00", "end": "2026-01-04T09:30:00-08:00", "summary": "Standup"}
                    ]
                },
            }
        ],
    )
    assert "Standup" in resp["assistant_text"]


def test_does_not_override_non_generic_assistant_text() -> None:
    original = "Don Mennie is dmennie@spencerfluidpower.com. Anything else?"
    resp = _build_chat_response(
        conversation_id="c1",
        turn_id=1,
        user_input="What is Don Mennie's email?",
        assistant_text=original,
        time_zone="America/Los_Angeles",
        tool_calls=[],
        tool_results=[],
    )
    assert resp["assistant_text"] == original

