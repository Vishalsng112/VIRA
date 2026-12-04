"""Lifecycle journal for component start, stop and failure records."""

from __future__ import annotations

import uuid

from vira_server.core.contracts import StrictModel
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


class LifecycleEntry(StrictModel):
    entry_id: str
    component_id: str
    action: str
    status: str
    detail: str = ""
    created_at: str = ""


class JournalStore:
    def __init__(self, database: Database | None, registry: OwnershipRegistry | None) -> None:
        self.scope = None
        if database is not None and registry is not None:
            self.scope = RepositoryScope(
                database,
                registry,
                "platform",
                ("lifecycle_journal",),
            )

    def record(self, component_id: str, action: str, status: str, detail: str = "") -> LifecycleEntry:
        entry = LifecycleEntry(
            entry_id=str(uuid.uuid4()),
            component_id=component_id,
            action=action,
            status=status,
            detail=detail,
            created_at=iso_now(),
        )
        if self.scope is not None:
            with self.scope.transaction() as connection:
                connection.execute(
                    """
                    INSERT INTO lifecycle_journal
                        (entry_id, component_id, action, status, detail, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        entry.entry_id,
                        entry.component_id,
                        entry.action,
                        entry.status,
                        entry.detail,
                        entry.created_at,
                    ),
                )
        return entry

    def list_entries(self, limit: int = 100) -> list[LifecycleEntry]:
        if self.scope is None:
            return []
        rows = self.scope.fetchall(
            "SELECT * FROM lifecycle_journal ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [
            LifecycleEntry(
                entry_id=row["entry_id"],
                component_id=row["component_id"],
                action=row["action"],
                status=row["status"],
                detail=row["detail"],
                created_at=row["created_at"],
            )
            for row in rows
        ]


class LifecycleJournal:
    def __init__(self, store: JournalStore | None = None) -> None:
        self.store = store or JournalStore(None, None)
        self._entries: list[LifecycleEntry] = []

    def record(self, component_id: str, action: str, status: str, detail: str = "") -> LifecycleEntry:
        entry = self.store.record(component_id, action, status, detail)
        self._entries.append(entry)
        return entry

    def entries(self) -> list[LifecycleEntry]:
        return list(self._entries)

    def persisted(self, limit: int = 100) -> list[LifecycleEntry]:
        return self.store.list_entries(limit)
