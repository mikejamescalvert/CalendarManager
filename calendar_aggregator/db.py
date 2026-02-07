"""SQLite database for sync state tracking."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .models import (
    Attendee,
    CalendarEvent,
    EventStatus,
    ResponseStatus,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS synced_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    master_event_id TEXT,
    subject TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    organizer TEXT DEFAULT '',
    location TEXT DEFAULT '',
    is_all_day INTEGER DEFAULT 0,
    status TEXT DEFAULT 'confirmed',
    attendees_json TEXT DEFAULT '[]',
    is_online_meeting INTEGER DEFAULT 0,
    online_meeting_url TEXT DEFAULT '',
    color TEXT DEFAULT '',
    last_synced TEXT NOT NULL,
    UNIQUE(source_name, source_event_id)
);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    events_fetched INTEGER DEFAULT 0,
    events_written INTEGER DEFAULT 0,
    events_deleted INTEGER DEFAULT 0,
    errors TEXT DEFAULT '',
    status TEXT DEFAULT 'running'
);

CREATE INDEX IF NOT EXISTS idx_synced_events_source
    ON synced_events(source_name);
CREATE INDEX IF NOT EXISTS idx_synced_events_time
    ON synced_events(start_time, end_time);
CREATE INDEX IF NOT EXISTS idx_synced_events_master_id
    ON synced_events(master_event_id);
"""


class Database:
    def __init__(self, db_path: str = "calendar_aggregator.db"):
        self.db_path = db_path
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
        return self._conn

    def init(self) -> None:
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    def reset(self) -> None:
        self.conn.execute("DROP TABLE IF EXISTS synced_events")
        self.conn.execute("DROP TABLE IF EXISTS sync_log")
        self.conn.commit()
        self.init()

    # --- Synced events ---

    def upsert_event(self, event: CalendarEvent) -> None:
        attendees_json = json.dumps([
            {
                "email": a.email,
                "name": a.name,
                "response": a.response.value,
                "is_organizer": a.is_organizer,
            }
            for a in event.attendees
        ])
        self.conn.execute(
            """
            INSERT INTO synced_events
                (source_name, source_event_id, master_event_id, subject,
                 start_time, end_time, organizer, location, is_all_day,
                 status, attendees_json, is_online_meeting, online_meeting_url,
                 color, last_synced)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_name, source_event_id) DO UPDATE SET
                master_event_id=excluded.master_event_id,
                subject=excluded.subject,
                start_time=excluded.start_time,
                end_time=excluded.end_time,
                organizer=excluded.organizer,
                location=excluded.location,
                is_all_day=excluded.is_all_day,
                status=excluded.status,
                attendees_json=excluded.attendees_json,
                is_online_meeting=excluded.is_online_meeting,
                online_meeting_url=excluded.online_meeting_url,
                color=excluded.color,
                last_synced=excluded.last_synced
            """,
            (
                event.source_name,
                event.source_event_id or event.id,
                event.master_event_id,
                event.subject,
                event.start.isoformat(),
                event.end.isoformat(),
                event.organizer,
                event.location,
                int(event.is_all_day),
                event.status.value,
                attendees_json,
                int(event.is_online_meeting),
                event.online_meeting_url,
                event.color,
                datetime.now().isoformat(),
            ),
        )
        self.conn.commit()

    def get_events_by_source(self, source_name: str) -> list[CalendarEvent]:
        rows = self.conn.execute(
            "SELECT * FROM synced_events WHERE source_name = ?",
            (source_name,),
        ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def get_all_events(self) -> list[CalendarEvent]:
        rows = self.conn.execute("SELECT * FROM synced_events").fetchall()
        return [self._row_to_event(r) for r in rows]

    def get_events_in_range(
        self, start: datetime, end: datetime
    ) -> list[CalendarEvent]:
        rows = self.conn.execute(
            "SELECT * FROM synced_events WHERE start_time < ? AND end_time > ?",
            (end.isoformat(), start.isoformat()),
        ).fetchall()
        return [self._row_to_event(r) for r in rows]

    def delete_events_by_source(self, source_name: str) -> int:
        cursor = self.conn.execute(
            "DELETE FROM synced_events WHERE source_name = ?",
            (source_name,),
        )
        self.conn.commit()
        return cursor.rowcount

    def delete_stale_events(
        self, source_name: str, current_ids: set[str]
    ) -> list[CalendarEvent]:
        """Delete events from source that are no longer present. Returns deleted events."""
        existing = self.get_events_by_source(source_name)
        stale = [
            e for e in existing if (e.source_event_id or e.id) not in current_ids
        ]
        for event in stale:
            self.conn.execute(
                "DELETE FROM synced_events WHERE source_name = ? AND source_event_id = ?",
                (source_name, event.source_event_id or event.id),
            )
        if stale:
            self.conn.commit()
        return stale

    def get_master_event_id(
        self, source_name: str, source_event_id: str
    ) -> str | None:
        row = self.conn.execute(
            "SELECT master_event_id FROM synced_events WHERE source_name = ? AND source_event_id = ?",
            (source_name, source_event_id),
        ).fetchone()
        return row["master_event_id"] if row else None

    # --- Sync log ---

    def log_sync_start(self, source_name: str) -> int:
        cursor = self.conn.execute(
            "INSERT INTO sync_log (source_name, started_at) VALUES (?, ?)",
            (source_name, datetime.now().isoformat()),
        )
        self.conn.commit()
        return cursor.lastrowid  # type: ignore[return-value]

    def log_sync_end(
        self,
        log_id: int,
        events_fetched: int = 0,
        events_written: int = 0,
        events_deleted: int = 0,
        errors: str = "",
        status: str = "success",
    ) -> None:
        self.conn.execute(
            """
            UPDATE sync_log SET
                finished_at = ?, events_fetched = ?, events_written = ?,
                events_deleted = ?, errors = ?, status = ?
            WHERE id = ?
            """,
            (
                datetime.now().isoformat(),
                events_fetched,
                events_written,
                events_deleted,
                errors,
                status,
                log_id,
            ),
        )
        self.conn.commit()

    def get_last_sync(self, source_name: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM sync_log WHERE source_name = ? ORDER BY id DESC LIMIT 1",
            (source_name,),
        ).fetchone()
        return dict(row) if row else None

    # --- Internal ---

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> CalendarEvent:
        attendees_raw = json.loads(row["attendees_json"])
        attendees = [
            Attendee(
                email=a["email"],
                name=a.get("name", ""),
                response=ResponseStatus(a.get("response", "none")),
                is_organizer=a.get("is_organizer", False),
            )
            for a in attendees_raw
        ]
        return CalendarEvent(
            id=str(row["id"]),
            source_name=row["source_name"],
            source_event_id=row["source_event_id"],
            master_event_id=row["master_event_id"],
            subject=row["subject"],
            start=datetime.fromisoformat(row["start_time"]),
            end=datetime.fromisoformat(row["end_time"]),
            organizer=row["organizer"],
            location=row["location"],
            is_all_day=bool(row["is_all_day"]),
            status=EventStatus(row["status"]),
            attendees=attendees,
            is_online_meeting=bool(row["is_online_meeting"]),
            online_meeting_url=row["online_meeting_url"],
            color=row["color"],
        )
