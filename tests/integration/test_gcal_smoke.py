import os
from pathlib import Path

import pytest


@pytest.mark.skipif(os.getenv("CEO_GCAL_INTEGRATION") != "1", reason="Set CEO_GCAL_INTEGRATION=1 to run")
def test_list_events_smoke() -> None:
    from ceo_test_modules.gcal.api import GCalClient
    from ceo_test_modules.gcal.auth import load_credentials

    credentials_path = Path(os.getenv("CEO_GCAL_CREDENTIALS_PATH") or "credentials.json")
    token_path = Path(os.getenv("CEO_GCAL_TOKEN_PATH") or ".secrets/default/token.json")
    calendar_id = os.getenv("CEO_GCAL_CALENDAR_ID") or "primary"
    time_min = os.getenv("CEO_GCAL_TIME_MIN")
    time_max = os.getenv("CEO_GCAL_TIME_MAX")
    if not time_min or not time_max:
        pytest.skip("Set CEO_GCAL_TIME_MIN and CEO_GCAL_TIME_MAX (RFC3339) for smoke test")

    creds = load_credentials(
        scopes=["https://www.googleapis.com/auth/calendar.readonly"],
        credentials_path=credentials_path,
        token_path=token_path,
    )
    gcal = GCalClient(credentials=creds, google_api_calls=[])
    out = gcal.list_events(calendar_id=calendar_id, time_min_rfc3339=time_min, time_max_rfc3339=time_max, max_results=5)
    assert "events" in out
