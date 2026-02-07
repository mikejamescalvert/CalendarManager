"""Deduplication of events across sources."""

from __future__ import annotations

from dataclasses import dataclass

from .models import CalendarEvent


@dataclass
class DedupResult:
    unique: list[CalendarEvent]
    duplicates: list[tuple[CalendarEvent, CalendarEvent]]  # (duplicate, kept)


class DeduplicationService:
    """Detects duplicate events across calendar sources.

    Two events are considered duplicates if they share the same subject (normalized)
    and overlap in time. When duplicates are found, we keep the one with the most
    attendee information.
    """

    def __init__(self, time_tolerance_minutes: int = 5):
        self.time_tolerance_minutes = time_tolerance_minutes

    def deduplicate(self, events: list[CalendarEvent]) -> DedupResult:
        if not events:
            return DedupResult(unique=[], duplicates=[])

        # Sort by start time for efficient comparison
        sorted_events = sorted(events, key=lambda e: e.start)
        kept: list[CalendarEvent] = []
        duplicates: list[tuple[CalendarEvent, CalendarEvent]] = []
        skip_ids: set[str] = set()

        for i, event in enumerate(sorted_events):
            if event.id in skip_ids:
                continue

            best = event
            for j in range(i + 1, len(sorted_events)):
                other = sorted_events[j]
                if other.id in skip_ids:
                    continue

                # Once we're past the time window, stop checking
                time_diff = (other.start - event.start).total_seconds() / 60
                if time_diff > self.time_tolerance_minutes:
                    break

                if self._is_duplicate(event, other):
                    # Keep the one with more information
                    if other.attendee_count > best.attendee_count:
                        duplicates.append((best, other))
                        skip_ids.add(best.id)
                        best = other
                    else:
                        duplicates.append((other, best))
                        skip_ids.add(other.id)

            if best.id not in skip_ids:
                kept.append(best)
                skip_ids.add(best.id)

        return DedupResult(unique=kept, duplicates=duplicates)

    def _is_duplicate(self, a: CalendarEvent, b: CalendarEvent) -> bool:
        # Same source = never duplicates
        if a.source_name == b.source_name:
            return False

        # Check subject similarity
        if not self._subjects_match(a.subject, b.subject):
            return False

        # Check time overlap within tolerance
        time_diff_start = abs((a.start - b.start).total_seconds()) / 60
        time_diff_end = abs((a.end - b.end).total_seconds()) / 60

        return (
            time_diff_start <= self.time_tolerance_minutes
            and time_diff_end <= self.time_tolerance_minutes
        )

    @staticmethod
    def _subjects_match(a: str, b: str) -> bool:
        """Compare subjects, ignoring case and common prefixes like RE: FW:."""
        a_clean = _normalize_subject(a)
        b_clean = _normalize_subject(b)
        return a_clean == b_clean


def _normalize_subject(subject: str) -> str:
    """Normalize a subject for comparison."""
    s = subject.strip().lower()
    # Strip common prefixes
    for prefix in ("re:", "fw:", "fwd:", "re: ", "fw: ", "fwd: "):
        while s.startswith(prefix):
            s = s[len(prefix):].strip()
    return s
