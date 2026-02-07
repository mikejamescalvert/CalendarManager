"""Core data models for CalendarAggregator."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class EventStatus(str, Enum):
    CONFIRMED = "confirmed"
    TENTATIVE = "tentative"
    CANCELLED = "cancelled"


class ResponseStatus(str, Enum):
    ACCEPTED = "accepted"
    TENTATIVE = "tentative"
    DECLINED = "declined"
    NONE = "none"


class ProviderType(str, Enum):
    MICROSOFT_GRAPH = "microsoft_graph"
    GOOGLE_CALENDAR = "google_calendar"
    ICS_FEED = "ics_feed"


class AuthMode(str, Enum):
    DELEGATED = "delegated"
    APP_ONLY = "app_only"


@dataclass
class Attendee:
    email: str
    name: str = ""
    response: ResponseStatus = ResponseStatus.NONE
    is_organizer: bool = False


@dataclass
class CalendarEvent:
    id: str
    source_name: str
    subject: str
    start: datetime
    end: datetime
    organizer: str = ""
    location: str = ""
    body_preview: str = ""
    is_all_day: bool = False
    status: EventStatus = EventStatus.CONFIRMED
    attendees: list[Attendee] = field(default_factory=list)
    is_online_meeting: bool = False
    online_meeting_url: str = ""
    color: str = ""
    source_event_id: str = ""
    master_event_id: str | None = None

    @property
    def attendee_count(self) -> int:
        return len(self.attendees)

    @property
    def has_declined(self) -> bool:
        """Check if the calendar owner has declined this event."""
        return any(
            a.response == ResponseStatus.DECLINED and not a.is_organizer
            for a in self.attendees
        )

    @property
    def duration_minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60

    def overlaps(self, other: CalendarEvent) -> bool:
        return self.start < other.end and other.start < self.end
