"""Job, outbox, backup and alert HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from vira_server.api.dependencies import current_user_dependency
from vira_server.core.contracts import ForbiddenError, NotFoundError, ValidationError
from vira_server.identity.contracts import UserPrincipal
from vira_server.identity.service import IdentityService
from vira_server.operations.contracts import (
    Alert,
    BackupRecord,
    BrokerStatus,
    Job,
    JobCreateRequest,
    MaintenanceResult,
    WorkerHealth,
)
from vira_server.operations.maintenance import MaintenanceService
from vira_server.operations.service import AlertService, BackupService, JobService, OutboxService
from vira_server.operations.store import OutboxStore


def build_operations_router(
    identity: IdentityService,
    jobs: JobService,
    outbox: OutboxService,
    outbox_store: OutboxStore,
    backups: BackupService,
    alerts: AlertService,
    maintenance: MaintenanceService,
    broker,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    current_user = current_user_dependency(identity)

    def admin(user: UserPrincipal) -> None:
        if not user.is_admin:
            raise ForbiddenError("administrator role required")

    @router.post("/jobs", response_model=Job)
    def enqueue_job(
        body: JobCreateRequest,
        user: UserPrincipal = Depends(current_user),
    ) -> Job:
        admin(user)
        return jobs.enqueue(body.type, body.payload, body.max_attempts)

    @router.get("/jobs", response_model=list[Job])
    def list_jobs(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Job]:
        admin(user)
        return jobs.list(limit)

    @router.get("/jobs/{job_id}", response_model=Job)
    def get_job(
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> Job:
        admin(user)
        job = jobs.get(job_id)
        if job is None:
            raise NotFoundError("job not found")
        return job

    @router.post("/jobs/{job_id}/cancel")
    def cancel_job(
        job_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        admin(user)
        return {"cancelled": jobs.cancel(job_id)}

    @router.get("/operations/alerts", response_model=list[Alert])
    def list_alerts(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[Alert]:
        admin(user)
        return alerts.list(limit)

    @router.get("/operations/worker/health", response_model=WorkerHealth)
    def worker_health(
        worker_id: str = Query(default=""),
        user: UserPrincipal = Depends(current_user),
    ) -> WorkerHealth:
        admin(user)
        return jobs.store.worker_health(worker_id)

    @router.get("/operations/broker", response_model=BrokerStatus)
    def broker_status(user: UserPrincipal = Depends(current_user)) -> BrokerStatus:
        admin(user)
        return broker.status()

    @router.get("/operations/outbox")
    def list_outbox(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[dict]:
        admin(user)
        return outbox_store.list_events(limit)

    @router.post("/operations/maintenance/{name}", response_model=MaintenanceResult)
    def run_maintenance(
        name: str,
        user: UserPrincipal = Depends(current_user),
    ) -> MaintenanceResult:
        admin(user)
        handlers = {
            "retention": maintenance.retention,
            "rollup": maintenance.rollup,
            "reindex": maintenance.reindex,
            "backup": maintenance.backup,
        }
        handler = handlers.get(name)
        if handler is None:
            raise NotFoundError("unknown maintenance job")
        return handler()

    @router.post("/operations/alerts/{alert_id}/ack")
    def acknowledge_alert(
        alert_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        admin(user)
        return {"acknowledged": alerts.acknowledge(alert_id)}

    @router.post("/operations/alerts/collect", response_model=list[Alert])
    def collect_alerts(user: UserPrincipal = Depends(current_user)) -> list[Alert]:
        admin(user)
        return alerts.collect()

    @router.post("/operations/outbox/publish")
    async def publish_outbox(
        request: Request,
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        admin(user)
        body: bytes = await request.body()
        if body:
            raise ValidationError(
                "outbox publish does not accept a request body"
            )
        return {"published": await outbox.publish_pending(limit)}

    @router.post("/operations/backups", response_model=BackupRecord)
    def create_backup(user: UserPrincipal = Depends(current_user)) -> BackupRecord:
        admin(user)
        return backups.create()

    @router.get("/operations/backups", response_model=list[BackupRecord])
    def list_backups(
        limit: int = Query(default=100, ge=1, le=200),
        user: UserPrincipal = Depends(current_user),
    ) -> list[BackupRecord]:
        admin(user)
        return backups.list(limit)

    @router.post("/operations/backups/{backup_id}/restore")
    def restore_backup(
        backup_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        admin(user)
        return {"restored": backups.restore(backup_id)}

    @router.post("/operations/backups/{backup_id}/restore-live")
    def restore_live(
        backup_id: str,
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, bool]:
        admin(user)
        return {"restored": backups.restore_running(backup_id)}

    @router.post("/operations/backups/prune")
    def prune_backups(
        keep: int = Query(default=7, ge=1, le=100),
        user: UserPrincipal = Depends(current_user),
    ) -> dict[str, int]:
        admin(user)
        return {"removed": backups.prune(keep)}

    return router
