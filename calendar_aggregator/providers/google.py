"""Google Calendar provider and writer."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from tenacity import retry, stop_after_attempt, wait_exponential

from ..config import MasterCalendarConfig, SourceConfig
from ..models import (
    Attendee,
    CalendarEvent,
    EventStatus,
    ResponseStatus,
)
from .base import CalendarProvider, CalendarWriter

logger = logging.getLogger(__name__)

SCOPES_READ = ["https://www.googleapis.com/auth/calendar.readonly"]
SCOPES_WRITE = ["https://www.googleapis.com/auth/calendar"]


def _get_google_creds(
    credentials_path: str,
    token_path: str = "token.json",
    scopes: list[str] | None = None,
) -> Credentials:
    """Get or refresh Google OAuth credentials."""
    scopes = scopes or SCOPES_READ
    creds = None

    token_file = Path(token_path)
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), scopes)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(credentials_path, scopes)
            creds = flow.run_local_server(port=0)
        with open(token_path, "w") as f:
            f.write(creds.to_json())

    return creds


class GoogleProvider(CalendarProvider):
    def __init__(self, source_name: str, config: SourceConfig):
        self.source_name = source_name
        self.config = config
        self.calendar_id = config.calendar_id or "primary"
        self.credentials_path = config.credentials_path
        self.color = config.color
        self._token_path = f"token_{source_name.replace(' ', '_').lower()}.json"

    def _get_service(self, write: bool = False):
        scopes = SCOPES_WRITE if write else SCOPES_READ
        creds = _get_google_creds(self.credentials_path, self._token_path, scopes)
        return build("calendar", "v3", credentials=creds)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_events(
        self, start: datetime, end: datetime
    ) -> list[CalendarEvent]:
        service = self._get_service()
        events_result = (
            service.events()
            .list(
                calendarId=self.calendar_id,
                timeMin=start.isoformat() + "Z",
                timeMax=end.isoformat() + "Z",
                maxResults=500,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )

        result: list[CalendarEvent] = []
        for item in events_result.get("items", []):
            event = self._parse_event(item)
            if event:
                result.append(event)
        return result

    async def test_connection(self) -> bool:
        try:
            service = self._get_service()
            service.calendarList().list(maxResults=1).execute()
            return True
        except Exception:
            return False

    async def list_calendars(self) -> list[dict[str, str]]:
        service = self._get_service()
        result = service.calendarList().list().execute()
        return [
            {"id": cal["id"], "name": cal.get("summary", cal["id"])}
            for cal in result.get("items", [])
        ]

    def _parse_event(self, item: dict) -> CalendarEvent | None:
        try:
            start_raw = item.get("start", {})
            end_raw = item.get("end", {})

            # Google uses dateTime for timed events, date for all-day
            is_all_day = "date" in start_raw and "dateTime" not in start_raw
            if is_all_day:
                start_dt = datetime.fromisoformat(start_raw["date"])
                end_dt = datetime.fromisoformat(end_raw.get("date", start_raw["date"]))
            else:
                start_dt = datetime.fromisoformat(start_raw.get("dateTime", ""))
                end_dt = datetime.fromisoformat(end_raw.get("dateTime", ""))

            status_str = item.get("status", "confirmed").lower()
            status_map = {
                "confirmed": EventStatus.CONFIRMED,
                "tentative": EventStatus.TENTATIVE,
                "cancelled": EventStatus.CANCELLED,
            }
            status = status_map.get(status_str, EventStatus.CONFIRMED)

            organizer_data = item.get("organizer", {})
            organizer = organizer_data.get("email", "")

            attendees = []
            for att in item.get("attendees", []):
                resp_str = att.get("responseStatus", "needsAction").lower()
                resp_map = {
                    "accepted": ResponseStatus.ACCEPTED,
                    "tentative": ResponseStatus.TENTATIVE,
                    "declined": ResponseStatus.DECLINED,
                }
                attendees.append(
                    Attendee(
                        email=att.get("email", ""),
                        name=att.get("displayName", ""),
                        response=resp_map.get(resp_str, ResponseStatus.NONE),
                        is_organizer=att.get("organizer", False),
                    )
                )

            conference = item.get("conferenceData", {})
            entry_points = conference.get("entryPoints", [])
            online_url = ""
            for ep in entry_points:
                if ep.get("entryPointType") == "video":
                    online_url = ep.get("uri", "")
                    break

            return CalendarEvent(
                id=item["id"],
                source_name=self.source_name,
                source_event_id=item["id"],
                subject=item.get("summary", ""),
                start=start_dt,
                end=end_dt,
                organizer=organizer,
                location=item.get("location", ""),
                body_preview=item.get("description", "")[:200] if item.get("description") else "",
                is_all_day=is_all_day,
                status=status,
                attendees=attendees,
                is_online_meeting=bool(online_url),
                online_meeting_url=online_url,
                color=self.color,
            )
        except (KeyError, ValueError) as e:
            logger.warning("Failed to parse Google event: %s", e)
            return None


class GoogleWriter(CalendarWriter):
    def __init__(self, config: MasterCalendarConfig):
        self.config = config
        self.calendar_id = config.calendar_id or "primary"
        self.credentials_path = config.credentials_path if hasattr(config, "credentials_path") else ""
        self._token_path = "token_master_google.json"

    def _get_service(self):
        creds = _get_google_creds(self.credentials_path, self._token_path, SCOPES_WRITE)
        return build("calendar", "v3", credentials=creds)

    @staticmethod
    def _event_to_body(event: CalendarEvent) -> dict:
        body: dict = {
            "summary": f"[{event.source_name}] {event.subject}",
            "start": {"dateTime": event.start.isoformat(), "timeZone": "UTC"},
            "end": {"dateTime": event.end.isoformat(), "timeZone": "UTC"},
        }
        if event.location:
            body["location"] = event.location

        parts = []
        if event.organizer:
            parts.append(f"Organizer: {event.organizer}")
        if event.online_meeting_url:
            parts.append(f"Meeting link: {event.online_meeting_url}")
        parts.append(f"Source: {event.source_name}")
        if event.body_preview:
            parts.append(f"\n{event.body_preview}")
        body["description"] = "\n".join(parts)
        return body

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def create_event(self, event: CalendarEvent) -> str:
        service = self._get_service()
        result = (
            service.events()
            .insert(calendarId=self.calendar_id, body=self._event_to_body(event))
            .execute()
        )
        return result["id"]

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def update_event(self, event_id: str, event: CalendarEvent) -> None:
        service = self._get_service()
        service.events().update(
            calendarId=self.calendar_id,
            eventId=event_id,
            body=self._event_to_body(event),
        ).execute()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def delete_event(self, event_id: str) -> None:
        service = self._get_service()
        service.events().delete(
            calendarId=self.calendar_id, eventId=event_id
        ).execute()

    async def test_connection(self) -> bool:
        try:
            service = self._get_service()
            service.calendarList().list(maxResults=1).execute()
            return True
        except Exception:
            return False
