"""Durable job service component."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from vira.core.component import ComponentContext
from vira.sdk import Capability, Manifest, ServiceComponent

from vira.operations.jobs import queue


class JobService(ServiceComponent):
    manifest = Manifest(
        id="service.jobs",
        kind="service",
        version="1.0.0",
        provides=(Capability("jobs", version=1, kind="port"),),
        permissions=("jobs.read", "jobs.write", "jobs.run"),
    )

    async def start(self, ctx: ComponentContext) -> None:
        await super().start(ctx)
        ctx.services.provide("jobs", self, owner=ctx.component_id)

    def enqueue(self, kind: str, payload: Optional[Dict[str, Any]] = None,
                **kwargs) -> Optional[str]:
        return queue.enqueue(kind, payload, **kwargs)

    def claim(self, worker_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        return queue.claim(worker_id, limit)

    def complete(self, job_id: str, worker_id: str) -> bool:
        return queue.complete(job_id, worker_id)

    def fail(self, job_id: str, worker_id: str, error: str) -> bool:
        return queue.fail(job_id, worker_id, error)

    def retry(self, job_id: str) -> bool:
        return queue.retry(job_id)

    def stats(self) -> Dict[str, int]:
        return queue.stats()

    def list_jobs(self, status: Optional[str] = None,
                  limit: int = 100) -> List[Dict[str, Any]]:
        return queue.list_jobs(status, limit)


def job_component() -> JobService:
    return JobService()
