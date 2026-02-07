"""Conflict detection — find overlapping meetings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import CalendarEvent


@dataclass
class Conflict:
    event_a: CalendarEvent
    event_b: CalendarEvent
    overlap_minutes: float

    @property
    def description(self) -> str:
        return (
            f"{self.event_a.subject} ({self.event_a.source_name}) "
            f"overlaps with {self.event_b.subject} ({self.event_b.source_name}) "
            f"by {self.overlap_minutes:.0f} min"
        )


class ConflictDetector:
    def __init__(self, min_overlap_minutes: float = 1.0):
        self.min_overlap_minutes = min_overlap_minutes

    def find_conflicts(
        self,
        events: list[CalendarEvent],
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> list[Conflict]:
        if start is None:
            start = datetime.now()
        if end is None:
            end = start + timedelta(days=7)

        # Filter to range and exclude all-day events
        in_range = [
            e
            for e in events
            if e.start < end and e.end > start and not e.is_all_day
        ]

        # Sort by start time
        in_range.sort(key=lambda e: e.start)

        conflicts: list[Conflict] = []
        for i, event_a in enumerate(in_range):
            for j in range(i + 1, len(in_range)):
                event_b = in_range[j]
                # If B starts after A ends, no more overlaps for A
                if event_b.start >= event_a.end:
                    break

                overlap = self._calc_overlap(event_a, event_b)
                if overlap >= self.min_overlap_minutes:
                    conflicts.append(
                        Conflict(
                            event_a=event_a,
                            event_b=event_b,
                            overlap_minutes=overlap,
                        )
                    )

        return conflicts

    @staticmethod
    def _calc_overlap(a: CalendarEvent, b: CalendarEvent) -> float:
        overlap_start = max(a.start, b.start)
        overlap_end = min(a.end, b.end)
        if overlap_start >= overlap_end:
            return 0.0
        return (overlap_end - overlap_start).total_seconds() / 60
