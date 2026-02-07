"""Interactive add-calendar wizard using Rich."""

from __future__ import annotations

import asyncio

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from .config import SourceConfig, save_source_to_config
from .models import AuthMode, ProviderType
from .sync import create_provider

console = Console()

COLOR_PRESETS = {
    "Red": "#FF6B6B",
    "Teal": "#4ECDC4",
    "Blue": "#45B7D1",
    "Green": "#96CEB4",
    "Orange": "#F39C12",
    "Purple": "#9B59B6",
    "Pink": "#E91E63",
    "Yellow": "#F1C40F",
}


def run_wizard() -> None:
    """Run the interactive add-calendar wizard."""
    console.print(Panel("[bold]Add Calendar Source[/bold]", style="blue"))

    # Step 1: Provider type
    console.print("\n[bold]What type of calendar?[/bold]")
    console.print("  1. Microsoft 365 (Graph API)")
    console.print("  2. Google Calendar")
    console.print("  3. ICS Feed")
    choice = Prompt.ask("Choose", choices=["1", "2", "3"], default="1")

    provider_map = {
        "1": ProviderType.MICROSOFT_GRAPH,
        "2": ProviderType.GOOGLE_CALENDAR,
        "3": ProviderType.ICS_FEED,
    }
    provider_type = provider_map[choice]

    # Step 2: Provider-specific config
    if provider_type == ProviderType.MICROSOFT_GRAPH:
        source = _wizard_microsoft()
    elif provider_type == ProviderType.GOOGLE_CALENDAR:
        source = _wizard_google()
    else:
        source = _wizard_ics()

    if source is None:
        console.print("[yellow]Cancelled.[/yellow]")
        return

    # Step 3: Friendly name
    if not source.name:
        source.name = Prompt.ask("Friendly name for this source", default="My Calendar")

    # Step 4: Color
    source.color = _pick_color()

    # Step 5: Test connection
    console.print("\n[bold]Testing connection...[/bold]")
    try:
        provider = create_provider(source)
        ok = asyncio.run(provider.test_connection())
        if ok:
            console.print("[green]Connection successful![/green]")
            # Show sample calendars
            try:
                calendars = asyncio.run(provider.list_calendars())
                if calendars:
                    table = Table(title="Available Calendars")
                    table.add_column("Name")
                    table.add_column("ID", style="dim")
                    for cal in calendars:
                        table.add_row(cal["name"], cal["id"])
                    console.print(table)
            except Exception:
                pass
        else:
            console.print("[red]Connection test failed.[/red]")
            if not Confirm.ask("Save anyway?", default=False):
                return
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        if not Confirm.ask("Save anyway?", default=False):
            return

    # Step 6: Save
    console.print(f"\n[bold]Saving source '{source.name}'...[/bold]")
    save_source_to_config(source)
    console.print("[green]Source saved to config.yaml[/green]")


def _wizard_microsoft() -> SourceConfig | None:
    console.print("\n[bold]Microsoft 365 Configuration[/bold]")
    tenant_id = Prompt.ask("Tenant ID")
    client_id = Prompt.ask("Client (App) ID")

    console.print("\n[bold]Auth mode:[/bold]")
    console.print("  1. Delegated (interactive sign-in)")
    console.print("  2. App-only (client secret, no user interaction)")
    auth_choice = Prompt.ask("Choose", choices=["1", "2"], default="1")

    auth_mode = AuthMode.DELEGATED if auth_choice == "1" else AuthMode.APP_ONLY
    client_secret = ""
    user_email = ""

    if auth_mode == AuthMode.APP_ONLY:
        client_secret = Prompt.ask("Client secret", password=True)
        user_email = Prompt.ask("User email (whose calendar to read)")

    name = Prompt.ask("Friendly name", default="")

    return SourceConfig(
        name=name,
        provider=ProviderType.MICROSOFT_GRAPH,
        tenant_id=tenant_id,
        client_id=client_id,
        client_secret=client_secret,
        auth_mode=auth_mode,
        user_email=user_email,
    )


def _wizard_google() -> SourceConfig | None:
    console.print("\n[bold]Google Calendar Configuration[/bold]")
    creds_path = Prompt.ask(
        "Path to client_secrets.json",
        default="client_secrets.json",
    )
    calendar_id = Prompt.ask("Calendar ID", default="primary")
    name = Prompt.ask("Friendly name", default="")

    return SourceConfig(
        name=name,
        provider=ProviderType.GOOGLE_CALENDAR,
        calendar_id=calendar_id,
        credentials_path=creds_path,
    )


def _wizard_ics() -> SourceConfig | None:
    console.print("\n[bold]ICS Feed Configuration[/bold]")
    ics_url = Prompt.ask("ICS feed URL")
    name = Prompt.ask("Friendly name", default="")

    return SourceConfig(
        name=name,
        provider=ProviderType.ICS_FEED,
        ics_url=ics_url,
    )


def _pick_color() -> str:
    console.print("\n[bold]Pick a color:[/bold]")
    for i, (name, hex_val) in enumerate(COLOR_PRESETS.items(), 1):
        console.print(f"  {i}. [{hex_val}]{name}[/] ({hex_val})")
    console.print(f"  {len(COLOR_PRESETS) + 1}. Custom hex")

    max_choice = str(len(COLOR_PRESETS) + 1)
    choice = Prompt.ask("Choose", default="1")

    try:
        idx = int(choice)
        if 1 <= idx <= len(COLOR_PRESETS):
            return list(COLOR_PRESETS.values())[idx - 1]
    except ValueError:
        pass

    if choice == max_choice or not choice.startswith("#"):
        custom = Prompt.ask("Enter hex color", default="#808080")
        return custom

    return "#808080"
