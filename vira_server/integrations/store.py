"""Plugin, generated artifact and notification persistence."""

from __future__ import annotations

import json
import uuid

from vira_server.integrations.contracts import (
    GeneratedArtifact,
    GeneratedArtifactCreate,
    LLMUsage,
    LLMUsageSummary,
    Notification,
    NotificationCreateRequest,
    PluginRecord,
    PluginRegisterRequest,
    UpdateInfo,
)
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

MODULE = "integrations"
TABLES = (
    "plugin_registry",
    "generated_artifacts",
    "llm_usage",
    "notifications",
    "update_metadata",
)
ALLOWED_PLUGIN_PERMISSIONS = {
    "tools.register",
    "routes.register",
    "sensors.register",
    "agents.register",
    "events.read",
    "events.publish",
}


class PluginError(ValueError):
    """Plugin registration is invalid."""


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _load_list(value: str) -> list:
    try:
        loaded = json.loads(value or "[]")
    except json.JSONDecodeError:
        return []
    return loaded if isinstance(loaded, list) else []


class PluginStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def register(self, request: PluginRegisterRequest) -> PluginRecord:
        invalid = set(request.permissions) - ALLOWED_PLUGIN_PERMISSIONS
        if invalid:
            raise PluginError(f"unknown plugin permissions: {sorted(invalid)}")
        plugin = PluginRecord(
            plugin_id=str(uuid.uuid4()),
            name=request.name,
            version=request.version,
            entrypoint=request.entrypoint,
            permissions=request.permissions,
        )
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO plugin_registry
                    (plugin_id, name, version, entrypoint, permissions,
                     enabled, status, created_at, updated_at, last_error,
                     registrations, loaded_at)
                VALUES (?, ?, ?, ?, ?, 1, 'registered', ?, ?, '', '{}', '')
                """,
                (
                    plugin.plugin_id,
                    plugin.name,
                    plugin.version,
                    plugin.entrypoint,
                    _json(list(plugin.permissions)),
                    now,
                    now,
                ),
            )
        return plugin

    def list_plugins(self) -> list[PluginRecord]:
        rows = self.scope.fetchall(
            "SELECT * FROM plugin_registry ORDER BY name"
        )
        return [
            PluginRecord(
                plugin_id=row["plugin_id"],
                name=row["name"],
                version=row["version"],
                entrypoint=row["entrypoint"],
                permissions=tuple(_load_list(row["permissions"])),
                enabled=bool(row["enabled"]),
                status=row["status"],
                last_error=row["last_error"] if "last_error" in row.keys() else "",
                registrations=_load(row["registrations"])
                if "registrations" in row.keys() else {},
            )
            for row in rows
        ]

    def get(self, plugin_id: str) -> PluginRecord | None:
        row = self.scope.fetchone(
            "SELECT * FROM plugin_registry WHERE plugin_id = ?",
            (plugin_id,),
        )
        if row is None:
            return None
        return PluginRecord(
            plugin_id=row["plugin_id"],
            name=row["name"],
            version=row["version"],
            entrypoint=row["entrypoint"],
            permissions=tuple(_load_list(row["permissions"])),
            enabled=bool(row["enabled"]),
            status=row["status"],
            last_error=row["last_error"] if "last_error" in row.keys() else "",
            registrations=_load(row["registrations"])
            if "registrations" in row.keys() else {},
        )

    def update_state(
        self,
        plugin_id: str,
        status: str,
        error: str = "",
        registrations: dict | None = None,
    ) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE plugin_registry SET status = ?, last_error = ?, "
                "registrations = ?, loaded_at = ?, updated_at = ? WHERE plugin_id = ?",
                (
                    status,
                    error,
                    _json(registrations or {}),
                    iso_now(),
                    iso_now(),
                    plugin_id,
                ),
            )
            return cursor.rowcount == 1

    def set_enabled(self, plugin_id: str, enabled: bool) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE plugin_registry SET enabled = ?, updated_at = ? WHERE plugin_id = ?",
                (int(enabled), iso_now(), plugin_id),
            )
            return cursor.rowcount == 1


class GeneratedArtifactStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(self, request: GeneratedArtifactCreate) -> GeneratedArtifact:
        artifact = GeneratedArtifact(
            artifact_id=str(uuid.uuid4()),
            name=request.name,
            kind=request.kind,
            spec=request.spec,
        )
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO generated_artifacts
                    (artifact_id, name, kind, status, approved_at, spec,
                     created_at, updated_at)
                VALUES (?, ?, ?, 'proposed', '', ?, ?, ?)
                """,
                (
                    artifact.artifact_id,
                    artifact.name,
                    artifact.kind,
                    _json(artifact.spec),
                    now,
                    now,
                ),
            )
        return artifact

    def get(self, artifact_id: str) -> GeneratedArtifact | None:
        row = self.scope.fetchone(
            "SELECT * FROM generated_artifacts WHERE artifact_id = ?",
            (artifact_id,),
        )
        if row is None:
            return None
        return GeneratedArtifact(
            artifact_id=row["artifact_id"],
            name=row["name"],
            kind=row["kind"],
            status=row["status"],
            approved_at=row["approved_at"],
            spec=_load(row["spec"]),
        )

    def list_artifacts(self) -> list[GeneratedArtifact]:
        rows = self.scope.fetchall(
            "SELECT * FROM generated_artifacts ORDER BY created_at DESC"
        )
        return [
            GeneratedArtifact(
                artifact_id=row["artifact_id"],
                name=row["name"],
                kind=row["kind"],
                status=row["status"],
                approved_at=row["approved_at"],
                spec=_load(row["spec"]),
            )
            for row in rows
        ]

    def approve(self, artifact_id: str, enable: bool = False) -> bool:
        status = "enabled" if enable else "approved"
        approved_at = iso_now()
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                """
                UPDATE generated_artifacts
                SET status = ?, approved_at = ?, updated_at = ?
                WHERE artifact_id = ?
                """,
                (status, approved_at, iso_now(), artifact_id),
            )
            return cursor.rowcount == 1


class NotificationStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(
        self,
        user_id: int,
        request: NotificationCreateRequest,
        delivered: bool = False,
        delivery_detail: str = "",
    ) -> Notification:
        notification = Notification(
            notification_id=str(uuid.uuid4()),
            user_id=user_id,
            title=request.title,
            body=request.body,
            delivered=delivered,
            delivery_detail=delivery_detail,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO notifications
                    (notification_id, user_id, title, body, read, delivered,
                     delivery_detail, created_at)
                VALUES (?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    notification.notification_id,
                    notification.user_id,
                    notification.title,
                    notification.body,
                    int(delivered),
                    delivery_detail,
                    iso_now(),
                ),
            )
        return notification

    def list_for_user(self, user_id: int, limit: int = 50) -> list[Notification]:
        rows = self.scope.fetchall(
            "SELECT * FROM notifications WHERE user_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        return [
            Notification(
                notification_id=row["notification_id"],
                user_id=int(row["user_id"]),
                title=row["title"],
                body=row["body"],
                read=bool(row["read"]),
                delivered=bool(row["delivered"]) if "delivered" in row.keys() else False,
                delivery_detail=row["delivery_detail"]
                if "delivery_detail" in row.keys() else "",
            )
            for row in rows
        ]

    def delete_user_data(self, user_id: int) -> int:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM notifications WHERE user_id = ?",
                (user_id,),
            )
            return cursor.rowcount

    def mark_read(self, notification_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE notifications SET read = 1 WHERE notification_id = ? AND user_id = ?",
                (notification_id, user_id),
            )
            return cursor.rowcount == 1


class LLMUsageStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def record(
        self,
        provider: str,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> LLMUsage:
        usage = LLMUsage(
            usage_id=str(uuid.uuid4()),
            provider=provider,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO llm_usage
                    (usage_id, provider, model, input_tokens, output_tokens,
                     created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    usage.usage_id,
                    usage.provider,
                    usage.model,
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.created_at,
                ),
            )
        return usage

    def list_usage(self, limit: int = 100) -> list[LLMUsage]:
        rows = self.scope.fetchall(
            "SELECT * FROM llm_usage ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 500)),),
        )
        return [
            LLMUsage(
                usage_id=row["usage_id"],
                provider=row["provider"],
                model=row["model"],
                input_tokens=int(row["input_tokens"]),
                output_tokens=int(row["output_tokens"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def summary(self) -> list[LLMUsageSummary]:
        rows = self.scope.fetchall(
            "SELECT provider, model, COUNT(*) AS calls, "
            "SUM(input_tokens) AS input_tokens, "
            "SUM(output_tokens) AS output_tokens "
            "FROM llm_usage GROUP BY provider, model ORDER BY provider, model"
        )
        return [
            LLMUsageSummary(
                provider=row["provider"],
                model=row["model"],
                calls=int(row["calls"]),
                input_tokens=int(row["input_tokens"] or 0),
                output_tokens=int(row["output_tokens"] or 0),
            )
            for row in rows
        ]


class UpdateStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def save(self, info: UpdateInfo) -> UpdateInfo:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO update_metadata
                    (metadata_id, current_version, latest_version, release_url,
                     checked_at)
                VALUES ('latest', ?, ?, ?, ?)
                ON CONFLICT (metadata_id) DO UPDATE SET
                    current_version = excluded.current_version,
                    latest_version = excluded.latest_version,
                    release_url = excluded.release_url,
                    checked_at = excluded.checked_at
                """,
                (
                    info.current_version,
                    info.latest_version,
                    info.release_url,
                    info.checked_at,
                ),
            )
        return info

    def get(self) -> UpdateInfo | None:
        row = self.scope.fetchone(
            "SELECT * FROM update_metadata WHERE metadata_id = 'latest'"
        )
        if row is None:
            return None
        return UpdateInfo(
            current_version=row["current_version"],
            latest_version=row["latest_version"],
            release_url=row["release_url"],
            checked_at=row["checked_at"],
            update_available=row["latest_version"] != row["current_version"],
        )
