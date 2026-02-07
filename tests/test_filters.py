"""Tests for EventFilter."""

from datetime import datetime, timezone

from calendar_aggregator.config import SyncConfig
from calendar_aggregator.filters import EventFilter
from calendar_aggregator.models import (
    Attendee,
    CalendarEvent,
    EventStatus,
    ResponseStatus,
)


def _make_event(
    subject: str = "Test Meeting",
    attendees: list[Attendee] | None = None,
    status: EventStatus = EventStatus.CONFIRMED,
    **kwargs,
) -> CalendarEvent:
    return CalendarEvent(
        id=kwargs.get("id", "evt-1"),
        source_name=kwargs.get("source_name", "Test Source"),
        subject=subject,
        start=kwargs.get("start", datetime(2025, 1, 15, 10, 0, tzinfo=timezone.utc)),
        end=kwargs.get("end", datetime(2025, 1, 15, 11, 0, tzinfo=timezone.utc)),
        status=status,
        attendees=attendees or [],
    )


def test_filter_keeps_meetings_with_enough_attendees():
    config = SyncConfig(minimum_attendees=2)
    f = EventFilter(config)
    events = [
        _make_event(
            attendees=[
                Attendee(email="a@test.com"),
                Attendee(email="b@test.com"),
            ]
        ),
    ]
    result = f.apply(events)
    assert len(result.kept) == 1
    assert len(result.removed) == 0


def test_filter_removes_too_few_attendees():
    config = SyncConfig(minimum_attendees=2)
    f = EventFilter(config)
    events = [_make_event(attendees=[Attendee(email="solo@test.com")])]
    result = f.apply(events)
    assert len(result.kept) == 0
    assert len(result.removed) == 1
    assert "too few attendees" in result.reasons["evt-1"]


def test_filter_removes_cancelled():
    config = SyncConfig(minimum_attendees=1, exclude_cancelled=True)
    f = EventFilter(config)
    events = [
        _make_event(
            status=EventStatus.CANCELLED,
            attendees=[Attendee(email="a@test.com"), Attendee(email="b@test.com")],
        ),
    ]
    result = f.apply(events)
    assert len(result.kept) == 0
    assert result.reasons["evt-1"] == "cancelled"


def test_filter_keeps_cancelled_if_configured():
    config = SyncConfig(minimum_attendees=1, exclude_cancelled=False)
    f = EventFilter(config)
    events = [
        _make_event(
            status=EventStatus.CANCELLED,
            attendees=[Attendee(email="a@test.com"), Attendee(email="b@test.com")],
        ),
    ]
    result = f.apply(events)
    assert len(result.kept) == 1


def test_filter_removes_declined():
    config = SyncConfig(minimum_attendees=1, exclude_declined=True)
    f = EventFilter(config)
    events = [
        _make_event(
            attendees=[
                Attendee(email="organizer@test.com", is_organizer=True, response=ResponseStatus.ACCEPTED),
                Attendee(email="me@test.com", response=ResponseStatus.DECLINED),
            ]
        ),
    ]
    result = f.apply(events)
    assert len(result.kept) == 0
    assert result.reasons["evt-1"] == "declined"


def test_filter_keeps_if_organizer_declined_but_attendee_accepted():
    """Only non-organizer declines should trigger the filter."""
    config = SyncConfig(minimum_attendees=1, exclude_declined=True)
    f = EventFilter(config)
    events = [
        _make_event(
            attendees=[
                Attendee(email="organizer@test.com", is_organizer=True, response=ResponseStatus.DECLINED),
                Attendee(email="me@test.com", response=ResponseStatus.ACCEPTED),
            ]
        ),
    ]
    result = f.apply(events)
    # The organizer declining should NOT trigger has_declined (it only checks non-organizers)
    assert len(result.kept) == 1


def test_filter_zero_minimum_attendees():
    config = SyncConfig(minimum_attendees=0)
    f = EventFilter(config)
    events = [_make_event(attendees=[])]
    result = f.apply(events)
    assert len(result.kept) == 1


def test_filter_empty_list():
    config = SyncConfig()
    f = EventFilter(config)
    result = f.apply([])
    assert len(result.kept) == 0
    assert len(result.removed) == 0
