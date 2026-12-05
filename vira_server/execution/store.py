"""Persistence for workspaces, sandboxes and storage objects."""

from __future__ import annotations

import uuid

from vira_server.execution.contracts import (
    SandboxJob,
    SandboxJobStatus,
    SandboxRef,
    StorageObject,
    WorkspaceGrant,
    WorkspaceRef,
    WorkspaceSnapshot,
)
from vira_server.platform.clock import iso_after, iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

MODULE = "execution"
TABLES = (
    "workspaces",
    "sandboxes",
    "sandbox_jobs",
    "storage_objects",
    "workspace_grants",
    "workspace_snapshots",
)


class ExecutionStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create_workspace(
        self,
        user_id: int,
        name: str,
        root: str,
        organization_id: str | None = None,
    ) -> WorkspaceRef:
        workspace = WorkspaceRef(
            workspace_id=str(uuid.uuid4()),
            user_id=user_id,
            name=name,
            root=root,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO workspaces
                    (workspace_id, user_id, organization_id, name, root, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    workspace.workspace_id,
                    workspace.user_id,
                    organization_id,
                    workspace.name,
                    workspace.root,
                    iso_now(),
                ),
            )
        return workspace

    def get_workspace(self, workspace_id: str, user_id: int) -> WorkspaceRef | None:
        row = self.scope.fetchone(
            "SELECT * FROM workspaces WHERE workspace_id = ? AND user_id = ?",
            (workspace_id, user_id),
        )
        return self._workspace(row) if row else None

    def rename_workspace(
        self,
        workspace_id: str,
        user_id: int,
        name: str,
    ) -> WorkspaceRef | None:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE workspaces SET name = ? WHERE workspace_id = ? AND user_id = ?",
                (name, workspace_id, user_id),
            )
            if cursor.rowcount != 1:
                return None
        return self.get_workspace(workspace_id, user_id)

    def delete_workspace(self, workspace_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM sandboxes WHERE workspace_id = ? AND user_id = ?",
                (workspace_id, user_id),
            )
            connection.execute(
                "DELETE FROM workspace_snapshots WHERE workspace_id = ? AND user_id = ?",
                (workspace_id, user_id),
            )
            connection.execute(
                "DELETE FROM workspace_grants WHERE workspace_id = ?",
                (workspace_id,),
            )
            cursor = connection.execute(
                "DELETE FROM workspaces WHERE workspace_id = ? AND user_id = ?",
                (workspace_id, user_id),
            )
            return cursor.rowcount == 1

    def get_workspace_any(self, workspace_id: str) -> WorkspaceRef | None:
        row = self.scope.fetchone(
            "SELECT * FROM workspaces WHERE workspace_id = ?",
            (workspace_id,),
        )
        return self._workspace(row) if row else None

    def add_grant(self, workspace_id: str, user_id: int, role: str) -> WorkspaceGrant:
        grant = WorkspaceGrant(
            grant_id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            user_id=user_id,
            role=role,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO workspace_grants
                    (grant_id, workspace_id, user_id, role, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (grant.grant_id, workspace_id, user_id, role, iso_now()),
            )
        return grant

    def list_grants(self, workspace_id: str) -> list[WorkspaceGrant]:
        rows = self.scope.fetchall(
            "SELECT * FROM workspace_grants WHERE workspace_id = ? ORDER BY created_at",
            (workspace_id,),
        )
        return [
            WorkspaceGrant(
                grant_id=row["grant_id"],
                workspace_id=row["workspace_id"],
                user_id=int(row["user_id"]),
                role=row["role"],
            )
            for row in rows
        ]

    def get_grant(self, workspace_id: str, user_id: int) -> WorkspaceGrant | None:
        row = self.scope.fetchone(
            "SELECT * FROM workspace_grants WHERE workspace_id = ? AND user_id = ?",
            (workspace_id, user_id),
        )
        if row is None:
            return None
        return WorkspaceGrant(
            grant_id=row["grant_id"],
            workspace_id=row["workspace_id"],
            user_id=int(row["user_id"]),
            role=row["role"],
        )

    def delete_grant(self, grant_id: str, workspace_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM workspace_grants WHERE grant_id = ? AND workspace_id = ?",
                (grant_id, workspace_id),
            )
            return cursor.rowcount == 1

    def list_workspaces(self, user_id: int, limit: int = 100) -> list[WorkspaceRef]:
        rows = self.scope.fetchall(
            "SELECT * FROM workspaces WHERE user_id = ? ORDER BY created_at LIMIT ?",
            (user_id, max(1, min(int(limit), 200))),
        )
        workspaces = [self._workspace(row) for row in rows]
        granted_ids = [
            row["workspace_id"]
            for row in self.scope.fetchall(
                "SELECT workspace_id FROM workspace_grants WHERE user_id = ?",
                (user_id,),
            )
        ]
        known = {workspace.workspace_id for workspace in workspaces}
        for workspace_id in granted_ids:
            if workspace_id in known:
                continue
            row = self.scope.fetchone(
                "SELECT * FROM workspaces WHERE workspace_id = ?",
                (workspace_id,),
            )
            if row is not None:
                workspaces.append(self._workspace(row))
        return workspaces

    def create_sandbox(
        self,
        workspace_id: str,
        user_id: int,
        root: str,
        image: str = "",
        network_policy: str = "off",
    ) -> SandboxRef:
        sandbox = SandboxRef(
            sandbox_id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            status="created",
            image=image,
            network_policy=network_policy,
        )
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO sandboxes
                    (sandbox_id, workspace_id, user_id, status, root,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sandbox.sandbox_id,
                    workspace_id,
                    user_id,
                    sandbox.status,
                    root,
                    now,
                    now,
                ),
            )
        return sandbox

    def get_sandbox(self, sandbox_id: str, user_id: int) -> dict | None:
        row = self.scope.fetchone(
            "SELECT * FROM sandboxes WHERE sandbox_id = ? AND user_id = ?",
            (sandbox_id, user_id),
        )
        return dict(row) if row else None

    def get_active_sandbox(self, workspace_id: str, user_id: int) -> dict | None:
        row = self.scope.fetchone(
            "SELECT * FROM sandboxes WHERE workspace_id = ? AND user_id = ? "
            "AND status IN ('created', 'ready') ORDER BY created_at DESC LIMIT 1",
            (workspace_id, user_id),
        )
        return dict(row) if row else None

    def set_sandbox_container(self, sandbox_id: str, container_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE sandboxes SET container_id = ?, updated_at = ? WHERE sandbox_id = ?",
                (container_id, iso_now(), sandbox_id),
            )
            return cursor.rowcount == 1

    def touch_sandbox(self, sandbox_id: str) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                "UPDATE sandboxes SET last_used_at = ?, updated_at = ? "
                "WHERE sandbox_id = ?",
                (iso_now(), iso_now(), sandbox_id),
            )

    def list_idle_sandboxes(self, idle_seconds: int) -> list[dict]:
        cutoff = iso_after(-max(0, int(idle_seconds)))
        rows = self.scope.fetchall(
            "SELECT * FROM sandboxes WHERE status IN ('created', 'ready') "
            "AND COALESCE(last_used_at, created_at) <= ?",
            (cutoff,),
        )
        return [dict(row) for row in rows]

    def create_snapshot(
        self,
        workspace_id: str,
        user_id: int,
        label: str,
        path: str,
    ) -> WorkspaceSnapshot:
        snapshot = WorkspaceSnapshot(
            snapshot_id=str(uuid.uuid4()),
            workspace_id=workspace_id,
            user_id=user_id,
            label=label,
            path=path,
            created_at=iso_now(),
        )
        with self.scope.transaction() as connection:
            connection.execute(
                "INSERT INTO workspace_snapshots "
                "(snapshot_id, workspace_id, user_id, label, path, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    snapshot.snapshot_id,
                    workspace_id,
                    user_id,
                    label,
                    path,
                    snapshot.created_at,
                ),
            )
        return snapshot

    def get_snapshot(self, snapshot_id: str, user_id: int) -> WorkspaceSnapshot | None:
        row = self.scope.fetchone(
            "SELECT * FROM workspace_snapshots "
            "WHERE snapshot_id = ? AND user_id = ?",
            (snapshot_id, user_id),
        )
        return self._snapshot(row) if row else None

    def list_snapshots(self, workspace_id: str, user_id: int) -> list[WorkspaceSnapshot]:
        rows = self.scope.fetchall(
            "SELECT * FROM workspace_snapshots "
            "WHERE workspace_id = ? AND user_id = ? ORDER BY created_at DESC",
            (workspace_id, user_id),
        )
        return [self._snapshot(row) for row in rows]

    def delete_snapshot(self, snapshot_id: str, user_id: int) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM workspace_snapshots "
                "WHERE snapshot_id = ? AND user_id = ?",
                (snapshot_id, user_id),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _snapshot(row) -> WorkspaceSnapshot:
        return WorkspaceSnapshot(
            snapshot_id=row["snapshot_id"],
            workspace_id=row["workspace_id"],
            user_id=int(row["user_id"]),
            label=row["label"],
            path=row["path"],
            created_at=row["created_at"],
        )

    def update_sandbox_status(self, sandbox_id: str, status: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE sandboxes SET status = ?, updated_at = ? WHERE sandbox_id = ?",
                (status, iso_now(), sandbox_id),
            )
            return cursor.rowcount == 1

    def create_job(self, sandbox_id: str, command: str) -> SandboxJob:
        job = SandboxJob(
            job_id=str(uuid.uuid4()),
            sandbox_id=sandbox_id,
            status=SandboxJobStatus.QUEUED,
            command=command,
        )
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO sandbox_jobs
                    (job_id, sandbox_id, command, status, output, created_at,
                     updated_at)
                VALUES (?, ?, ?, ?, '', ?, ?)
                """,
                (job.job_id, sandbox_id, command, job.status.value, now, now),
            )
        return job

    def update_job(self, job: SandboxJob) -> SandboxJob:
        with self.scope.transaction() as connection:
            connection.execute(
                "UPDATE sandbox_jobs SET status = ?, output = ?, exit_code = ?, "
                "truncated = ?, updated_at = ? WHERE job_id = ?",
                (
                    job.status.value,
                    job.output,
                    job.exit_code,
                    int(job.truncated),
                    iso_now(),
                    job.job_id,
                ),
            )
        return job

    def get_job(self, job_id: str) -> SandboxJob | None:
        row = self.scope.fetchone(
            "SELECT * FROM sandbox_jobs WHERE job_id = ?",
            (job_id,),
        )
        return self._job(row) if row else None

    def create_object(
        self,
        user_id: int | None,
        key: str,
        path: str,
        size: int,
        content_type: str,
    ) -> StorageObject:
        obj = StorageObject(
            object_id=str(uuid.uuid4()),
            key=key,
            size=size,
            content_type=content_type,
            user_id=user_id,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO storage_objects
                    (object_id, user_id, key, path, size, content_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    obj.object_id,
                    user_id,
                    key,
                    path,
                    size,
                    content_type,
                    iso_now(),
                ),
            )
        return obj

    def get_object(self, object_id: str, user_id: int | None = None) -> dict | None:
        if user_id is None:
            row = self.scope.fetchone(
                "SELECT * FROM storage_objects WHERE object_id = ?",
                (object_id,),
            )
        else:
            row = self.scope.fetchone(
                "SELECT * FROM storage_objects WHERE object_id = ? AND user_id = ?",
                (object_id, user_id),
            )
        return dict(row) if row else None

    def list_objects(self, user_id: int | None = None, limit: int = 100) -> list[StorageObject]:
        if user_id is None:
            rows = self.scope.fetchall(
                "SELECT * FROM storage_objects ORDER BY created_at DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            )
        else:
            rows = self.scope.fetchall(
                "SELECT * FROM storage_objects WHERE user_id = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (user_id, max(1, min(int(limit), 200))),
            )
        return [
            StorageObject(
                object_id=row["object_id"],
                key=row["key"],
                size=int(row["size"]),
                content_type=row["content_type"],
                user_id=row["user_id"],
            )
            for row in rows
        ]

    def delete_object(self, object_id: str, user_id: int | None = None) -> bool:
        if user_id is None:
            clause = "object_id = ?"
            params = (object_id,)
        else:
            clause = "object_id = ? AND user_id = ?"
            params = (object_id, user_id)
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                f"DELETE FROM storage_objects WHERE {clause}",
                params,
            )
            return cursor.rowcount == 1

    def usage_bytes(self, user_id: int | None = None) -> tuple[int, int]:
        if user_id is None:
            row = self.scope.fetchone(
                "SELECT COUNT(*) AS count, COALESCE(SUM(size), 0) AS size "
                "FROM storage_objects"
            )
        else:
            row = self.scope.fetchone(
                "SELECT COUNT(*) AS count, COALESCE(SUM(size), 0) AS size "
                "FROM storage_objects WHERE user_id = ?",
                (user_id,),
            )
        return int(row["count"]) if row else 0, int(row["size"]) if row else 0

    def workspaces_for_user(self, user_id: int, limit: int = 1000) -> list[WorkspaceRef]:
        return self.list_workspaces(user_id, limit)

    def delete_user_data(self, user_id: int) -> dict[str, int]:
        with self.scope.transaction() as connection:
            workspace_ids = [
                row["workspace_id"]
                for row in connection.execute(
                    "SELECT workspace_id FROM workspaces WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            ]
            counts = {"workspaces": len(workspace_ids), "sandboxes": 0, "jobs": 0, "objects": 0}
            for workspace_id in workspace_ids:
                sandbox_ids = [
                    row["sandbox_id"]
                    for row in connection.execute(
                        "SELECT sandbox_id FROM sandboxes WHERE workspace_id = ?",
                        (workspace_id,),
                    ).fetchall()
                ]
                counts["sandboxes"] += len(sandbox_ids)
                for sandbox_id in sandbox_ids:
                    counts["jobs"] += connection.execute(
                        "DELETE FROM sandbox_jobs WHERE sandbox_id = ?", (sandbox_id,)
                    ).rowcount
                connection.execute("DELETE FROM sandboxes WHERE workspace_id = ?", (workspace_id,))
            connection.execute("DELETE FROM workspaces WHERE user_id = ?", (user_id,))
            connection.execute(
                "DELETE FROM workspace_grants WHERE user_id = ?", (user_id,)
            )
            counts["objects"] = connection.execute(
                "DELETE FROM storage_objects WHERE user_id = ?", (user_id,)
            ).rowcount
            return counts

    @staticmethod
    def _workspace(row) -> WorkspaceRef:
        return WorkspaceRef(
            workspace_id=row["workspace_id"],
            user_id=int(row["user_id"]),
            name=row["name"],
            root=row["root"],
        )

    @staticmethod
    def _job(row) -> SandboxJob:
        return SandboxJob(
            job_id=row["job_id"],
            sandbox_id=row["sandbox_id"],
            status=SandboxJobStatus(row["status"]),
            command=row["command"],
            output=row["output"],
            exit_code=row["exit_code"],
            truncated=bool(row["truncated"]),
        )
