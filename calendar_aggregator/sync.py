"""Sync orchestrator — pulls from sources, filters, deduplicates, writes to master."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from rich.console import Console

from .config import AppConfig, SourceConfig
from .db import Database
from .dedup import DeduplicationService
from .filters import EventFilter
from .models import CalendarEvent, ProviderType
from .providers.base import CalendarProvider, CalendarWriter
from .providers.google import GoogleProvider, GoogleWriter
from .providers.graph import GraphProvider, GraphWriter
from .providers.ics import ICSProvider

logger = logging.getLogger(__name__)
console = Console()


def create_provider(source: SourceConfig) -> CalendarProvider:
    if source.provider == ProviderType.MICROSOFT_GRAPH:
        return GraphProvider(source.name, source)
    elif source.provider == ProviderType.GOOGLE_CALENDAR:
        return GoogleProvider(source.name, source)
    elif source.provider == ProviderType.ICS_FEED:
        return ICSProvider(source.name, source.ics_url, source.color)
    else:
        raise ValueError(f"Unknown provider type: {source.provider}")


def create_writer(config: AppConfig) -> CalendarWriter:
    mc = config.master_calendar
    if mc.provider == ProviderType.MICROSOFT_GRAPH:
        return GraphWriter(mc)
    elif mc.provider == ProviderType.GOOGLE_CALENDAR:
        return GoogleWriter(mc)
    else:
        raise ValueError(f"Unsupported writer provider: {mc.provider}")


async def sync_source(
    provider: CalendarProvider,
    source: SourceConfig,
    writer: CalendarWriter | None,
    db: Database,
    event_filter: EventFilter,
    start: datetime,
    end: datetime,
    dry_run: bool = False,
) -> dict:
    """Sync a single source. Returns stats dict."""
    log_id = db.log_sync_start(source.name)
    stats = {
        "source": source.name,
        "fetched": 0,
        "filtered_out": 0,
        "written": 0,
        "updated": 0,
        "deleted": 0,
        "errors": [],
    }

    try:
        events = await provider.get_events(start, end)
        stats["fetched"] = len(events)

        # Filter
        filter_result = event_filter.apply(events)
        stats["filtered_out"] = len(filter_result.removed)
        events = filter_result.kept

        # Track current event IDs for stale detection
        current_ids = {e.source_event_id or e.id for e in events}

        # Find stale events to delete
        stale = db.delete_stale_events(source.name, current_ids)
        stats["deleted"] = len(stale)

        # Delete stale events from master calendar
        if writer and not dry_run:
            for stale_event in stale:
                if stale_event.master_event_id:
                    try:
                        await writer.delete_event(stale_event.master_event_id)
                    except Exception as e:
                        logger.warning("Failed to delete stale master event: %s", e)

        # Write/update events
        for event in events:
            existing_master_id = db.get_master_event_id(
                source.name, event.source_event_id or event.id
            )

            if dry_run:
                if existing_master_id:
                    stats["updated"] += 1
                else:
                    stats["written"] += 1
                continue

            if writer:
                try:
                    if existing_master_id:
                        await writer.update_event(existing_master_id, event)
                        event.master_event_id = existing_master_id
                        stats["updated"] += 1
                    else:
                        master_id = await writer.create_event(event)
                        event.master_event_id = master_id
                        stats["written"] += 1
                except Exception as e:
                    logger.warning("Failed to write event '%s': %s", event.subject, e)
                    stats["errors"].append(str(e))

            db.upsert_event(event)

        db.log_sync_end(
            log_id,
            events_fetched=stats["fetched"],
            events_written=stats["written"],
            events_deleted=stats["deleted"],
            status="success",
        )

    except Exception as e:
        logger.error("Sync failed for %s: %s", source.name, e)
        stats["errors"].append(str(e))
        db.log_sync_end(log_id, errors=str(e), status="error")

    return stats


async def run_sync(
    config: AppConfig,
    dry_run: bool = False,
) -> list[dict]:
    """Run a full sync cycle across all enabled sources."""
    db = Database(config.db_path)
    db.init()

    event_filter = EventFilter(config.sync)

    writer: CalendarWriter | None = None
    if not dry_run:
        try:
            writer = create_writer(config)
        except ValueError as e:
            logger.warning("No writer configured: %s", e)

    now = datetime.now(timezone.utc)
    start = now - timedelta(days=config.sync.look_behind_days)
    end = now + timedelta(days=config.sync.look_ahead_days)

    enabled_sources = [s for s in config.sources if s.enabled]
    all_stats: list[dict] = []

    for source in enabled_sources:
        try:
            provider = create_provider(source)
            stats = await sync_source(
                provider, source, writer, db, event_filter, start, end, dry_run
            )
            all_stats.append(stats)
        except Exception as e:
            logger.error("Failed to create provider for %s: %s", source.name, e)
            all_stats.append({"source": source.name, "errors": [str(e)]})

    # Deduplication pass on the full set
    if not dry_run:
        all_events = db.get_events_in_range(start, end)
        dedup = DeduplicationService()
        dedup_result = dedup.deduplicate(all_events)
        if dedup_result.duplicates:
            logger.info(
                "Found %d duplicate events across sources",
                len(dedup_result.duplicates),
            )

    db.close()
    return all_stats


async def run_loop(config: AppConfig) -> None:
    """Run sync in a continuous loop."""
    interval = config.sync.interval_minutes * 60
    console.print(
        f"[bold green]Starting sync loop[/] (every {config.sync.interval_minutes} min)"
    )

    while True:
        console.print(f"\n[dim]{datetime.now():%H:%M:%S}[/] Starting sync cycle...")
        try:
            stats = await run_sync(config)
            for s in stats:
                errors = s.get("errors", [])
                if errors:
                    console.print(f"  [red]✗[/] {s['source']}: {errors[0]}")
                else:
                    console.print(
                        f"  [green]✓[/] {s['source']}: "
                        f"{s.get('fetched', 0)} fetched, "
                        f"{s.get('written', 0)} written, "
                        f"{s.get('updated', 0)} updated, "
                        f"{s.get('deleted', 0)} deleted"
                    )
        except Exception as e:
            console.print(f"  [red]Sync cycle error: {e}[/]")

        await asyncio.sleep(interval)


async def test_sources(
    config: AppConfig, source_name: str | None = None
) -> list[dict]:
    """Test connectivity to calendar sources."""
    results: list[dict] = []
    sources = config.sources

    if source_name:
        sources = [s for s in sources if s.name == source_name]
        if not sources:
            return [{"source": source_name, "ok": False, "error": "Source not found"}]

    for source in sources:
        try:
            provider = create_provider(source)
            ok = await provider.test_connection()
            results.append({"source": source.name, "ok": ok, "error": "" if ok else "Connection test failed"})
        except Exception as e:
            results.append({"source": source.name, "ok": False, "error": str(e)})

    return results
