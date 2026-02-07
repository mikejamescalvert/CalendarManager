"""Tests for DeduplicationService."""

from datetime import datetime, timezone

from calendar_aggregator.dedup import DeduplicationService, _normalize_subject
from calendar_aggregator.models import Attendee, CalendarEvent


def _make_event(
    id: str = "evt-1",
    source_name: str = "Source A",
    subject: str = "Team Standup",
    start_hour: int = 10,
    start_min: int = 0,
    end_hour: int = 11,
    end_min: int = 0,
    attendees: list[Attendee] | None = None,
) -> CalendarEvent:
    return CalendarEvent(
        id=id,
        source_name=source_name,
        subject=subject,
        start=datetime(2025, 1, 15, start_hour, start_min, tzinfo=timezone.utc),
        end=datetime(2025, 1, 15, end_hour, end_min, tzinfo=timezone.utc),
        attendees=attendees or [],
    )


def test_dedup_no_duplicates():
    svc = DeduplicationService()
    events = [
        _make_event(id="1", subject="Meeting A"),
        _make_event(id="2", subject="Meeting B"),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 2
    assert len(result.duplicates) == 0


def test_dedup_finds_cross_source_duplicates():
    svc = DeduplicationService()
    events = [
        _make_event(id="1", source_name="Source A", subject="Team Standup"),
        _make_event(id="2", source_name="Source B", subject="Team Standup"),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 1
    assert len(result.duplicates) == 1


def test_dedup_keeps_event_with_more_attendees():
    svc = DeduplicationService()
    events = [
        _make_event(
            id="1",
            source_name="Source A",
            subject="Team Standup",
            attendees=[Attendee(email="a@test.com")],
        ),
        _make_event(
            id="2",
            source_name="Source B",
            subject="Team Standup",
            attendees=[
                Attendee(email="a@test.com"),
                Attendee(email="b@test.com"),
                Attendee(email="c@test.com"),
            ],
        ),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 1
    assert result.unique[0].id == "2"


def test_dedup_same_source_not_duplicate():
    svc = DeduplicationService()
    events = [
        _make_event(id="1", source_name="Source A", subject="Team Standup"),
        _make_event(id="2", source_name="Source A", subject="Team Standup"),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 2
    assert len(result.duplicates) == 0


def test_dedup_different_times_not_duplicate():
    svc = DeduplicationService()
    events = [
        _make_event(id="1", source_name="Source A", subject="Team Standup", start_hour=10),
        _make_event(id="2", source_name="Source B", subject="Team Standup", start_hour=14),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 2


def test_dedup_within_tolerance():
    svc = DeduplicationService(time_tolerance_minutes=5)
    events = [
        _make_event(id="1", source_name="Source A", start_hour=10, start_min=0, end_hour=11, end_min=0),
        _make_event(id="2", source_name="Source B", start_hour=10, start_min=3, end_hour=11, end_min=3),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 1


def test_dedup_outside_tolerance():
    svc = DeduplicationService(time_tolerance_minutes=5)
    events = [
        _make_event(id="1", source_name="Source A", start_hour=10, start_min=0, end_hour=11, end_min=0),
        _make_event(id="2", source_name="Source B", start_hour=10, start_min=10, end_hour=11, end_min=10),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 2


def test_dedup_empty():
    svc = DeduplicationService()
    result = svc.deduplicate([])
    assert len(result.unique) == 0


def test_normalize_subject():
    assert _normalize_subject("Team Standup") == "team standup"
    assert _normalize_subject("RE: Team Standup") == "team standup"
    assert _normalize_subject("Fw: FW: Team Standup") == "team standup"
    assert _normalize_subject("  Re: Fwd: Meeting  ") == "meeting"


def test_dedup_subject_case_insensitive():
    svc = DeduplicationService()
    events = [
        _make_event(id="1", source_name="Source A", subject="Team standup"),
        _make_event(id="2", source_name="Source B", subject="TEAM STANDUP"),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 1


def test_dedup_subject_with_re_prefix():
    svc = DeduplicationService()
    events = [
        _make_event(id="1", source_name="Source A", subject="Team Standup"),
        _make_event(id="2", source_name="Source B", subject="RE: Team Standup"),
    ]
    result = svc.deduplicate(events)
    assert len(result.unique) == 1
