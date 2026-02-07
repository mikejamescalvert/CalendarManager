"""CLI entry point for CalendarAggregator."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import click
from rich.console import Console
from rich.table import Table

from .config import load_config
from .conflicts import ConflictDetector
from .db import Database
from .sync import run_loop, run_sync, test_sources

console = Console()


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@click.group()
@click.option("-v", "--verbose", is_flag=True, help="Enable debug logging")
@click.pass_context
def cli(ctx: click.Context, verbose: bool) -> None:
    """CalendarAggregator — Aggregate meetings from multiple calendar sources."""
    ctx.ensure_object(dict)
    ctx.obj["verbose"] = verbose
    _setup_logging(verbose)


@cli.command()
@click.option("--dry-run", is_flag=True, help="Preview changes without writing")
@click.pass_context
def sync(ctx: click.Context, dry_run: bool) -> None:
    """Run a single sync cycle."""
    config = load_config()
    if dry_run:
        console.print("[bold yellow]DRY RUN[/bold yellow] — no changes will be written\n")

    stats = asyncio.run(run_sync(config, dry_run=dry_run))

    table = Table(title="Sync Results")
    table.add_column("Source")
    table.add_column("Fetched", justify="right")
    table.add_column("Filtered", justify="right")
    table.add_column("Written", justify="right")
    table.add_column("Updated", justify="right")
    table.add_column("Deleted", justify="right")
    table.add_column("Status")

    for s in stats:
        errors = s.get("errors", [])
        status = "[red]Error[/red]" if errors else "[green]OK[/green]"
        table.add_row(
            s.get("source", "?"),
            str(s.get("fetched", 0)),
            str(s.get("filtered_out", 0)),
            str(s.get("written", 0)),
            str(s.get("updated", 0)),
            str(s.get("deleted", 0)),
            status,
        )

    console.print(table)

    if any(s.get("errors") for s in stats):
        for s in stats:
            for err in s.get("errors", []):
                console.print(f"  [red]{s['source']}:[/red] {err}")


@cli.command()
@click.pass_context
def run(ctx: click.Context) -> None:
    """Run sync in a continuous background loop."""
    config = load_config()
    try:
        asyncio.run(run_loop(config))
    except KeyboardInterrupt:
        console.print("\n[yellow]Stopped.[/yellow]")


@cli.command()
@click.option("--source", default=None, help="Test a specific source")
@click.pass_context
def test(ctx: click.Context, source: str | None) -> None:
    """Test connectivity to calendar sources."""
    config = load_config()
    results = asyncio.run(test_sources(config, source))

    for r in results:
        if r["ok"]:
            console.print(f"  [green]✓[/green] {r['source']}")
        else:
            console.print(f"  [red]✗[/red] {r['source']}: {r.get('error', 'failed')}")


@cli.command(name="list")
@click.pass_context
def list_sources(ctx: click.Context) -> None:
    """List configured calendar sources."""
    config = load_config()
    db = Database(config.db_path)
    db.init()

    table = Table(title="Calendar Sources")
    table.add_column("Name")
    table.add_column("Provider")
    table.add_column("Enabled")
    table.add_column("Color")
    table.add_column("Last Sync")
    table.add_column("Events")

    for source in config.sources:
        last_sync = db.get_last_sync(source.name)
        sync_time = ""
        if last_sync:
            sync_time = last_sync.get("finished_at", "")[:19]

        events = db.get_events_by_source(source.name)
        color_display = f"[{source.color}]■[/] {source.color}" if source.color else ""

        table.add_row(
            source.name,
            source.provider.value,
            "[green]Yes[/green]" if source.enabled else "[red]No[/red]",
            color_display,
            sync_time or "[dim]never[/dim]",
            str(len(events)),
        )

    console.print(table)

    # Also show master calendar config
    mc = config.master_calendar
    console.print(f"\n[bold]Master calendar:[/bold] {mc.name} ({mc.provider.value})")
    db.close()


@cli.command()
@click.option("--days", default=7, help="Number of days to look ahead")
@click.pass_context
def conflicts(ctx: click.Context, days: int) -> None:
    """Show scheduling conflicts."""
    config = load_config()
    db = Database(config.db_path)
    db.init()

    now = datetime.now(timezone.utc)
    end = now + timedelta(days=days)
    events = db.get_events_in_range(now, end)

    detector = ConflictDetector()
    found = detector.find_conflicts(events, now, end)

    if not found:
        console.print(f"[green]No conflicts found in the next {days} days.[/green]")
    else:
        table = Table(title=f"Conflicts (next {days} days)")
        table.add_column("Event A")
        table.add_column("Source A")
        table.add_column("Event B")
        table.add_column("Source B")
        table.add_column("Overlap", justify="right")
        table.add_column("Time")

        for c in found:
            table.add_row(
                c.event_a.subject,
                c.event_a.source_name,
                c.event_b.subject,
                c.event_b.source_name,
                f"{c.overlap_minutes:.0f} min",
                f"{c.event_a.start:%m/%d %H:%M}",
            )

        console.print(table)

    db.close()


@cli.command(name="add-calendar")
def add_calendar() -> None:
    """Interactive wizard to add a new calendar source."""
    from .add_calendar import run_wizard

    run_wizard()


@cli.group()
def db() -> None:
    """Database management commands."""
    pass


@db.command()
def reset() -> None:
    """Clear all sync state from the database."""
    config = load_config()
    if click.confirm("This will delete all sync state. Continue?"):
        database = Database(config.db_path)
        database.init()
        database.reset()
        database.close()
        console.print("[green]Database reset complete.[/green]")


if __name__ == "__main__":
    cli()
