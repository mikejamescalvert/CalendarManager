"""YAML config loading with layered overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .models import AuthMode, ProviderType

DEFAULT_CONFIG_PATH = Path("config.yaml")
LOCAL_CONFIG_PATH = Path("config.local.yaml")


@dataclass
class SyncConfig:
    interval_minutes: int = 15
    look_ahead_days: int = 14
    look_behind_days: int = 1
    minimum_attendees: int = 2
    exclude_declined: bool = True
    exclude_cancelled: bool = True


@dataclass
class MasterCalendarConfig:
    provider: ProviderType = ProviderType.MICROSOFT_GRAPH
    name: str = "Aggregated Meetings"
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""
    auth_mode: AuthMode = AuthMode.DELEGATED
    user_email: str = ""
    calendar_id: str = ""


@dataclass
class SourceConfig:
    name: str = ""
    provider: ProviderType = ProviderType.MICROSOFT_GRAPH
    enabled: bool = True
    color: str = "#808080"
    # Microsoft Graph
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""
    auth_mode: AuthMode = AuthMode.DELEGATED
    user_email: str = ""
    # Google Calendar
    calendar_id: str = ""
    credentials_path: str = ""
    # ICS
    ics_url: str = ""


@dataclass
class AppConfig:
    sync: SyncConfig = field(default_factory=SyncConfig)
    master_calendar: MasterCalendarConfig = field(default_factory=MasterCalendarConfig)
    sources: list[SourceConfig] = field(default_factory=list)
    db_path: str = "calendar_aggregator.db"


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    """Apply environment variable overrides (CAL_AGG_ prefix)."""
    prefix = "CAL_AGG_"
    for key, value in os.environ.items():
        if not key.startswith(prefix):
            continue
        parts = key[len(prefix):].lower().split("__")
        target = data
        for part in parts[:-1]:
            target = target.setdefault(part, {})
        target[parts[-1]] = value
    return data


def _parse_source(raw: dict[str, Any]) -> SourceConfig:
    provider_str = raw.get("provider", "microsoft_graph")
    auth_str = raw.get("auth_mode", "delegated")
    return SourceConfig(
        name=raw.get("name", ""),
        provider=ProviderType(provider_str),
        enabled=raw.get("enabled", True),
        color=raw.get("color", "#808080"),
        tenant_id=raw.get("tenant_id", ""),
        client_id=raw.get("client_id", ""),
        client_secret=raw.get("client_secret", ""),
        auth_mode=AuthMode(auth_str),
        user_email=raw.get("user_email", ""),
        calendar_id=raw.get("calendar_id", ""),
        credentials_path=raw.get("credentials_path", ""),
        ics_url=raw.get("ics_url", ""),
    )


def _parse_master(raw: dict[str, Any]) -> MasterCalendarConfig:
    provider_str = raw.get("provider", "microsoft_graph")
    auth_str = raw.get("auth_mode", "delegated")
    return MasterCalendarConfig(
        provider=ProviderType(provider_str),
        name=raw.get("name", "Aggregated Meetings"),
        tenant_id=raw.get("tenant_id", ""),
        client_id=raw.get("client_id", ""),
        client_secret=raw.get("client_secret", ""),
        auth_mode=AuthMode(auth_str),
        user_email=raw.get("user_email", ""),
        calendar_id=raw.get("calendar_id", ""),
    )


def load_config(
    config_path: Path | None = None,
    local_path: Path | None = None,
) -> AppConfig:
    """Load and merge config from YAML files + env vars."""
    config_path = config_path or DEFAULT_CONFIG_PATH
    local_path = local_path or LOCAL_CONFIG_PATH

    data: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path) as f:
            data = yaml.safe_load(f) or {}

    if local_path.exists():
        with open(local_path) as f:
            local_data = yaml.safe_load(f) or {}
        data = _deep_merge(data, local_data)

    data = _apply_env_overrides(data)

    sync_raw = data.get("sync", {})
    sync_cfg = SyncConfig(
        interval_minutes=sync_raw.get("interval_minutes", 15),
        look_ahead_days=sync_raw.get("look_ahead_days", 14),
        look_behind_days=sync_raw.get("look_behind_days", 1),
        minimum_attendees=sync_raw.get("minimum_attendees", 2),
        exclude_declined=sync_raw.get("exclude_declined", True),
        exclude_cancelled=sync_raw.get("exclude_cancelled", True),
    )

    master_raw = data.get("master_calendar", {})
    master_cfg = _parse_master(master_raw)

    sources = [_parse_source(s) for s in data.get("sources", [])]

    return AppConfig(
        sync=sync_cfg,
        master_calendar=master_cfg,
        sources=sources,
        db_path=data.get("db_path", "calendar_aggregator.db"),
    )


def save_source_to_config(
    source: SourceConfig,
    config_path: Path | None = None,
    local_path: Path | None = None,
) -> None:
    """Append a new source to config files (structure to config.yaml, secrets to config.local.yaml)."""
    config_path = config_path or DEFAULT_CONFIG_PATH
    local_path = local_path or LOCAL_CONFIG_PATH

    # Load existing
    config_data: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path) as f:
            config_data = yaml.safe_load(f) or {}

    local_data: dict[str, Any] = {}
    if local_path.exists():
        with open(local_path) as f:
            local_data = yaml.safe_load(f) or {}

    # Build source entry (non-secret fields)
    source_entry: dict[str, Any] = {
        "name": source.name,
        "provider": source.provider.value,
        "enabled": source.enabled,
        "color": source.color,
    }

    # Secret entry for config.local.yaml
    secret_entry: dict[str, Any] = {"name": source.name}

    if source.provider == ProviderType.MICROSOFT_GRAPH:
        source_entry["tenant_id"] = source.tenant_id
        source_entry["client_id"] = source.client_id
        source_entry["auth_mode"] = source.auth_mode.value
        if source.auth_mode == AuthMode.APP_ONLY:
            source_entry["user_email"] = source.user_email
            secret_entry["client_secret"] = source.client_secret
    elif source.provider == ProviderType.GOOGLE_CALENDAR:
        source_entry["calendar_id"] = source.calendar_id
        source_entry["credentials_path"] = source.credentials_path
    elif source.provider == ProviderType.ICS_FEED:
        source_entry["ics_url"] = source.ics_url

    config_data.setdefault("sources", []).append(source_entry)

    # Only write secrets file if there are actual secrets
    has_secrets = len(secret_entry) > 1
    if has_secrets:
        local_data.setdefault("sources", []).append(secret_entry)

    with open(config_path, "w") as f:
        yaml.dump(config_data, f, default_flow_style=False, sort_keys=False)

    if has_secrets:
        with open(local_path, "w") as f:
            yaml.dump(local_data, f, default_flow_style=False, sort_keys=False)
