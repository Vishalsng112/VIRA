"""Legacy SQLite/PostgreSQL importer for the new server schema."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from pydantic import Field

from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import StrictModel
from vira_server.platform.clock import iso_now
from vira_server.platform.settings import ServerSettings


class TableReport(StrictModel):
    source: str
    target: str
    source_rows: int = 0
    imported_rows: int = 0
    status: str = "ok"
    detail: str = ""


class MigrationReport(StrictModel):
    source: str
    target: str
    dry_run: bool = False
    tables: list[TableReport] = Field(default_factory=list)
    total_rows: int = 0
    imported_rows: int = 0
    warnings: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class Column:
    target: str
    source: str = ""
    default: Any = None
    transform: Callable[[dict], Any] | None = None


@dataclass(frozen=True)
class TablePlan:
    source: str
    target: str
    columns: tuple[Column, ...]
    where: str = ""


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> str:
    return iso_now()


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _plans() -> list[TablePlan]:
    return [
        TablePlan("users", "users", (
            Column("id", "id"),
            Column("public_id", transform=lambda row: _uuid()),
            Column("username", "username"),
            Column("password_hash", "password_hash"),
            Column("role", "role", "user"),
            Column("status", default="active"),
            Column("recovery_code_hash", "recovery_code_hash", ""),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("sessions", "sessions", (
            Column("session_id_hash", "session_id_hash"),
            Column("user_id", "user_id"),
            Column("created_at", "created_at"),
            Column("expires_at", "expires_at"),
        )),
        TablePlan("auth_audit", "auth_audit", (
            Column("audit_id", "id", transform=lambda row: str(row.get("id") or _uuid())),
            Column("user_id", "user_id"),
            Column("event_type", "event_type", "legacy"),
            Column("detail", "action", ""),
            Column("created_at", "created_at"),
        )),
        TablePlan("organizations", "organizations", (
            Column("organization_id", "id"),
            Column("name", "name"),
            Column("slug", "slug"),
            Column("owner_user_id", "owner_user_id"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("organization_members", "organization_members", (
            Column("organization_id", "organization_id"),
            Column("user_id", "user_id"),
            Column("role", "role", "member"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("households", "households", (
            Column("household_id", "id"),
            Column("name", "name"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("household_members", "household_members", (
            Column("household_id", "household_id"),
            Column("user_id", "user_id"),
            Column("role", "role", "adult"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("notebooks", "notebooks", (
            Column("notebook_id", "id"),
            Column("household_id", "household_id"),
            Column("owner_user_id", "owner_user_id"),
            Column("title", "title"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "updated_at", transform=lambda row: str(row.get("updated_at") or _now())),
        )),
        TablePlan("devices", "devices", (
            Column("device_id", "id"),
            Column("user_id", "created_by_user_id", 1),
            Column("name", "display_name"),
            Column("platform", "platform"),
            Column("app_version", "client_version", ""),
            Column("status", "status", "active"),
            Column("capabilities", "capabilities", "[]"),
            Column("visibility", default="shared"),
            Column("credential_id", transform=lambda row: _uuid()),
            Column("credential_hash", transform=lambda row: _hash(f"{row.get('id')}:migrated")),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("last_seen_at", "last_seen_at", ""),
        )),
        TablePlan("device_events", "device_events", (
            Column("event_id", "event_id"),
            Column("device_id", "device_id"),
            Column("event_type", "event_type"),
            Column("schema_version", "schema_version", 1),
            Column("occurred_at", "occurred_at"),
            Column("received_at", default=_now()),
            Column("payload", "payload", "{}"),
        )),
        TablePlan("device_consents", "device_consents", (
            Column("device_id", "device_id"),
            Column("event_type", "collector"),
            Column("granted", "enabled", 0),
            Column("updated_at", "updated_at"),
        )),
        TablePlan("device_commands", "device_commands", (
            Column("command_id", "id"),
            Column("device_id", "device_id"),
            Column("command_type", "kind"),
            Column("payload", "payload", "{}"),
            Column("status", "status", "queued"),
            Column("result", "result", ""),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("acknowledged_at", "completed_at", ""),
        )),
        TablePlan("insight_daily", "insight_rollups", (
            Column("device_id", "device_id"),
            Column("day", "day"),
            Column("focus_minutes", "focus_ms", 0, lambda row: int((row.get("focus_ms") or 0) / 60000)),
            Column("screen_minutes", "screen_ms", 0, lambda row: int((row.get("screen_ms") or 0) / 60000)),
            Column("summary", default="legacy insight"),
            Column("updated_at", "updated_at", transform=lambda row: str(row.get("updated_at") or _now())),
        )),
        TablePlan("knowledge_items", "knowledge_items", (
            Column("item_id", "id"),
            Column("user_id", "user_id"),
            Column("organization_id", "organization_id"),
            Column("scope", "scope", "personal"),
            Column("kind", "kind", "note"),
            Column("status", "status", "proposed"),
            Column("title", "summary", transform=lambda row: str(row.get("summary") or row.get("content") or "")[:80]),
            Column("content", "content"),
            Column("confidence", "confidence", 0.5),
            Column("importance", "importance", 0),
            Column("source", "source", "{}"),
            Column("metadata", "metadata", "{}"),
            Column("use_count", default=0),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "updated_at", transform=lambda row: str(row.get("updated_at") or _now())),
        )),
        TablePlan("rag_documents", "rag_documents", (
            Column("document_id", "id"),
            Column("user_id", "user_id"),
            Column("title", "title"),
            Column("source", "source", ""),
            Column("content", default=""),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("rag_chunks", "rag_chunks", (
            Column("chunk_id", "id"),
            Column("document_id", "document_id"),
            Column("chunk_index", "chunk_index", 0),
            Column("content", "content"),
        )),
        TablePlan("conversations", "conversations", (
            Column("conversation_id", "id"),
            Column("user_id", "user_id"),
            Column("title", "title", "Migrated conversation"),
            Column("created_at", "created_at"),
            Column("updated_at", "updated_at"),
        )),
        TablePlan("messages", "conversation_messages", (
            Column("message_id", "id"),
            Column("conversation_id", "conversation_id"),
            Column("role", "role"),
            Column("content", "content"),
            Column("created_at", "created_at"),
        )),
        TablePlan("agent_runs", "agent_runs", (
            Column("run_id", "id"),
            Column("agent_id", "agent_id", "assistant"),
            Column("user_id", "user_id"),
            Column("conversation_id", "conversation_id", ""),
            Column("status", "status", "succeeded"),
            Column("input", default=""),
            Column("result", default=""),
            Column("error", "error", ""),
            Column("cancel_requested", default=0),
            Column("created_at", "created_at"),
            Column("updated_at", "updated_at"),
        )),
        TablePlan("agent_run_events", "agent_run_events", (
            Column("event_id", "id"),
            Column("run_id", "run_id"),
            Column("sequence", "seq", 1),
            Column("event_type", "event_type"),
            Column("payload", "data", "{}"),
            Column("created_at", "created_at"),
        )),
        TablePlan("workspaces", "workspaces", (
            Column("workspace_id", "id"),
            Column("user_id", "owner_user_id"),
            Column("organization_id", "organization_id"),
            Column("name", "name"),
            Column("root", "path"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("objects", "storage_objects", (
            Column("object_id", "id"),
            Column("user_id", "user_id"),
            Column("key", "object_key"),
            Column("path", "storage_key"),
            Column("size", "size_bytes", 0),
            Column("content_type", "content_type", ""),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
        )),
        TablePlan("llm_usage", "llm_usage", (
            Column("usage_id", "id", transform=lambda row: str(row.get("id") or _uuid())),
            Column("provider", "provider", "legacy"),
            Column("model", "model", "unknown"),
            Column("input_tokens", "prompt_tokens", 0),
            Column("output_tokens", "completion_tokens", 0),
            Column("created_at", "created_at"),
        )),
        TablePlan("generated_artifacts", "generated_artifacts", (
            Column("artifact_id", "id"),
            Column("name", "name"),
            Column("kind", "kind"),
            Column("status", "status", "proposed"),
            Column("approved_at", "approved_at", ""),
            Column("spec", "spec", "{}"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "updated_at", transform=lambda row: str(row.get("updated_at") or _now())),
        )),
        TablePlan("plugins", "plugin_registry", (
            Column("plugin_id", "id"),
            Column("name", "name"),
            Column("version", "version"),
            Column("entrypoint", "entrypoint"),
            Column("permissions", "permissions", "[]"),
            Column("enabled", "enabled", 1),
            Column("status", "status", "registered"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "updated_at", transform=lambda row: str(row.get("updated_at") or _now())),
        )),
        TablePlan("mcp_servers", "mcp_servers", (
            Column("server_id", "id"),
            Column("name", "name"),
            Column("endpoint", default=""),
            Column("transport", "transport", "stdio"),
            Column("command", "command", ""),
            Column("args", "args", "[]"),
            Column("env", "env", "{}"),
            Column("url", "url", ""),
            Column("allowed_tools", "allowed_tools", "[]"),
            Column("denied_tools", "denied_tools", "[]"),
            Column("status", "status", "configured"),
            Column("created_at", "created_at", transform=lambda row: str(row.get("created_at") or _now())),
            Column("updated_at", "updated_at", transform=lambda row: str(row.get("updated_at") or _now())),
        )),
        TablePlan("user_notifications", "notifications", (
            Column("notification_id", "id"),
            Column("user_id", "user_id"),
            Column("title", "title"),
            Column("body", "body"),
            Column("read", "read_at", 0, lambda row: 1 if row.get("read_at") else 0),
            Column("delivered", "status", 0, lambda row: 1 if row.get("status") == "delivered" else 0),
            Column("delivery_detail", default="migrated"),
            Column("created_at", "created_at"),
        )),
    ]


class LegacyImporter:
    def __init__(self, source: str, settings: ServerSettings) -> None:
        self.source = source
        self.settings = settings

    def dry_run(self) -> MigrationReport:
        return self._run(apply=False)

    def run(self) -> MigrationReport:
        apply_migrations(self.settings)
        return self._run(apply=True)

    def _run(self, apply: bool) -> MigrationReport:
        rows_by_table = self._read_source()
        report = MigrationReport(
            source=self.source,
            target=str(self.settings.data_dir),
            dry_run=not apply,
        )
        database = database_from_settings(self.settings)
        ownership = build_ownership_registry()
        for plan in _plans():
            source_rows = rows_by_table.get(plan.source)
            if source_rows is None:
                report.tables.append(TableReport(
                    source=plan.source,
                    target=plan.target,
                    status="missing",
                    detail="source table not present",
                ))
                continue
            imported = 0
            error = ""
            if apply:
                try:
                    imported = self._insert(database, ownership, plan, source_rows)
                except Exception as exc:
                    error = str(exc)
            report.tables.append(TableReport(
                source=plan.source,
                target=plan.target,
                source_rows=len(source_rows),
                imported_rows=imported,
                status="failed" if error else "ok",
                detail=error,
            ))
            report.total_rows += len(source_rows)
            report.imported_rows += imported
        if any(item.status == "missing" for item in report.tables):
            report.warnings.append("some source tables were absent and were skipped")
        if any(plan.source == "devices" for plan in _plans()):
            report.warnings.append(
                "migrated device credentials are placeholders; devices must re-pair"
            )
        return report

    def _read_source(self) -> dict[str, list[dict]]:
        if self.source.startswith(("postgresql://", "postgres://")):
            import psycopg
            from psycopg.rows import dict_row

            rows: dict[str, list[dict]] = {}
            with psycopg.connect(self.source, row_factory=dict_row) as connection:
                for plan in _plans():
                    try:
                        with connection.cursor() as cursor:
                            cursor.execute(f'SELECT * FROM "{plan.source}"')
                            rows[plan.source] = [dict(row) for row in cursor.fetchall()]
                    except Exception:
                        continue
            return rows
        path = Path(self.source)
        if not path.exists():
            raise FileNotFoundError(str(path))
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        rows = {}
        try:
            for plan in _plans():
                try:
                    fetched = connection.execute(
                        f'SELECT * FROM "{plan.source}"'
                    ).fetchall()
                    rows[plan.source] = [dict(row) for row in fetched]
                except sqlite3.OperationalError:
                    continue
        finally:
            connection.close()
        return rows

    @staticmethod
    def _insert(database, ownership, plan: TablePlan, rows: list[dict]) -> int:
        names = [column.target for column in plan.columns]
        placeholders = ", ".join("?" for _ in names)
        sql = (
            f'INSERT OR REPLACE INTO "{plan.target}" '
            f'({", ".join(names)}) VALUES ({placeholders})'
        )
        imported = 0
        with database.transaction() as connection:
            for row in rows:
                values = []
                for column in plan.columns:
                    if column.transform is not None:
                        values.append(column.transform(row))
                    elif column.source:
                        value = row.get(column.source, column.default)
                        values.append(value)
                    else:
                        values.append(column.default)
                connection.execute(sql, tuple(values))
                imported += 1
        return imported
