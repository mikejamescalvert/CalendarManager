# CalendarAggregator Setup Guide

## Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (recommended) or pip

## Installation

```bash
# With uv
uv sync

# Or with pip
pip install -e ".[dev]"
```

## Quick Start

```bash
# Add a calendar source interactively
python -m calendar_aggregator add-calendar

# List configured sources
python -m calendar_aggregator list

# Run a sync (dry run first)
python -m calendar_aggregator sync --dry-run

# Run for real
python -m calendar_aggregator sync
```

## Configuration

Configuration uses two YAML files:

- **`config.yaml`** — Main config (committed to git, no secrets)
- **`config.local.yaml`** — Secret overrides (gitignored)

Environment variables with `CAL_AGG_` prefix can override any setting:
```bash
# Example: override sync interval
CAL_AGG_SYNC__INTERVAL_MINUTES=5
```

## Microsoft 365 Setup

### 1. Register an App in Azure AD

1. Go to [Azure Portal](https://portal.azure.com) > Azure Active Directory > App registrations
2. Click "New registration"
3. Name: "CalendarAggregator" (or anything)
4. Supported account types: "Accounts in this organizational directory only" (single tenant)
5. Redirect URI: select "Public client/native (mobile & desktop)" and enter `http://localhost`
6. Click "Register"

### 2. Configure API Permissions

1. Go to "API permissions"
2. Add permission > Microsoft Graph > Delegated permissions
3. Add: `Calendars.Read` (for reading) or `Calendars.ReadWrite` (for master calendar)
4. If using app-only auth, add Application permissions instead and grant admin consent

### 3. Get Your IDs

- **Tenant ID**: Azure AD > Overview > Tenant ID
- **Client ID**: App registration > Overview > Application (client) ID

### 4. Auth Modes

**Delegated (recommended for personal use):**
- Uses device code flow — you'll sign in via browser
- No client secret needed
- Token is cached locally

**App-only (for unattended/service use):**
- Go to "Certificates & secrets" > New client secret
- Copy the secret value (shown only once)
- Requires admin consent for the tenant
- Must specify the `user_email` whose calendar to access

### 5. Config Example

```yaml
# config.yaml
sources:
  - name: "Work"
    provider: microsoft_graph
    tenant_id: "your-tenant-id"
    client_id: "your-client-id"
    auth_mode: delegated
    color: "#FF6B6B"
```

```yaml
# config.local.yaml (for app-only)
sources:
  - name: "Work"
    client_secret: "your-secret-here"
```

## Google Calendar Setup

### 1. Create OAuth Credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com)
2. Create a project (or select existing)
3. Enable the Google Calendar API
4. Go to "Credentials" > Create credentials > OAuth client ID
5. Application type: "Desktop app"
6. Download the JSON file, save as `client_secrets.json` in the project root

### 2. Config Example

```yaml
# config.yaml
sources:
  - name: "Personal Google"
    provider: google_calendar
    calendar_id: "primary"
    credentials_path: "client_secrets.json"
    color: "#96CEB4"
```

On first use, a browser window will open for OAuth consent. The token is cached in `token_*.json`.

## ICS Feed Setup

ICS feeds require no authentication — just the URL.

### Finding Your ICS URL

**Outlook/M365:**
1. Go to Outlook on the web
2. Settings > Calendar > Shared calendars
3. Under "Publish a calendar", select the calendar and permissions
4. Copy the ICS link

**Google Calendar:**
1. Settings > Settings for my calendar > [Your Calendar]
2. "Secret address in iCal format"

### Config Example

```yaml
sources:
  - name: "Company Calendar"
    provider: ics_feed
    ics_url: "https://outlook.office365.com/owa/calendar/.../calendar.ics"
    color: "#45B7D1"
```

## Master Calendar

The master calendar is where aggregated events are written. Configure it in `config.yaml`:

```yaml
master_calendar:
  provider: microsoft_graph  # or google_calendar
  name: "Aggregated Meetings"
  tenant_id: "your-tenant-id"
  client_id: "your-client-id"
  auth_mode: delegated
  calendar_id: ""  # Leave empty for default calendar, or specify ID
```

## CLI Commands

| Command | Description |
|---------|-------------|
| `sync` | Run a single sync cycle |
| `sync --dry-run` | Preview without writing |
| `run` | Continuous sync loop |
| `test` | Test all source connections |
| `test --source "Name"` | Test a specific source |
| `list` | Show configured sources and status |
| `conflicts` | Show scheduling conflicts (next 7 days) |
| `conflicts --days 14` | Show conflicts for custom range |
| `add-calendar` | Interactive wizard to add a source |
| `db reset` | Clear all sync state |

## Troubleshooting

**"Failed to acquire token"**
- Check tenant ID and client ID are correct
- For delegated auth, make sure Calendars.Read permission is granted
- For app-only, ensure admin consent is granted and client secret is valid

**"Connection test failed"**
- Run `python -m calendar_aggregator test --source "Name"` with `-v` for verbose logging

**ICS feed errors**
- Verify the URL is accessible (try opening in a browser)
- Some feeds require authentication — these aren't supported (use Graph/Google provider instead)
