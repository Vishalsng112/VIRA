"""Scaling broker abstraction over durable jobs."""

from __future__ import annotations

from vira_server.operations.contracts import BrokerStatus, Job, JobLease
from vira_server.operations.service import JobService


class DatabaseBroker:
    backend = "database"

    def __init__(self, jobs: JobService) -> None:
        self.jobs = jobs

    def publish(self, job_type: str, payload: dict, max_attempts: int = 5) -> Job:
        return self.jobs.enqueue(job_type, payload, max_attempts)

    def claim(self, worker_id: str) -> JobLease | None:
        return self.jobs.store.claim(worker_id)

    def complete(self, job_id: str, worker_id: str) -> bool:
        return self.jobs.store.complete(job_id, worker_id)

    def fail(self, job_id: str, worker_id: str, error: str) -> bool:
        return self.jobs.store.fail(job_id, worker_id, error)

    def status(self) -> BrokerStatus:
        counts = self.jobs.store.count_by_status()
        return BrokerStatus(
            backend=self.backend,
            queued=counts.get("queued", 0),
            running=counts.get("running", 0),
            failed=counts.get("failed", 0),
            dead_letter=counts.get("dead_letter", 0),
        )


def build_broker(settings, jobs: JobService) -> DatabaseBroker:
    return DatabaseBroker(jobs)
