"""Retention, rollup, reindex and backup maintenance handlers."""

from __future__ import annotations

from vira_server.operations.contracts import MaintenanceResult
from vira_server.operations.service import AlertService, BackupService, JobService
from vira_server.operations.store import AlertStore, JobStore, OutboxStore
from vira_server.platform.clock import iso_now
from vira_server.platform.settings import ServerSettings


class MaintenanceService:
    def __init__(
        self,
        jobs: JobStore,
        outbox: OutboxStore,
        backups: BackupService,
        alerts: AlertService,
        knowledge,
        devices,
        identity,
        settings: ServerSettings,
    ) -> None:
        self.jobs = jobs
        self.outbox = outbox
        self.backups = backups
        self.alerts = alerts
        self.knowledge = knowledge
        self.devices = devices
        self.identity = identity
        self.settings = settings

    def retention(self) -> MaintenanceResult:
        days = self.settings.job_retention_days
        affected = self.jobs.purge_old(days)
        affected += self.outbox.purge_old(days)
        return MaintenanceResult(
            job="retention",
            affected=affected,
            detail=f"removed records older than {days} days",
        )

    def rollup(self) -> MaintenanceResult:
        day = iso_now()[:10]
        affected = 0
        for user in self.identity.list_users(limit=1000):
            for device in self.devices.list_devices(user.user_id):
                try:
                    self.devices.refresh_insight(user.user_id, device.device_id, day)
                    affected += 1
                except Exception:
                    continue
        return MaintenanceResult(
            job="device.rollup",
            affected=affected,
            detail=f"refreshed insights for {day}",
        )

    def reindex(self) -> MaintenanceResult:
        result = self.knowledge.reindex_all(is_admin=True)
        affected = sum(int(value) for value in result.values())
        return MaintenanceResult(
            job="knowledge.reindex",
            affected=affected,
            detail="knowledge, memory and document embeddings rebuilt",
        )

    def backup(self) -> MaintenanceResult:
        record = self.backups.create()
        removed = self.backups.prune(self.settings.backup_retention_count)
        return MaintenanceResult(
            job="backup.create",
            affected=1 + removed,
            detail=f"created {record.backup_id}",
        )

    def register(self, jobs: JobService) -> None:
        async def retention(payload: dict) -> None:
            self.retention()

        async def rollup(payload: dict) -> None:
            self.rollup()

        async def reindex(payload: dict) -> None:
            self.reindex()

        async def backup(payload: dict) -> None:
            self.backup()

        jobs.register("maintenance.retention", retention)
        jobs.register("device.rollup", rollup)
        jobs.register("knowledge.reindex", reindex)
        jobs.register("backup.create", backup)
