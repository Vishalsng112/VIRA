"""Known configuration keys and coherence checks for ``vira doctor``.

The schema is intentionally a small allow-list rather than a second copy of
``config.yaml``. It catches the common failure mode -- a key that no longer
exists or a section that was renamed -- without rejecting agent-specific config
blocks that plugins and future agents may add.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

TOP_LEVEL_KEYS = {
    "kernel", "auth", "access", "api", "metrics",
    "devices", "sensors", "plugins", "security", "rate_limits", "sandbox",
    "workspace", "tools", "knowledge", "mcp_server", "database_mcp", "llm",
    "agents", "agent_policy", "agent_scheduler", "agent_mailbox",
    "notifications", "jobs",
}

# Values are the allowed keys of a mapping, or the item keys for a list of
# mappings. ``"*"`` means the section is intentionally open-ended.
SECTION_KEYS: dict[str, Any] = {
    "kernel": {
        "name", "checkpoint_dir", "logs_dir", "plugins_dir",
    },
    "auth": {
        "secret_key", "session_cookie_name", "session_max_age", "https_only",
        "database_url",
    },
    "access": {"provider", "public_url", "cloudflare", "lan", "tailscale"},
    "access.cloudflare": {
        "enabled", "public_url", "hostname", "tunnel_name", "tunnel_id",
        "service_url", "binary",
    },
    "access.lan": {
        "enabled", "scheme", "address", "port", "interface", "prefer_dns_name",
        "timeout_seconds",
    },
    "access.tailscale": {
        "enabled", "binary", "hostname", "scheme", "port", "prefer_dns_name",
        "timeout_seconds",
    },
    "api": {"docs_enabled", "chat_timeout_seconds"},
    "metrics": {"enabled", "retention_minutes"},
    "devices": {"credential_ttl_days", "local", "event_policy"},
    "devices.local": {"display_name", "share_with_all_users"},
    "devices.event_policy": {
        "max_batch_size", "max_event_payload_bytes", "max_batch_bytes",
        "max_future_skew_seconds", "max_past_age_days",
        "supported_schema_versions", "events_per_minute",
        "heartbeats_per_minute", "types",
    },
    "devices.event_policy.types": {
        "pattern", "class", "persist_payload", "keep_latest", "retention_hours",
    },
    "sensors": "*",
    "plugins": {
        "directories", "allow_write_tools", "allowed_permissions",
        "denied_permissions", "data_dir",
    },
    "security": {"allowed_origins", "approvals", "grants",
                 "default_permissions", "policy"},
    "security.approvals": {
        "enabled", "ttl_minutes", "wait_seconds", "poll_seconds",
    },
    "security.grants": {
        "conversation_days", "project_days", "persistent_days",
        "persistent_enabled", "persistent_requires_admin",
    },
    "security.policy": {"default", "default_policy", "roles", "policies"},
    "security.policy.roles": "*",
    "security.policy.policies": "*",
    "rate_limits": {"enabled"},
    "sandbox": {
        "backend", "root", "execution_mode", "bwrap_binary", "extra_path",
        "network_enabled", "timeout_seconds", "max_processes", "cpu_seconds",
        "memory_mb", "allow_package_install", "allow_shell",
        "workspace_quota_mb", "max_output_bytes", "readonly_mounts",
    },
    "workspace": {
        "root", "allow_user_paths", "default_execution_mode",
    },
    "tools": {"workspace_root"},
    "knowledge": {"backend", "cache", "cache_ttl_seconds", "system_id",
                  "promotion_min_confidence", "promotion_min_confirmations",
                  "promotion_scan_limit", "event_poll_seconds",
                  "embedding_provider", "embedding_model",
                  "embedding_base_url", "embedding_timeout_seconds"},
    "mcp_server": {"command", "permissions"},
    "database_mcp": {"enabled", "command", "permissions"},
    "llm": {"default_model", "models"},
    "llm.models": {
        "name", "provider", "model", "base_url", "api_key", "temperature",
        "num_ctx", "think",
    },
    "agents": {"name", "module", "class", "agent_id", "enabled", "config"},
    "agent_policy": {"load_persisted_agents", "allowed_modules",
                     "default_agent", "profiles_dir",
                     "profile_max_tokens"},
    "agent_mailbox": {"retention_days", "poll_interval_seconds"},
    "agent_scheduler": {
        "enabled", "tick_seconds", "max_concurrent", "max_runs_per_tick",
        "lock_seconds", "run_timeout_seconds", "notify_on_error",
        "default_timezone",
    },
    "notifications": {
        "webhook_url", "webhook_timeout_seconds", "max_attempts",
        "push_provider", "push_relay_url", "push_relay_token",
        "push_timeout_seconds", "fcm_service_account_file", "fcm_project_id",
    },
    "jobs": {
        "worker_interval", "rollup_days", "retention_days",
        "schedule_run_retention_days", "backup_keep",
    },
}

OPEN_PREFIXES = ("agents[].config.", "sensors[].")


def _walk(value: Any, section: str, path: str, unknown: list[str]) -> None:
    if isinstance(value, dict):
        allowed = SECTION_KEYS.get(section)
        if allowed == "*":
            return
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            if _open(child_path):
                continue
            if allowed is not None and key not in allowed:
                unknown.append(child_path)
            _walk(child, f"{section}.{key}" if section else key, child_path, unknown)
        return
    if isinstance(value, list):
        item_schema = SECTION_KEYS.get(section)
        if item_schema == "*":
            return
        for index, item in enumerate(value):
            if isinstance(item, (dict, list)):
                _walk(item, section, f"{path}[{index}]", unknown)


def unknown_keys(config: dict) -> list[str]:
    """Return config paths that are not in the known schema, in document order."""
    unknown: list[str] = []
    for key, value in (config or {}).items():
        if key not in TOP_LEVEL_KEYS:
            unknown.append(key)
        _walk(value, key, key, unknown)
    return unknown


def _normalize(path: str) -> str:
    return re.sub(r"\[\d+\]", "[]", path)


def _open(path: str) -> bool:
    path = _normalize(path)
    return any(path == prefix.rstrip(".") or path.startswith(prefix)
               for prefix in OPEN_PREFIXES)


def filter_open(keys: Iterable[str]) -> list[str]:
    """Drop paths inside intentionally open-ended sections."""
    return [key for key in keys if not _open(key)]
