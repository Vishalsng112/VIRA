"""Job, lease, backup and alert contracts."""

from __future__ import annotations

from enum import Enum
from typing import Any, Protocol, runtime_checkable

from vira_server.core.contracts import StrictModel


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    DEAD_LETTER = "dead_letter"


class Job(StrictModel):
    job_id: str
    type: str
    payload: dict[str, Any] = {}
    status: JobStatus = JobStatus.QUEUED
    attempts: int = 0
    max_attempts: int = 5
    available_at: str = ""
    error: str = ""
    created_at: str = ""


class JobLease(StrictModel):
    job_id: str
    worker_id: str
    expires_at: str


class JobCreateRequest(StrictModel):
    type: str
    payload: dict[str, Any] = {}
    max_attempts: int = 5


class BackupRecord(StrictModel):
    backup_id: str
    path: str
    created_at: str
    size_bytes: int = 0
    encrypted: bool = False


class Alert(StrictModel):
    alert_id: str
    severity: str
    component: str
    message: str
    acknowledged: bool = False
    created_at: str = ""


class WorkerHealth(StrictModel):
    worker_id: str = ""
    active_workers: list[str] = []
    active: bool = False
    leases: int = 0
    running: int = 0
    queued: int = 0
    failed: int = 0
    dead_letter: int = 0
    last_lease_at: str = ""
    last_seen_at: str = ""


class BrokerStatus(StrictModel):
    backend: str
    queued: int = 0
    running: int = 0
    failed: int = 0
    dead_letter: int = 0


class MaintenanceResult(StrictModel):
    job: str
    affected: int = 0
    detail: str = ""


@runtime_checkable
class JobService(Protocol):
    def enqueue(self, job: Job) -> Job: ...

    def claim(self, worker_id: str) -> JobLease | None: ...

    def complete(self, job_id: str, worker_id: str) -> None: ...

    def fail(self, job_id: str, worker_id: str, error: str) -> None: ...


@runtime_checkable
class BackupService(Protocol):
    def create(self) -> BackupRecord: ...

    def restore(self, backup_id: str) -> None: ...

    def list_backups(self) -> list[BackupRecord]: ...
