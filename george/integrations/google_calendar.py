"""
Google Calendar integration.

On first run this will open a browser to complete OAuth2 consent.
After that the token is cached in GOOGLE_TOKEN_FILE and refreshed automatically.

Scopes required (set in Google Cloud Console):
  https://www.googleapis.com/auth/calendar
"""

import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar"]

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    _GOOGLE_AVAILABLE = True
except ImportError:
    _GOOGLE_AVAILABLE = False
    logger.warning(
        "Google API libraries not installed. "
        "Run: pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
    )


class GoogleCalendarIntegration:
    def __init__(
        self,
        credentials_file: str = "credentials.json",
        token_file: str = "token.json",
        calendar_ids: Optional[List[str]] = None,
        lookahead_days: int = 7,
    ):
        if not _GOOGLE_AVAILABLE:
            raise RuntimeError("Google API libraries are required.")
        self.credentials_file = Path(credentials_file)
        self.token_file = Path(token_file)
        self.calendar_ids = calendar_ids or ["primary"]
        self.lookahead_days = lookahead_days
        self._service = None

    def _get_credentials(self) -> "Credentials":
        creds = None

        if self.token_file.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                logger.info("Refreshing Google OAuth token...")
                creds.refresh(Request())
            else:
                if not self.credentials_file.exists():
                    raise FileNotFoundError(
                        f"Google credentials file not found: {self.credentials_file}\n"
                        "Download it from Google Cloud Console > APIs & Services > Credentials."
                    )
                logger.info("Starting Google OAuth2 flow — browser will open...")
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.credentials_file), SCOPES
                )
                creds = flow.run_local_server(port=0)

            # Save for next run
            self.token_file.write_text(creds.to_json())
            logger.info("Google token saved to %s", self.token_file)

        return creds

    def _get_service(self):
        if self._service is None:
            creds = self._get_credentials()
            self._service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        return self._service

    # ------------------------------------------------------------------
    # Read events
    # ------------------------------------------------------------------

    def get_events(self) -> List[Dict[str, Any]]:
        """Return calendar events for the next LOOKAHEAD_DAYS days."""
        service = self._get_service()
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(days=self.lookahead_days)

        events: List[Dict] = []
        for cal_id in self.calendar_ids:
            try:
                result = (
                    service.events()
                    .list(
                        calendarId=cal_id,
                        timeMin=now.isoformat(),
                        timeMax=cutoff.isoformat(),
                        singleEvents=True,
                        orderBy="startTime",
                        maxResults=50,
                    )
                    .execute()
                )
                for item in result.get("items", []):
                    start = item.get("start", {})
                    end = item.get("end", {})
                    events.append({
                        "id": item.get("id"),
                        "title": item.get("summary", "Untitled Event"),
                        "description": item.get("description", ""),
                        "location": item.get("location", ""),
                        "start": start.get("dateTime") or start.get("date"),
                        "end": end.get("dateTime") or end.get("date"),
                        "all_day": "date" in start,
                        "calendar_id": cal_id,
                        "source": "google_calendar",
                    })
            except HttpError as exc:
                logger.error("Google Calendar error for '%s': %s", cal_id, exc)

        logger.info("Google Calendar: fetched %d events", len(events))
        return events

    # ------------------------------------------------------------------
    # Write events / tasks
    # ------------------------------------------------------------------

    def create_event(
        self,
        title: str,
        start_dt: datetime,
        end_dt: Optional[datetime] = None,
        description: str = "",
        calendar_id: str = "primary",
    ) -> Optional[str]:
        """
        Create a calendar event and return its ID.
        If end_dt is omitted, the event lasts 1 hour.
        """
        service = self._get_service()
        if end_dt is None:
            end_dt = start_dt + timedelta(hours=1)

        body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": start_dt.isoformat()},
            "end": {"dateTime": end_dt.isoformat()},
        }
        try:
            created = service.events().insert(calendarId=calendar_id, body=body).execute()
            logger.info("Created calendar event: %s (id=%s)", title, created["id"])
            return created["id"]
        except HttpError as exc:
            logger.error("Failed to create calendar event '%s': %s", title, exc)
            return None

    def fetch_all(self) -> Dict[str, Any]:
        """Top-level method called by main.py."""
        try:
            events = self.get_events()
            return {"events": events, "errors": []}
        except Exception as exc:
            msg = f"Google Calendar integration failed: {exc}"
            logger.error(msg, exc_info=True)
            return {"events": [], "errors": [msg]}
