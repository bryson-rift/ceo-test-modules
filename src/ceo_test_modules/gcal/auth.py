from __future__ import annotations

import os
from pathlib import Path

from google.auth.transport.requests import Request
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow


def ensure_private_file(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        return


def load_credentials(
    *,
    scopes: list[str],
    credentials_path: Path,
    token_path: Path,
) -> Credentials:
    creds: Credentials | None = None
    if token_path.exists():
        # Do not pass `scopes=` here.
        # If we override scopes on load, google-auth may claim scope coverage that the underlying token does not have,
        # which can lead to confusing 403 "insufficient_scope" errors.
        creds = Credentials.from_authorized_user_file(str(token_path))

    def has_required_scopes(c: Credentials | None) -> bool:
        if c is None:
            return False
        try:
            return bool(c.has_scopes(scopes))
        except Exception:  # noqa: BLE001
            # Be conservative; force re-consent if we can't verify scope coverage.
            return False

    if not creds or not creds.valid or not has_required_scopes(creds):
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                # Common case: token was minted with a narrower scope set and cannot be refreshed with new scopes.
                # Fall back to a fresh OAuth flow to re-consent with the requested scopes.
                creds = None
        else:
            creds = None

        if creds is None or not creds.valid or not has_required_scopes(creds):
            if not credentials_path.exists():
                raise FileNotFoundError(
                    f"Google OAuth client file not found: {credentials_path}. "
                    "Restore `credentials.json` (Desktop OAuth client) and rerun."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), scopes)
            creds = flow.run_local_server(port=0)

        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")
        ensure_private_file(token_path)

    return creds
