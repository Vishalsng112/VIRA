"""Jobs, outbox, backup and alert application services."""

from __future__ import annotations

import base64
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

from vira_server.core.contracts import Event, UnavailableError
from vira_server.integrations.contracts import NotificationCreateRequest
from vira_server.operations.contracts import Alert, BackupRecord, Job, JobLease
from vira_server.operations.store import (
    AlertStore,
    BackupStore,
    JobStore,
    OutboxStore,
)
from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.events import EventBus
from vira_server.platform.settings import ServerSettings
from vira_server.security.secrets import SecretBox

JobHandler = Callable[[dict], Awaitable[None]]


class JobService:
    def __init__(self, store: JobStore) -> None:
        self.store = store
        self.handlers: dict[str, JobHandler] = {}

    def register(self, job_type: str, handler: JobHandler) -> None:
        self.handlers[job_type] = handler

    def enqueue(self, job_type: str, payload: dict, max_attempts: int = 5) -> Job:
        return self.store.enqueue(job_type, payload, max_attempts)

    def get(self, job_id: str) -> Job | None:
        return self.store.get(job_id)

    def list(self, limit: int = 100) -> list[Job]:
        return self.store.list(limit)

    def cancel(self, job_id: str) -> bool:
        return self.store.cancel(job_id)

    async def run_once(self, worker_id: str) -> bool:
        lease = self.store.claim(worker_id)
        if lease is None:
            return False
        job = self.store.get(lease.job_id)
        if job is None:
            return False
        handler = self.handlers.get(job.type)
        if handler is None:
            self.store.fail(lease.job_id, worker_id, f"no handler for {job.type}")
            return True
        try:
            await handler(job.payload)
        except Exception as exc:
            self.store.fail(lease.job_id, worker_id, str(exc))
        else:
            self.store.complete(lease.job_id, worker_id)
        return True


class OutboxService:
    def __init__(self, store: OutboxStore, events: EventBus) -> None:
        self.store = store
        self.events = events

    def enqueue(self, event_type: str, payload: dict, event_id: str | None = None) -> str:
        return self.store.enqueue(event_type, payload, event_id)

    async def publish_pending(self, limit: int = 100) -> int:
        published = 0
        for row in self.store.pending(limit):
            event = Event(
                event_id=row["event_id"],
                type=row["event_type"],
                occurred_at=row["created_at"],
                payload=json_load(row["payload"]),
            )
            result = await self.events.publish(event)
            if result.failed:
                self.store.mark_failed(row["event_id"], "subscriber failure")
            else:
                self.store.mark_published(row["event_id"])
                published += 1
        return published


class BackupService:
    def __init__(self, store: BackupStore, settings: ServerSettings) -> None:
        self.store = store
        self.settings = settings
        self.key_path = settings.data_dir / "backup.key"
        self.box = SecretBox(self._encryption_key())

    def _encryption_key(self) -> str:
        configured = self.settings.backup_encryption_key.strip()
        if configured:
            return configured
        try:
            existing = self.key_path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            existing = ""
        if existing:
            return existing
        generated = secrets.token_urlsafe(48)
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(
                self.key_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
        except FileExistsError:
            return self.key_path.read_text(encoding="utf-8").strip()
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(generated)
        os.chmod(self.key_path, 0o600)
        return generated

    def _source(self) -> Path:
        database = Database.from_settings(self.settings)
        path = database.sqlite_path()
        if path is None:
            raise UnavailableError(
                "in-app backups support SQLite only; use pg_dump/pg_restore "
                "for PostgreSQL",
                details={"backend": "postgresql"},
            )
        return path

    def _backup_dir(self) -> Path:
        path = self.settings.data_dir / "backups"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def create(self) -> BackupRecord:
        source = self._source()
        if not source.exists():
            raise FileNotFoundError(str(source))
        stem = f"vira-{iso_now().replace(':', '').replace('+', 'Z')}"
        plain = self._backup_dir() / f"{stem}.sqlite3"
        with sqlite3.connect(source) as src, sqlite3.connect(plain) as dst:
            src.backup(dst)
        if self.box is not None:
            encoded = base64.b64encode(plain.read_bytes()).decode("ascii")
            target = self._backup_dir() / f"{stem}.sqlite3.enc"
            target.write_text(self.box.encrypt(encoded), encoding="utf-8")
            plain.unlink(missing_ok=True)
            return self.store.create(str(target), target.stat().st_size, encrypted=True)
        return self.store.create(str(plain), plain.stat().st_size)

    def list(self, limit: int = 100) -> list[BackupRecord]:
        return self.store.list(limit)

    def restore(self, backup_id: str) -> bool:
        record = self.store.get(backup_id)
        if record is None or not Path(record.path).exists():
            return False
        source = Path(record.path)
        if record.encrypted and self.box is not None:
            encoded = self.box.decrypt(source.read_text(encoding="utf-8"))
            temp = source.with_suffix(".restore")
            temp.write_bytes(base64.b64decode(encoded))
            source = temp
        target = self._source()
        target.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
            src.backup(dst)
        if record.encrypted:
            source.unlink(missing_ok=True)
        self.store.create(record.path, record.size_bytes, encrypted=record.encrypted)
        return True

    def restore_running(self, backup_id: str) -> bool:
        self.create()
        return self.restore(backup_id)

    def prune(self, keep: int) -> int:
        records = self.store.list(limit=1000)
        removed = 0
        for record in records[max(1, keep):]:
            Path(record.path).unlink(missing_ok=True)
            if self.store.delete(record.backup_id):
                removed += 1
        return removed

    def last_backup_age_hours(self) -> float | None:
        records = self.store.list(limit=1)
        if not records:
            return None
        try:
            created = datetime.fromisoformat(records[0].created_at)
        except ValueError:
            return None
        return (datetime.now(timezone.utc) - created).total_seconds() / 3600


class AlertService:
    def __init__(
        self,
        jobs: JobStore,
        outbox: OutboxStore,
        alerts: AlertStore,
        settings: ServerSettings | None = None,
        backups: BackupService | None = None,
        notifications=None,
        identity=None,
        metrics=None,
    ) -> None:
        self.jobs = jobs
        self.outbox = outbox
        self.alerts = alerts
        self.settings = settings or ServerSettings()
        self.backups = backups
        self.notifications = notifications
        self.identity = identity
        self.metrics = metrics

    def collect(self) -> list[Alert]:
        created: list[Alert] = []
        job_counts = self.jobs.count_by_status()
        if job_counts.get("dead_letter", 0) >= self.settings.alert_dead_letter_threshold:
            created.extend(self._raise(
                "warning",
                "jobs",
                f"{job_counts['dead_letter']} job(s) are in dead-letter state",
            ))
        outbox_counts = self.outbox.count_by_status()
        if outbox_counts.get("failed", 0) >= self.settings.alert_failed_outbox_threshold:
            created.extend(self._raise(
                "warning",
                "outbox",
                f"{outbox_counts['failed']} outbox event(s) failed",
            ))
        if self.backups is not None:
            age = self.backups.last_backup_age_hours()
            if age is None or age > self.settings.alert_backup_age_hours:
                detail = "no backups" if age is None else f"last backup {age:.1f}h ago"
                created.extend(self._raise("warning", "backups", detail))
        if self.metrics is not None:
            gauges = self.metrics.snapshot()["gauges"]
            latency = gauges.get("knowledge.search.last_latency_ms", 0.0)
            if latency > self.settings.alert_knowledge_latency_ms:
                created.extend(self._raise(
                    "warning", "knowledge.latency",
                    f"knowledge search latency is {latency:.1f}ms",
                ))
            recall = gauges.get("knowledge.eval.recall_at_k")
            if recall is not None and recall < self.settings.alert_knowledge_min_recall:
                created.extend(self._raise(
                    "warning", "knowledge.recall",
                    f"knowledge recall@k is {recall:.2f}",
                ))
            fpr = gauges.get("knowledge.eval.false_positive_rate")
            if fpr is not None and fpr > self.settings.alert_knowledge_max_fpr:
                created.extend(self._raise(
                    "warning", "knowledge.precision",
                    f"knowledge false-positive rate is {fpr:.2f}",
                ))
            stale = int(gauges.get("knowledge.embeddings.stale", 0))
            if stale >= self.settings.alert_knowledge_stale_vectors:
                created.extend(self._raise(
                    "warning", "knowledge.embeddings",
                    f"{stale} stale knowledge vectors",
                ))
            orphans = int(gauges.get("knowledge.embeddings.orphans", 0))
            if orphans >= self.settings.alert_knowledge_orphan_vectors:
                created.extend(self._raise(
                    "warning", "knowledge.embeddings",
                    f"{orphans} orphan knowledge vectors",
                ))
        return created

    def list(self, limit: int = 100) -> list[Alert]:
        return self.alerts.list(limit)

    def acknowledge(self, alert_id: str) -> bool:
        return self.alerts.acknowledge(alert_id)

    def _raise(self, severity: str, component: str, message: str) -> list[Alert]:
        if self.alerts.find_open(component, message) is not None:
            return []
        alert = self.alerts.create(severity, component, message)
        if self.notifications is not None and self.identity is not None:
            for user in self.identity.list_users(limit=100):
                if "admin" not in getattr(user, "role", ""):
                    continue
                self.notifications.create(
                    user.user_id,
                    NotificationCreateRequest(title="VIRA alert", body=message),
                )
        return [alert]


def json_load(value: str) -> dict:
    import json

    try:
        loaded = json.loads(value or "{}")
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}
