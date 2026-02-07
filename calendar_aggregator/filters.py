"""Event filtering — attendee count, declined, cancelled, all-day."""

from __future__ import annotations

from dataclasses import dataclass

from .config import SyncConfig
from .models import CalendarEvent, EventStatus


@dataclass
class FilterResult:
    kept: list[CalendarEvent]
    removed: list[CalendarEvent]
    reasons: dict[str, str]  # event_id -> reason


class EventFilter:
    def __init__(self, config: SyncConfig):
        self.min_attendees = config.minimum_attendees
        self.exclude_declined = config.exclude_declined
        self.exclude_cancelled = config.exclude_cancelled

    def apply(self, events: list[CalendarEvent]) -> FilterResult:
        kept: list[CalendarEvent] = []
        removed: list[CalendarEvent] = []
        reasons: dict[str, str] = {}

        for event in events:
            reason = self._should_exclude(event)
            if reason:
                removed.append(event)
                reasons[event.id] = reason
            else:
                kept.append(event)

        return FilterResult(kept=kept, removed=removed, reasons=reasons)

    def _should_exclude(self, event: CalendarEvent) -> str | None:
        if self.exclude_cancelled and event.status == EventStatus.CANCELLED:
            return "cancelled"

        if self.exclude_declined and event.has_declined:
            return "declined"

        if event.attendee_count < self.min_attendees:
            return f"too few attendees ({event.attendee_count} < {self.min_attendees})"

        return None
