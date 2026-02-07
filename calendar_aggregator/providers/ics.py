"""ICS feed calendar provider (read-only)."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
import icalendar
import recurring_ical_events
from tenacity import retry, stop_after_attempt, wait_exponential

from ..models import Attendee, CalendarEvent, EventStatus, ResponseStatus
from .base import CalendarProvider


class ICSProvider(CalendarProvider):
    def __init__(self, source_name: str, ics_url: str, color: str = ""):
        self.source_name = source_name
        self.ics_url = ics_url
        self.color = color

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def _fetch_ics(self) -> str:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(self.ics_url)
            resp.raise_for_status()
            return resp.text

    async def get_events(
        self, start: datetime, end: datetime
    ) -> list[CalendarEvent]:
        raw = await self._fetch_ics()
        cal = icalendar.Calendar.from_ical(raw)

        # Ensure start/end are timezone-aware for recurring_ical_events
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)

        events = recurring_ical_events.of(cal).between(start, end)
        result: list[CalendarEvent] = []

        for component in events:
            if component.name != "VEVENT":
                continue

            dtstart = component.get("DTSTART")
            dtend = component.get("DTEND")
            if not dtstart:
                continue

            start_dt = dtstart.dt if hasattr(dtstart, "dt") else dtstart
            end_dt = dtend.dt if (dtend and hasattr(dtend, "dt")) else start_dt

            # Handle date-only (all-day) events
            is_all_day = not isinstance(start_dt, datetime)
            if is_all_day:
                start_dt = datetime.combine(start_dt, datetime.min.time(), tzinfo=timezone.utc)
                end_dt = datetime.combine(end_dt, datetime.min.time(), tzinfo=timezone.utc)
            elif start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
                end_dt = end_dt.replace(tzinfo=timezone.utc) if end_dt.tzinfo is None else end_dt

            uid = str(component.get("UID", ""))
            summary = str(component.get("SUMMARY", ""))
            location = str(component.get("LOCATION", ""))
            description = str(component.get("DESCRIPTION", ""))
            organizer = component.get("ORGANIZER")
            organizer_str = ""
            if organizer:
                organizer_str = str(organizer).replace("mailto:", "").replace("MAILTO:", "")

            status_str = str(component.get("STATUS", "CONFIRMED")).upper()
            status_map = {
                "CONFIRMED": EventStatus.CONFIRMED,
                "TENTATIVE": EventStatus.TENTATIVE,
                "CANCELLED": EventStatus.CANCELLED,
            }
            status = status_map.get(status_str, EventStatus.CONFIRMED)

            attendees = _parse_attendees(component)

            result.append(
                CalendarEvent(
                    id=uid,
                    source_name=self.source_name,
                    source_event_id=uid,
                    subject=summary,
                    start=start_dt,
                    end=end_dt,
                    organizer=organizer_str,
                    location=location,
                    body_preview=description[:200] if description else "",
                    is_all_day=is_all_day,
                    status=status,
                    attendees=attendees,
                    color=self.color,
                )
            )

        return result

    async def test_connection(self) -> bool:
        try:
            raw = await self._fetch_ics()
            cal = icalendar.Calendar.from_ical(raw)
            return cal is not None
        except Exception:
            return False

    async def list_calendars(self) -> list[dict[str, str]]:
        return [{"id": self.ics_url, "name": self.source_name}]


def _parse_attendees(component: icalendar.Event) -> list[Attendee]:
    attendees: list[Attendee] = []
    raw = component.get("ATTENDEE")
    if raw is None:
        return attendees

    # Can be a single vCalAddress or a list
    if not isinstance(raw, list):
        raw = [raw]

    for att in raw:
        email = str(att).replace("mailto:", "").replace("MAILTO:", "")
        name = str(att.params.get("CN", "")) if hasattr(att, "params") else ""

        partstat = ""
        if hasattr(att, "params"):
            partstat = str(att.params.get("PARTSTAT", "")).upper()

        response_map = {
            "ACCEPTED": ResponseStatus.ACCEPTED,
            "TENTATIVE": ResponseStatus.TENTATIVE,
            "DECLINED": ResponseStatus.DECLINED,
        }
        response = response_map.get(partstat, ResponseStatus.NONE)

        role = ""
        if hasattr(att, "params"):
            role = str(att.params.get("ROLE", "")).upper()

        attendees.append(
            Attendee(
                email=email,
                name=name,
                response=response,
                is_organizer=(role == "CHAIR"),
            )
        )

    return attendees
