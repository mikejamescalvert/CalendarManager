"""Abstract base classes for calendar providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from ..models import CalendarEvent


class CalendarProvider(ABC):
    """Reads events from a calendar source."""

    @abstractmethod
    async def get_events(
        self, start: datetime, end: datetime
    ) -> list[CalendarEvent]:
        ...

    @abstractmethod
    async def test_connection(self) -> bool:
        ...

    @abstractmethod
    async def list_calendars(self) -> list[dict[str, str]]:
        """Return list of available calendars: [{"id": ..., "name": ...}]."""
        ...


class CalendarWriter(ABC):
    """Writes events to a master calendar."""

    @abstractmethod
    async def create_event(self, event: CalendarEvent) -> str:
        """Create event, return the new event ID."""
        ...

    @abstractmethod
    async def update_event(self, event_id: str, event: CalendarEvent) -> None:
        ...

    @abstractmethod
    async def delete_event(self, event_id: str) -> None:
        ...

    @abstractmethod
    async def test_connection(self) -> bool:
        ...
