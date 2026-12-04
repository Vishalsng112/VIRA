"""Async scheduler for delayed and periodic platform work."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Awaitable, Callable

from vira_server.platform.clock import iso_now
from vira_server.platform.database import Database
from vira_server.platform.ownership import OwnershipRegistry
from vira_server.platform.repository import RepositoryScope

JobHandler = Callable[[str, dict], Awaitable[None]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_run_at(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class SchedulerStore:
    def __init__(self, database: Database, registry: OwnershipRegistry) -> None:
        self.scope = RepositoryScope(
            database,
            registry,
            "platform",
            ("scheduler_jobs",),
        )

    def add(self, job_id: str, run_at: str, payload: dict) -> None:
        with self.scope.transaction() as connection:
            connection.execute(
                """
                INSERT INTO scheduler_jobs
                    (job_id, run_at, payload, status, created_at, updated_at)
                VALUES (?, ?, ?, 'pending', ?, ?)
                """,
                (job_id, run_at, json.dumps(payload, default=str), iso_now(), iso_now()),
            )

    def remove(self, job_id: str) -> bool:
        with self.scope.transaction() as connection:
            cursor = connection.execute(
                "DELETE FROM scheduler_jobs WHERE job_id = ?",
                (job_id,),
            )
            return cursor.rowcount == 1

    def pending(self) -> list[dict]:
        rows = self.scope.fetchall(
            "SELECT * FROM scheduler_jobs WHERE status = 'pending' ORDER BY run_at"
        )
        return [dict(row) for row in rows]


class AsyncScheduler:
    def __init__(self, handler: JobHandler | None = None, store: SchedulerStore | None = None) -> None:
        self.handler = handler
        self.store = store
        self._tasks: dict[str, asyncio.Task] = {}

    def schedule(
        self,
        job_id: str,
        run_at: str,
        payload: dict,
        handler: JobHandler | None = None,
    ) -> None:
        if job_id in self._tasks:
            raise ValueError(f"job {job_id!r} is already scheduled")
        selected = handler or self.handler
        if selected is None:
            raise ValueError("no scheduler handler configured")
        if self.store is not None:
            self.store.add(job_id, run_at, payload)
        self._start_task(job_id, run_at, payload, selected)

    def _start_task(
        self,
        job_id: str,
        run_at: str,
        payload: dict,
        handler: JobHandler,
    ) -> None:
        delay = max(0.0, (_parse_run_at(run_at) - _utc_now()).total_seconds())
        self._tasks[job_id] = asyncio.create_task(
            self._run(job_id, delay, payload, handler)
        )

    async def _run(
        self,
        job_id: str,
        delay: float,
        payload: dict,
        handler: JobHandler,
    ) -> None:
        try:
            await asyncio.sleep(delay)
            await handler(job_id, payload)
        finally:
            self._tasks.pop(job_id, None)
            if self.store is not None:
                self.store.remove(job_id)

    def cancel(self, job_id: str) -> bool:
        task = self._tasks.pop(job_id, None)
        if task is None:
            return False
        task.cancel()
        if self.store is not None:
            self.store.remove(job_id)
        return True

    def pending(self) -> tuple[str, ...]:
        return tuple(self._tasks)

    async def restore(self) -> None:
        if self.store is None:
            return
        for row in self.store.pending():
            try:
                payload = json.loads(row["payload"])
            except json.JSONDecodeError:
                payload = {}
            handler = self.handler
            if handler is None:
                raise ValueError("no scheduler handler configured")
            self._start_task(row["job_id"], row["run_at"], payload, handler)

    def close(self) -> None:
        for task in self._tasks.values():
            task.cancel()
        self._tasks.clear()
