"""Tests for ConflictDetector."""

from datetime import datetime, timezone

from calendar_aggregator.conflicts import ConflictDetector
from calendar_aggregator.models import CalendarEvent


def _make_event(
    id: str = "evt-1",
    source_name: str = "Source A",
    subject: str = "Meeting",
    start_hour: int = 10,
    start_min: int = 0,
    end_hour: int = 11,
    end_min: int = 0,
    is_all_day: bool = False,
) -> CalendarEvent:
    return CalendarEvent(
        id=id,
        source_name=source_name,
        subject=subject,
        start=datetime(2025, 1, 15, start_hour, start_min, tzinfo=timezone.utc),
        end=datetime(2025, 1, 15, end_hour, end_min, tzinfo=timezone.utc),
        is_all_day=is_all_day,
    )


def test_no_conflicts():
    detector = ConflictDetector()
    events = [
        _make_event(id="1", subject="Meeting A", start_hour=9, end_hour=10),
        _make_event(id="2", subject="Meeting B", start_hour=10, end_hour=11),
    ]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    assert len(conflicts) == 0


def test_overlapping_events():
    detector = ConflictDetector()
    events = [
        _make_event(id="1", subject="Meeting A", start_hour=9, end_hour=10, end_min=30),
        _make_event(id="2", subject="Meeting B", start_hour=10, end_hour=11),
    ]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    assert len(conflicts) == 1
    assert conflicts[0].overlap_minutes == 30.0


def test_fully_overlapping():
    detector = ConflictDetector()
    events = [
        _make_event(id="1", subject="Long Meeting", start_hour=9, end_hour=12),
        _make_event(id="2", subject="Short Meeting", start_hour=10, end_hour=11),
    ]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    assert len(conflicts) == 1
    assert conflicts[0].overlap_minutes == 60.0


def test_all_day_events_excluded():
    detector = ConflictDetector()
    events = [
        _make_event(id="1", subject="All Day", start_hour=0, end_hour=23, is_all_day=True),
        _make_event(id="2", subject="Meeting", start_hour=10, end_hour=11),
    ]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    assert len(conflicts) == 0


def test_multiple_conflicts():
    detector = ConflictDetector()
    events = [
        _make_event(id="1", subject="A", start_hour=10, end_hour=11),
        _make_event(id="2", subject="B", start_hour=10, start_min=30, end_hour=11, end_min=30),
        _make_event(id="3", subject="C", start_hour=10, start_min=45, end_hour=11, end_min=45),
    ]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    # A overlaps B (30 min), A overlaps C (15 min), B overlaps C (45 min)
    assert len(conflicts) == 3


def test_empty_events():
    detector = ConflictDetector()
    conflicts = detector.find_conflicts([])
    assert len(conflicts) == 0


def test_single_event():
    detector = ConflictDetector()
    events = [_make_event()]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    assert len(conflicts) == 0


def test_conflict_description():
    detector = ConflictDetector()
    events = [
        _make_event(id="1", source_name="Work", subject="Standup", start_hour=9, end_hour=10),
        _make_event(id="2", source_name="Client", subject="Review", start_hour=9, start_min=30, end_hour=10, end_min=30),
    ]
    start = datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc)
    end = datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc)
    conflicts = detector.find_conflicts(events, start, end)
    assert len(conflicts) == 1
    desc = conflicts[0].description
    assert "Standup" in desc
    assert "Review" in desc
    assert "Work" in desc
    assert "Client" in desc
