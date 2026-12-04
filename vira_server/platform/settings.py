"""Typed server settings and explicit configuration loading."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping

import yaml
from pydantic import Field

from vira_server.core.contracts import StrictModel


class ServerSettings(StrictModel):
    environment: str = "production"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    data_dir: Path = Path("/data")
    workspace_root: Path = Path("/workspaces")
    storage_root: Path = Path("/storage")
    plugins_dir: Path | None = None
    database_url: str | None = None
    log_level: str = "INFO"
    session_secret: str | None = None
    auth_cookie_secure: bool = False
    auth_cookie_samesite: str = "lax"
    allowed_origins: tuple[str, ...] = ()
    llm_providers: dict[str, dict[str, Any]] = Field(default_factory=dict)
    default_llm_provider: str = "echo"
    storage_backend: str = "local"
    storage_user_quota_bytes: int = Field(default=1_073_741_824, ge=1)
    workspace_quota_bytes: int = Field(default=536_870_912, ge=1)
    sandbox_backend: str = "bubblewrap"
    sandbox_bwrap_binary: str = "bwrap"
    sandbox_timeout_seconds: int = Field(default=60, ge=1, le=86400)
    sandbox_max_output_bytes: int = Field(default=200_000, ge=1024)
    sandbox_memory_mb: int = Field(default=2048, ge=16)
    sandbox_cpu_seconds: int = Field(default=60, ge=1)
    sandbox_max_processes: int = Field(default=128, ge=1)
    sandbox_network_enabled: bool = False
    workspace_max_file_bytes: int = Field(default=1_000_000, ge=1)
    tool_timeout_seconds: float = Field(default=30.0, gt=0)
    mcp_connect_timeout: float = Field(default=10.0, gt=0)
    mcp_operation_timeout: float = Field(default=60.0, gt=0)
    tool_database_path: str = ""
    web_search_url: str = "https://html.duckduckgo.com/html/"
    web_timeout_seconds: float = Field(default=20.0, gt=0)
    web_max_bytes: int = Field(default=2_000_000, ge=1024)
    web_user_agent: str = "VIRA-Server/1.0"
    server_version: str = "0.1.0"
    agent_run_timeout_seconds: float = Field(default=120.0, gt=0)
    agent_subagent_timeout_seconds: float = Field(default=60.0, gt=0)
    agent_max_subagent_depth: int = Field(default=2, ge=1)
    agent_max_subagents_per_run: int = Field(default=4, ge=1)
    agent_tool_result_max_chars: int = Field(default=8000, ge=128)
    agent_compaction_chars: int = Field(default=12000, ge=1000)
    job_retention_days: int = Field(default=7, ge=1)
    backup_retention_count: int = Field(default=7, ge=1)
    backup_encryption_key: str = ""
    alert_dead_letter_threshold: int = Field(default=1, ge=1)
    alert_failed_outbox_threshold: int = Field(default=1, ge=1)
    alert_backup_age_hours: int = Field(default=48, ge=1)
    scaling_broker: str = "database"
    notification_webhook_url: str = ""
    notification_webhook_token: str = ""
    update_check_url: str = ""
    device_event_rate_limit_per_minute: int = Field(default=600, ge=1)
    device_event_batch_limit: int = Field(default=500, ge=1)
    device_pairing_ttl_seconds: int = Field(default=600, ge=30, le=3600)
    public_base_url: str = ""
    cloudflare_tunnel_hostname: str = ""
    fcm_service_account_file: str = ""
    fcm_project_id: str = ""
    push_relay_url: str = ""
    push_relay_token: str = ""
    s3_bucket: str = ""
    s3_endpoint: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    config_path: Path | None = None


def _read_yaml(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle) or {}
    if not isinstance(loaded, dict):
        raise ValueError("server configuration must be a mapping")
    section = loaded.get("server")
    if isinstance(section, dict):
        return dict(section)
    return dict(loaded)


def _environment_overrides(environ: Mapping[str, str]) -> dict[str, Any]:
    mapping = {
        "VIRA_ENV": "environment",
        "VIRA_API_HOST": "api_host",
        "VIRA_API_PORT": "api_port",
        "VIRA_DATA_DIR": "data_dir",
        "VIRA_WORKSPACE_ROOT": "workspace_root",
        "VIRA_STORAGE_ROOT": "storage_root",
        "VIRA_PLUGINS_DIR": "plugins_dir",
        "VIRA_DATABASE_URL": "database_url",
        "VIRA_LOG_LEVEL": "log_level",
        "VIRA_SESSION_SECRET": "session_secret",
    }
    values: dict[str, Any] = {}
    for source, target in mapping.items():
        if source in environ:
            values[target] = environ[source]
    return values


def load_settings(
    config_path: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ServerSettings:
    selected = config_path if config_path is not None else os.environ.get("VIRA_CONFIG")
    path = Path(selected) if selected is not None else None
    values = _read_yaml(path)
    environment = os.environ if environ is None else environ
    values.update(_environment_overrides(environment))
    ollama_url = environment.get("VIRA_OLLAMA_URL")
    ollama_model = environment.get("VIRA_OLLAMA_MODEL")
    if ollama_url or ollama_model:
        providers = dict(values.get("llm_providers") or {})
        local = dict(providers.get("local") or {})
        local.setdefault("type", "ollama")
        if ollama_url:
            local["base_url"] = ollama_url
        if ollama_model:
            local["models"] = [ollama_model]
            values["default_llm_provider"] = "local"
        providers["local"] = local
        values["llm_providers"] = providers
    if path is not None:
        values["config_path"] = path
    return ServerSettings(**values)


def settings_diagnostics(settings: ServerSettings) -> dict[str, Any]:
    return {
        "environment": settings.environment,
        "api": {"host": settings.api_host, "port": settings.api_port},
        "database": settings.database_url or str(settings.data_dir / "vira-server.sqlite3"),
        "data_dir": str(settings.data_dir),
        "workspace_root": str(settings.workspace_root),
        "storage": settings.storage_backend,
        "sandbox": settings.sandbox_backend,
        "device_event_rate_limit": settings.device_event_rate_limit_per_minute,
        "llm_provider": settings.default_llm_provider,
        "config_path": str(settings.config_path) if settings.config_path else None,
    }
