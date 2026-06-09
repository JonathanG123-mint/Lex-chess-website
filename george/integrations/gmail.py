"""
Gmail integration — scans for academic emails from professors and LMS systems.

Uses the same OAuth2 token as Google Calendar (shared token file).
Scopes required:
  https://www.googleapis.com/auth/gmail.readonly
"""

import base64
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar",
]

try:
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    _GOOGLE_AVAILABLE = True
except ImportError:
    _GOOGLE_AVAILABLE = False


class GmailIntegration:
    def __init__(
        self,
        credentials_file: str = "credentials.json",
        token_file: str = "token.json",
        search_query: str = "",
        max_results: int = 30,
    ):
        if not _GOOGLE_AVAILABLE:
            raise RuntimeError("Google API libraries are required.")
        self.credentials_file = Path(credentials_file)
        self.token_file = Path(token_file)
        self.search_query = search_query or (
            "from:(canvas OR blackboard OR ashland.edu OR northcentralstate.edu) newer_than:7d"
        )
        self.max_results = max_results
        self._service = None

    def _get_credentials(self) -> "Credentials":
        creds = None
        if self.token_file.exists():
            creds = Credentials.from_authorized_user_file(str(self.token_file), SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not self.credentials_file.exists():
                    raise FileNotFoundError(
                        f"Google credentials file not found: {self.credentials_file}"
                    )
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(self.credentials_file), SCOPES
                )
                creds = flow.run_local_server(port=0)
            self.token_file.write_text(creds.to_json())
        return creds

    def _get_service(self):
        if self._service is None:
            creds = self._get_credentials()
            self._service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        return self._service

    # ------------------------------------------------------------------

    def search_messages(self, query: str = "", max_results: int = None) -> List[Dict]:
        """
        Search Gmail and return a list of message summaries.
        Each message includes subject, sender, date, snippet, and importance flag.
        """
        service = self._get_service()
        query = query or self.search_query
        max_results = max_results or self.max_results

        messages: List[Dict] = []
        try:
            result = (
                service.users()
                .messages()
                .list(userId="me", q=query, maxResults=max_results)
                .execute()
            )
            raw_list = result.get("messages", [])

            for raw in raw_list:
                try:
                    msg = service.users().messages().get(
                        userId="me",
                        id=raw["id"],
                        format="metadata",
                        metadataHeaders=["Subject", "From", "Date"],
                    ).execute()

                    headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
                    labels = msg.get("labelIds", [])

                    messages.append({
                        "id": raw["id"],
                        "subject": headers.get("Subject", "(no subject)"),
                        "from": headers.get("From", ""),
                        "date": headers.get("Date", ""),
                        "snippet": msg.get("snippet", ""),
                        "important": "IMPORTANT" in labels or "STARRED" in labels,
                        "unread": "UNREAD" in labels,
                        "labels": labels,
                        "source": "gmail",
                    })
                except HttpError as exc:
                    logger.warning("Could not fetch Gmail message %s: %s", raw["id"], exc)

        except HttpError as exc:
            logger.error("Gmail search failed: %s", exc)
            raise

        logger.info("Gmail: found %d matching messages", len(messages))
        return messages

    def fetch_all(self) -> Dict[str, Any]:
        """Top-level method called by main.py."""
        try:
            messages = self.search_messages()
            return {"messages": messages, "errors": []}
        except Exception as exc:
            msg = f"Gmail integration failed: {exc}"
            logger.error(msg, exc_info=True)
            return {"messages": [], "errors": [msg]}
