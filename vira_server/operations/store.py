"""Durable job, outbox, alert and backup persistence."""

from __future__ import annotations

import json
import uuid

from vira_server.operations.contracts import (
    Alert,
    BackupRecord,
    Job,
    JobLease,
    JobStatus,
    WorkerHealth,
)
from vira_server.operations.migrations import MODULE, TABLES
from vira_server.platform.clock import iso_after, iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope


def _json(value) -> str:
    return json.dumps(value, default=str)


def _load(value: str) -> dict:
    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}


class JobStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def enqueue(self, job_type: str, payload: dict, max_attempts: int = 5) -> Job:
        now = iso_now()
        job = Job(
            job_id=str(uuid.uuid4()),
            type=job_type,
            payload=payload,
            max_attempts=max_attempts,
            available_at=now,
            created_at=now,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO jobs
                    (job_id, type, payload, status, attempts, max_attempts,
                     available_at, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?, '', ?, ?)
                """,
                (
                    job.job_id,
                    job.type,
                    _json(job.payload),
                    job.status.value,
                    job.max_attempts,
                    job.available_at,
                    now,
                    now,
                ),
            )
        return job

    def get(self, job_id: str) -> Job | None:
        row = self.scope.fetchone("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
        return self._job(row) if row else None

    def list(self, limit: int = 100) -> list[Job]:
        rows = self.scope.fetchall(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [self._job(row) for row in rows]

    def claim(self, worker_id: str, lease_seconds: int = 60) -> JobLease | None:
        now = iso_now()
        with self.scope.transaction() as connection:
            expired = connection.execute(
                "SELECT job_id FROM job_leases WHERE expires_at <= ?",
                (now,),
            ).fetchall()
            for lease in expired:
                connection.execute("DELETE FROM job_leases WHERE job_id = ?", (lease["job_id"],))
                connection.execute(
                    """
                    UPDATE jobs
                    SET status = 'failed', available_at = ?, error = 'worker lease expired',
                        updated_at = ?
                    WHERE job_id = ? AND status = 'running'
                    """,
                    (now, now, lease["job_id"]),
                )
            row = connection.execute(
                """
                SELECT * FROM jobs
                WHERE status IN ('queued', 'failed')
                  AND available_at <= ?
                  AND attempts < max_attempts
                ORDER BY created_at
                LIMIT 1
                """,
                (now,),
            ).fetchone()
            if row is None:
                return None
            job_id = row["job_id"]
            connection.execute(
                "UPDATE jobs SET status = 'running', updated_at = ? WHERE job_id = ?",
                (now, job_id),
            )
            connection.execute("DELETE FROM job_leases WHERE job_id = ?", (job_id,))
            connection.execute(
                "INSERT INTO job_leases (job_id, worker_id, expires_at) VALUES (?, ?, ?)",
                (job_id, worker_id, iso_after(lease_seconds)),
            )
            return JobLease(
                job_id=job_id,
                worker_id=worker_id,
                expires_at=iso_after(lease_seconds),
            )

    def complete(self, job_id: str, worker_id: str) -> bool:
        with self.scope.transaction() as connection:
            lease = connection.execute(
                "SELECT 1 FROM job_leases WHERE job_id = ? AND worker_id = ?",
                (job_id, worker_id),
            ).fetchone()
            if lease is None:
                return False
            connection.execute(
                "UPDATE jobs SET status = 'succeeded', error = '', updated_at = ? WHERE job_id = ?",
                (iso_now(), job_id),
            )
            connection.execute("DELETE FROM job_leases WHERE job_id = ?", (job_id,))
            return True

    def fail(self, job_id: str, worker_id: str, error: str) -> bool:
        with self.scope.transaction() as connection:
            lease = connection.execute(
                "SELECT 1 FROM job_leases WHERE job_id = ? AND worker_id = ?",
                (job_id, worker_id),
            ).fetchone()
            if lease is None:
                return False
            row = connection.execute(
                "SELECT attempts, max_attempts FROM jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            attempts = int(row["attempts"]) + 1
            status = (
                JobStatus.DEAD_LETTER.value
                if attempts >= int(row["max_attempts"])
                else JobStatus.FAILED.value
            )
            connection.execute(
                """
                UPDATE jobs
                SET status = ?, attempts = ?, error = ?, available_at = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (status, attempts, error, iso_after(5), iso_now(), job_id),
            )
            connection.execute("DELETE FROM job_leases WHERE job_id = ?", (job_id,))
            return True

    def cancel(self, job_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE jobs SET status = 'cancelled', updated_at = ? "
                "WHERE job_id = ? AND status IN ('queued', 'failed')",
                (iso_now(), job_id),
            )
            return cursor.rowcount == 1

    def count_by_status(self) -> dict[str, int]:
        rows = self.scope.fetchall(
            "SELECT status, COUNT(*) AS count FROM jobs GROUP BY status"
        )
        return {row["status"]: int(row["count"]) for row in rows}

    def purge_old(self, days: int, statuses: tuple[str, ...] = ("succeeded", "cancelled")) -> int:
        placeholders = ", ".join("?" for _ in statuses)
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                f"DELETE FROM jobs WHERE status IN ({placeholders}) "
                "AND datetime(updated_at) < datetime('now', ?)",
                (*statuses, f"-{int(days)} days"),
            )
            return cursor.rowcount

    def heartbeat(self, worker_id: str) -> None:
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO worker_heartbeats (worker_id, started_at, last_seen_at)
                VALUES (?, ?, ?)
                ON CONFLICT (worker_id) DO UPDATE SET
                    last_seen_at = excluded.last_seen_at
                """,
                (worker_id, now, now),
            )

    def retire_worker(self, worker_id: str) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                "DELETE FROM worker_heartbeats WHERE worker_id = ?",
                (worker_id,),
            )

    def worker_health(
        self,
        worker_id: str = "",
        stale_after_seconds: int = 60,
    ) -> WorkerHealth:
        counts = self.count_by_status()
        cutoff = iso_after(-max(1, stale_after_seconds))
        if worker_id:
            heartbeat = self.scope.fetchone(
                "SELECT started_at, last_seen_at FROM worker_heartbeats "
                "WHERE worker_id = ?",
                (worker_id,),
            )
            lease = self.scope.fetchone(
                "SELECT COUNT(*) AS count, MAX(expires_at) AS last_expires "
                "FROM job_leases WHERE worker_id = ?",
                (worker_id,),
            )
            last_seen = str(heartbeat["last_seen_at"] or "") if heartbeat else ""
            return WorkerHealth(
                worker_id=worker_id,
                active_workers=[worker_id] if last_seen >= cutoff else [],
                active=bool(last_seen and last_seen >= cutoff),
                leases=int(lease["count"]) if lease else 0,
                running=counts.get("running", 0),
                queued=counts.get("queued", 0),
                failed=counts.get("failed", 0),
                dead_letter=counts.get("dead_letter", 0),
                last_lease_at=str(lease["last_expires"] or "") if lease else "",
                last_seen_at=last_seen,
            )
        heartbeats = self.scope.fetchall(
            "SELECT worker_id, last_seen_at FROM worker_heartbeats "
            "WHERE last_seen_at >= ? ORDER BY last_seen_at DESC",
            (cutoff,),
        )
        lease = self.scope.fetchone(
            "SELECT COUNT(*) AS count, MAX(expires_at) AS last_expires FROM job_leases"
        )
        active_workers = [str(row["worker_id"]) for row in heartbeats]
        last_seen_at = (
            str(heartbeats[0]["last_seen_at"] or "") if heartbeats else ""
        )
        return WorkerHealth(
            worker_id=active_workers[0] if active_workers else "",
            active_workers=active_workers,
            active=bool(active_workers),
            leases=int(lease["count"]) if lease else 0,
            running=counts.get("running", 0),
            queued=counts.get("queued", 0),
            failed=counts.get("failed", 0),
            dead_letter=counts.get("dead_letter", 0),
            last_lease_at=str(lease["last_expires"] or "") if lease else "",
            last_seen_at=last_seen_at,
        )

    @staticmethod
    def _job(row) -> Job:
        return Job(
            job_id=row["job_id"],
            type=row["type"],
            payload=_load(row["payload"]),
            status=JobStatus(row["status"]),
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            available_at=row["available_at"],
            error=row["error"],
            created_at=row["created_at"],
        )


class OutboxStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def enqueue(self, event_type: str, payload: dict, event_id: str | None = None) -> str:
        event_id = event_id or str(uuid.uuid4())
        now = iso_now()
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO outbox_events
                    (event_id, event_type, payload, status, attempts,
                     available_at, error, created_at, updated_at)
                VALUES (?, ?, ?, 'pending', 0, ?, '', ?, ?)
                """,
                (event_id, event_type, _json(payload), now, now, now),
            )
        return event_id

    def pending(self, limit: int = 100) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM outbox_events WHERE status = 'pending' "
            "AND available_at <= ? ORDER BY created_at LIMIT ?",
            (iso_now(), max(1, min(int(limit), 200))),
        )
        return [dict(row) for row in rows]

    def mark_published(self, event_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE outbox_events SET status = 'published', updated_at = ? WHERE event_id = ?",
                (iso_now(), event_id),
            )
            return cursor.rowcount == 1

    def mark_failed(self, event_id: str, error: str) -> bool:
        with self.scope.transaction() as connection:
            row = connection.execute(
                "SELECT attempts FROM outbox_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                return False
            attempts = int(row["attempts"]) + 1
            status = "failed" if attempts >= 5 else "pending"
            connection.execute(
                """
                UPDATE outbox_events
                SET status = ?, attempts = ?, error = ?, available_at = ?, updated_at = ?
                WHERE event_id = ?
                """,
                (status, attempts, error, iso_after(5), iso_now(), event_id),
            )
            return True

    def count_by_status(self) -> dict[str, int]:
        rows = self.scope.fetchall(
            "SELECT status, COUNT(*) AS count FROM outbox_events GROUP BY status"
        )
        return {row["status"]: int(row["count"]) for row in rows}

    def list_events(self, limit: int = 100) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM outbox_events ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [dict(row) for row in rows]

    def purge_old(self, days: int) -> int:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM outbox_events WHERE status = 'published' "
                "AND datetime(updated_at) < datetime('now', ?)",
                (f"-{int(days)} days",),
            )
            return cursor.rowcount


class AlertStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(self, severity: str, component: str, message: str) -> Alert:
        alert = Alert(
            alert_id=str(uuid.uuid4()),
            severity=severity,
            component=component,
            message=message,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO alerts
                    (alert_id, severity, component, message, acknowledged, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (alert.alert_id, alert.severity, alert.component, alert.message, iso_now()),
            )
        return alert

    def list(self, limit: int = 100) -> list[Alert]:
        rows = self.scope.fetchall(
            "SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [
            Alert(
                alert_id=row["alert_id"],
                severity=row["severity"],
                component=row["component"],
                message=row["message"],
                acknowledged=bool(row["acknowledged"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    def find_open(self, component: str, message: str) -> Alert | None:
        row = self.scope.fetchone(
            "SELECT * FROM alerts WHERE component = ? AND message = ? "
            "AND acknowledged = 0 ORDER BY created_at DESC LIMIT 1",
            (component, message),
        )
        if row is None:
            return None
        return Alert(
            alert_id=row["alert_id"],
            severity=row["severity"],
            component=row["component"],
            message=row["message"],
            acknowledged=bool(row["acknowledged"]),
            created_at=row["created_at"],
        )

    def acknowledge(self, alert_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "UPDATE alerts SET acknowledged = 1 WHERE alert_id = ?",
                (alert_id,),
            )
            return cursor.rowcount == 1


class BackupStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(database, registry, MODULE, TABLES)

    def create(
        self,
        path: str,
        size_bytes: int,
        encrypted: bool = False,
    ) -> BackupRecord:
        record = BackupRecord(
            backup_id=str(uuid.uuid4()),
            path=path,
            size_bytes=size_bytes,
            created_at=iso_now(),
            encrypted=encrypted,
        )
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO backup_records
                    (backup_id, path, size_bytes, encrypted, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record.backup_id,
                    record.path,
                    record.size_bytes,
                    int(encrypted),
                    record.created_at,
                ),
            )
        return record

    def get(self, backup_id: str) -> BackupRecord | None:
        row = self.scope.fetchone(
            "SELECT * FROM backup_records WHERE backup_id = ?",
            (backup_id,),
        )
        return self._record(row) if row else None

    def list(self, limit: int = 100) -> list[BackupRecord]:
        rows = self.scope.fetchall(
            "SELECT * FROM backup_records ORDER BY created_at DESC LIMIT ?",
            (max(1, min(int(limit), 200)),),
        )
        return [self._record(row) for row in rows]

    def delete(self, backup_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM backup_records WHERE backup_id = ?",
                (backup_id,),
            )
            return cursor.rowcount == 1

    @staticmethod
    def _record(row) -> BackupRecord:
        return BackupRecord(
            backup_id=row["backup_id"],
            path=row["path"],
            created_at=row["created_at"],
            size_bytes=int(row["size_bytes"]),
            encrypted=bool(row["encrypted"]) if "encrypted" in row.keys() else False,
        )
