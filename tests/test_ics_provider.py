"""Tests for ICS provider using sample ICS data."""

import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest

from calendar_aggregator.models import EventStatus, ResponseStatus
from calendar_aggregator.providers.ics import ICSProvider, _parse_attendees

# Sample ICS data for testing
SAMPLE_ICS = """\
BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Test//Test//EN
BEGIN:VEVENT
UID:test-event-001@test.com
DTSTART:20250115T100000Z
DTEND:20250115T110000Z
SUMMARY:Team Standup
LOCATION:Conference Room A
DESCRIPTION:Daily standup meeting
STATUS:CONFIRMED
ORGANIZER;CN=Alice:mailto:alice@test.com
ATTENDEE;CN=Alice;ROLE=CHAIR;PARTSTAT=ACCEPTED:mailto:alice@test.com
ATTENDEE;CN=Bob;PARTSTAT=ACCEPTED:mailto:bob@test.com
ATTENDEE;CN=Charlie;PARTSTAT=TENTATIVE:mailto:charlie@test.com
END:VEVENT
BEGIN:VEVENT
UID:test-event-002@test.com
DTSTART:20250115T140000Z
DTEND:20250115T150000Z
SUMMARY:Project Review
STATUS:CONFIRMED
ORGANIZER:mailto:bob@test.com
ATTENDEE;PARTSTAT=ACCEPTED:mailto:bob@test.com
ATTENDEE;PARTSTAT=DECLINED:mailto:dave@test.com
END:VEVENT
BEGIN:VEVENT
UID:test-event-003@test.com
DTSTART;VALUE=DATE:20250115
DTEND;VALUE=DATE:20250116
SUMMARY:Company Holiday
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:test-event-004@test.com
DTSTART:20250115T160000Z
DTEND:20250115T170000Z
SUMMARY:Cancelled Meeting
STATUS:CANCELLED
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def provider():
    return ICSProvider(
        source_name="Test ICS",
        ics_url="https://example.com/calendar.ics",
        color="#FF0000",
    )


def test_parse_ics_events(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        assert len(events) == 4


def test_event_subject(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        subjects = {e.subject for e in events}
        assert "Team Standup" in subjects
        assert "Project Review" in subjects
        assert "Company Holiday" in subjects
        assert "Cancelled Meeting" in subjects


def test_event_attendees(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        standup = next(e for e in events if e.subject == "Team Standup")
        assert len(standup.attendees) == 3
        alice = next(a for a in standup.attendees if "alice" in a.email)
        assert alice.response == ResponseStatus.ACCEPTED
        assert alice.is_organizer is True
        charlie = next(a for a in standup.attendees if "charlie" in a.email)
        assert charlie.response == ResponseStatus.TENTATIVE


def test_event_status(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        cancelled = next(e for e in events if e.subject == "Cancelled Meeting")
        assert cancelled.status == EventStatus.CANCELLED


def test_all_day_event(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        holiday = next(e for e in events if e.subject == "Company Holiday")
        assert holiday.is_all_day is True


def test_event_source_name(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        for event in events:
            assert event.source_name == "Test ICS"


def test_event_color(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        events = asyncio.run(
            provider.get_events(
                datetime(2025, 1, 15, 0, 0, tzinfo=timezone.utc),
                datetime(2025, 1, 16, 0, 0, tzinfo=timezone.utc),
            )
        )
        for event in events:
            assert event.color == "#FF0000"


def test_connection_success(provider):
    with patch.object(provider, "_fetch_ics", new_callable=AsyncMock, return_value=SAMPLE_ICS):
        ok = asyncio.run(provider.test_connection())
        assert ok is True


def test_connection_failure(provider):
    with patch.object(
        provider, "_fetch_ics", new_callable=AsyncMock, side_effect=Exception("Network error")
    ):
        ok = asyncio.run(provider.test_connection())
        assert ok is False
