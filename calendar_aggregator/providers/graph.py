"""Microsoft Graph calendar provider and writer using httpx + REST API."""

from __future__ import annotations

import logging
from datetime import datetime

import httpx
import msal
from tenacity import retry, stop_after_attempt, wait_exponential

from ..config import MasterCalendarConfig, SourceConfig
from ..models import (
    Attendee,
    AuthMode,
    CalendarEvent,
    EventStatus,
    ResponseStatus,
)
from .base import CalendarProvider, CalendarWriter

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"
GRAPH_SCOPES_DELEGATED = ["Calendars.Read"]
GRAPH_SCOPES_DELEGATED_WRITE = ["Calendars.ReadWrite"]


class GraphAuth:
    """Handles MSAL auth for both delegated and app-only flows."""

    def __init__(
        self,
        tenant_id: str,
        client_id: str,
        client_secret: str = "",
        auth_mode: AuthMode = AuthMode.DELEGATED,
        user_email: str = "",
    ):
        self.tenant_id = tenant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.auth_mode = auth_mode
        self.user_email = user_email
        self._app: msal.PublicClientApplication | msal.ConfidentialClientApplication | None = None
        self._token_cache = msal.SerializableTokenCache()

    @property
    def authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.tenant_id}"

    def _get_app(self) -> msal.PublicClientApplication | msal.ConfidentialClientApplication:
        if self._app is None:
            if self.auth_mode == AuthMode.APP_ONLY:
                self._app = msal.ConfidentialClientApplication(
                    self.client_id,
                    authority=self.authority,
                    client_credential=self.client_secret,
                    token_cache=self._token_cache,
                )
            else:
                self._app = msal.PublicClientApplication(
                    self.client_id,
                    authority=self.authority,
                    token_cache=self._token_cache,
                )
        return self._app

    async def get_token(self, scopes: list[str] | None = None) -> str:
        app = self._get_app()

        if self.auth_mode == AuthMode.APP_ONLY:
            result = app.acquire_token_for_client(
                scopes=["https://graph.microsoft.com/.default"]
            )
        else:
            if scopes is None:
                scopes = GRAPH_SCOPES_DELEGATED
            accounts = app.get_accounts()
            if accounts:
                result = app.acquire_token_silent(scopes, account=accounts[0])
            else:
                result = None

            if not result:
                # Interactive device code flow
                flow = app.initiate_device_flow(scopes=scopes)
                if "user_code" not in flow:
                    raise RuntimeError(f"Device flow failed: {flow.get('error_description', 'unknown error')}")
                logger.info(
                    "To sign in, visit https://microsoft.com/devicelogin and enter code: %s",
                    flow["user_code"],
                )
                print(f"\n  To sign in, visit https://microsoft.com/devicelogin")
                print(f"  Enter code: {flow['user_code']}\n")
                result = app.acquire_token_by_device_flow(flow)

        if "access_token" not in result:
            error = result.get("error_description", result.get("error", "unknown"))
            raise RuntimeError(f"Failed to acquire token: {error}")

        return result["access_token"]

    @property
    def user_endpoint_prefix(self) -> str:
        if self.auth_mode == AuthMode.APP_ONLY and self.user_email:
            return f"{GRAPH_BASE}/users/{self.user_email}"
        return f"{GRAPH_BASE}/me"


class GraphProvider(CalendarProvider):
    def __init__(self, source_name: str, config: SourceConfig):
        self.source_name = source_name
        self.config = config
        self.auth = GraphAuth(
            tenant_id=config.tenant_id,
            client_id=config.client_id,
            client_secret=config.client_secret,
            auth_mode=config.auth_mode,
            user_email=config.user_email,
        )
        self.color = config.color

    async def _headers(self) -> dict[str, str]:
        token = await self.auth.get_token()
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def get_events(
        self, start: datetime, end: datetime
    ) -> list[CalendarEvent]:
        headers = await self._headers()
        prefix = self.auth.user_endpoint_prefix
        url = (
            f"{prefix}/calendarView"
            f"?startDateTime={start.isoformat()}"
            f"&endDateTime={end.isoformat()}"
            f"&$top=500"
            f"&$select=id,subject,start,end,organizer,location,bodyPreview,"
            f"isAllDay,isCancelled,attendees,isOnlineMeeting,onlineMeeting"
        )

        all_events: list[CalendarEvent] = []
        async with httpx.AsyncClient(timeout=30.0) as client:
            while url:
                resp = await client.get(url, headers=headers)
                resp.raise_for_status()
                data = resp.json()

                for item in data.get("value", []):
                    event = self._parse_event(item)
                    if event:
                        all_events.append(event)

                url = data.get("@odata.nextLink")

        return all_events

    async def test_connection(self) -> bool:
        try:
            headers = await self._headers()
            prefix = self.auth.user_endpoint_prefix
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{prefix}/calendars?$top=1", headers=headers)
                return resp.status_code == 200
        except Exception:
            return False

    async def list_calendars(self) -> list[dict[str, str]]:
        headers = await self._headers()
        prefix = self.auth.user_endpoint_prefix
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{prefix}/calendars?$select=id,name", headers=headers
            )
            resp.raise_for_status()
            data = resp.json()
        return [
            {"id": cal["id"], "name": cal["name"]}
            for cal in data.get("value", [])
        ]

    def _parse_event(self, item: dict) -> CalendarEvent | None:
        try:
            start_raw = item.get("start", {})
            end_raw = item.get("end", {})
            start_dt = datetime.fromisoformat(start_raw.get("dateTime", ""))
            end_dt = datetime.fromisoformat(end_raw.get("dateTime", ""))

            organizer_data = item.get("organizer", {}).get("emailAddress", {})
            organizer = organizer_data.get("address", "")

            location_data = item.get("location", {})
            location = location_data.get("displayName", "")

            is_cancelled = item.get("isCancelled", False)
            status = EventStatus.CANCELLED if is_cancelled else EventStatus.CONFIRMED

            attendees = []
            for att in item.get("attendees", []):
                email_data = att.get("emailAddress", {})
                status_data = att.get("status", {})
                resp_str = status_data.get("response", "none").lower()
                resp_map = {
                    "accepted": ResponseStatus.ACCEPTED,
                    "tentativelyaccepted": ResponseStatus.TENTATIVE,
                    "declined": ResponseStatus.DECLINED,
                }
                attendees.append(
                    Attendee(
                        email=email_data.get("address", ""),
                        name=email_data.get("name", ""),
                        response=resp_map.get(resp_str, ResponseStatus.NONE),
                    )
                )

            online_meeting = item.get("onlineMeeting") or {}
            online_url = online_meeting.get("joinUrl", "")

            return CalendarEvent(
                id=item["id"],
                source_name=self.source_name,
                source_event_id=item["id"],
                subject=item.get("subject", ""),
                start=start_dt,
                end=end_dt,
                organizer=organizer,
                location=location,
                body_preview=item.get("bodyPreview", "")[:200],
                is_all_day=item.get("isAllDay", False),
                status=status,
                attendees=attendees,
                is_online_meeting=item.get("isOnlineMeeting", False),
                online_meeting_url=online_url,
                color=self.color,
            )
        except (KeyError, ValueError) as e:
            logger.warning("Failed to parse Graph event: %s", e)
            return None


class GraphWriter(CalendarWriter):
    def __init__(self, config: MasterCalendarConfig):
        self.config = config
        self.auth = GraphAuth(
            tenant_id=config.tenant_id,
            client_id=config.client_id,
            client_secret=config.client_secret,
            auth_mode=config.auth_mode,
            user_email=config.user_email,
        )
        self.calendar_id = config.calendar_id

    async def _headers(self, write: bool = True) -> dict[str, str]:
        scopes = GRAPH_SCOPES_DELEGATED_WRITE if write else GRAPH_SCOPES_DELEGATED
        token = await self.auth.get_token(scopes=scopes)
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    def _events_url(self, event_id: str = "") -> str:
        prefix = self.auth.user_endpoint_prefix
        if self.calendar_id:
            base = f"{prefix}/calendars/{self.calendar_id}/events"
        else:
            base = f"{prefix}/events"
        if event_id:
            return f"{base}/{event_id}"
        return base

    @staticmethod
    def _event_to_body(event: CalendarEvent) -> dict:
        body: dict = {
            "subject": f"[{event.source_name}] {event.subject}",
            "start": {
                "dateTime": event.start.isoformat(),
                "timeZone": "UTC",
            },
            "end": {
                "dateTime": event.end.isoformat(),
                "timeZone": "UTC",
            },
            "isAllDay": event.is_all_day,
        }
        if event.location:
            body["location"] = {"displayName": event.location}
        parts = []
        if event.organizer:
            parts.append(f"Organizer: {event.organizer}")
        if event.online_meeting_url:
            parts.append(f"Meeting link: {event.online_meeting_url}")
        parts.append(f"Source: {event.source_name}")
        if event.body_preview:
            parts.append(f"\n{event.body_preview}")
        body["body"] = {"contentType": "text", "content": "\n".join(parts)}
        return body

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def create_event(self, event: CalendarEvent) -> str:
        headers = await self._headers()
        url = self._events_url()
        body = self._event_to_body(event)
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            return resp.json()["id"]

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def update_event(self, event_id: str, event: CalendarEvent) -> None:
        headers = await self._headers()
        url = self._events_url(event_id)
        body = self._event_to_body(event)
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.patch(url, headers=headers, json=body)
            resp.raise_for_status()

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def delete_event(self, event_id: str) -> None:
        headers = await self._headers()
        url = self._events_url(event_id)
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.delete(url, headers=headers)
            resp.raise_for_status()

    async def test_connection(self) -> bool:
        try:
            headers = await self._headers(write=False)
            prefix = self.auth.user_endpoint_prefix
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(f"{prefix}/calendars?$top=1", headers=headers)
                return resp.status_code == 200
        except Exception:
            return False
