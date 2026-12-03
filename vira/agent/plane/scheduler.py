"""Epoch-scoped agent scheduling with bounded queues and drain support."""
from __future__ import annotations

import asyncio
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from loguru import logger

from vira.agent.plane.directory import AgentRecord


@dataclass
class AgentRun:
    run_id: str
    agent_id: str
    epoch: int
    record: AgentRecord
    event: Any
    started_at: float = field(default_factory=time.time)
    task: Optional[asyncio.Task] = None


class AgentScheduler:
    """Run agent work by epoch.

    * re-entrant agents run each event concurrently;
    * other agents run one task at a time and queue the rest;
    * queued work is retargeted to a new agent version on update;
    * in-flight runs keep the record (and epoch) they started with.
    """

    def __init__(self, max_concurrent: int = 10,
                 max_queue_per_agent: int = 1000,
                 mailbox=None) -> None:
        self._max_concurrent = max(1, int(max_concurrent))
        self._max_queue = max(1, int(max_queue_per_agent))
        self._mailbox = mailbox
        self._semaphore = asyncio.Semaphore(self._max_concurrent)
        self._queues: Dict[str, Deque[Tuple[AgentRecord, Any]]] = {}
        self._workers: Dict[str, asyncio.Task] = {}
        self._runs: Dict[str, AgentRun] = {}
        self._scheduled: Set[str] = set()
        self._direct_tasks: Dict[str, Set[asyncio.Task]] = {}
        self._reentrant_tasks: Dict[str, Set[asyncio.Task]] = {}
        self._dropped: Dict[str, int] = {}
        self._completed = 0
        self._failed = 0

    # ------------------------------------------------------------- submit
    def submit(self, record: AgentRecord, event: Any) -> str:
        run_id = str(uuid.uuid4())
        if record.reentrant:
            self._scheduled.add(run_id)
            task = asyncio.create_task(self._run(record, event, run_id))
            self._reentrant_tasks.setdefault(record.agent_id, set()).add(task)
            task.add_done_callback(
                lambda done, agent_id=record.agent_id, rid=run_id:
                self._forget_reentrant(agent_id, rid, done))
            return run_id
        queue = self._queues.setdefault(record.agent_id, deque())
        if len(queue) >= self._max_queue:
            queue.popleft()
            self._dropped[record.agent_id] = (
                self._dropped.get(record.agent_id, 0) + 1)
            logger.warning(
                "agent {} queue full; dropped oldest event (total {})",
                record.agent_id, self._dropped[record.agent_id])
        queue.append((record, event))
        worker = self._workers.get(record.agent_id)
        if worker is None or worker.done():
            self._workers[record.agent_id] = asyncio.create_task(
                self._serial_worker(record.agent_id))
        return run_id

    @property
    def _running_tasks(self) -> Dict[str, Set[asyncio.Task]]:
        return {key: set(value) for key, value in self._direct_tasks.items()}

    @property
    def _running(self) -> list:
        return list(self._runs.values())

    def _forget_reentrant(self, agent_id: str, run_id: str,
                          task: asyncio.Task) -> None:
        self._scheduled.discard(run_id)
        tasks = self._reentrant_tasks.get(agent_id)
        if tasks is not None:
            tasks.discard(task)
            if not tasks:
                self._reentrant_tasks.pop(agent_id, None)

    def _track_direct(self, agent_id: str, task: asyncio.Task) -> None:
        self._direct_tasks.setdefault(agent_id, set()).add(task)

    def _untrack_direct(self, agent_id: str, task: asyncio.Task) -> None:
        tasks = self._direct_tasks.get(agent_id)
        if tasks is not None:
            tasks.discard(task)
            if not tasks:
                self._direct_tasks.pop(agent_id, None)

    @property
    def _pending(self) -> list:
        return [item for queue in self._queues.values() for item in queue]

    def retarget(self, agent_id: str, record: AgentRecord) -> None:
        """Point queued work at the new version; in-flight runs are unchanged."""
        queue = self._queues.get(agent_id)
        if not queue:
            return
        events = [event for _, event in queue]
        queue.clear()
        queue.extend((record, event) for event in events)

    def drop_queued(self, agent_id: str) -> int:
        queue = self._queues.get(agent_id)
        if not queue:
            return 0
        count = len(queue)
        queue.clear()
        self._dropped[agent_id] = (
            self._dropped.get(agent_id, 0) + count)
        return count

    async def _serial_worker(self, agent_id: str) -> None:
        queue = self._queues.setdefault(agent_id, deque())
        try:
            while queue:
                record, event = queue.popleft()
                await self._run(record, event, str(uuid.uuid4()))
        finally:
            if self._workers.get(agent_id) is asyncio.current_task():
                self._workers.pop(agent_id, None)

    async def _run(self, record: AgentRecord, event: Any, run_id: str) -> None:
        self._scheduled.discard(run_id)
        run = AgentRun(
            run_id=run_id, agent_id=record.agent_id, epoch=record.epoch,
            record=record, event=event, task=asyncio.current_task())
        self._runs[run_id] = run
        try:
            await self._semaphore.acquire()
            message_id = getattr(event, "message_id", None)
            try:
                await record.agent.handle(event)
                self._completed += 1
                if self._mailbox is not None and message_id:
                    self._mailbox.ack(message_id, record.agent_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._failed += 1
                logger.error("agent {} run failed: {}", record.agent_id, exc)
                if self._mailbox is not None and message_id:
                    self._mailbox.fail(message_id, record.agent_id, str(exc))
            finally:
                self._semaphore.release()
        finally:
            self._runs.pop(run_id, None)

    # --------------------------------------------------------------- drain
    def pending(self, agent_id: Optional[str] = None,
                epoch: Optional[int] = None) -> int:
        total = 0
        for name, queue in self._queues.items():
            if agent_id is not None and name != agent_id:
                continue
            total += sum(
                1 for record, _ in queue
                if epoch is None or record.epoch == epoch)
        for run in self._runs.values():
            if agent_id is not None and run.agent_id != agent_id:
                continue
            if epoch is None or run.epoch == epoch:
                total += 1
        if agent_id is None:
            total += len(self._scheduled) + sum(
                len(tasks) for tasks in self._direct_tasks.values())
        else:
            total += len(self._direct_tasks.get(agent_id, ()))
        return total

    async def run_task(self, agent: Any, request: Any,
                       timeout: float = 60.0) -> Any:
        """Run a typed task with the same concurrency budget as event work."""
        agent_id = getattr(agent, "agent_id", str(id(agent)))
        await self._semaphore.acquire()
        task = asyncio.create_task(agent.run_task(request))
        self._track_direct(agent_id, task)
        try:
            return await asyncio.wait_for(task, timeout=timeout)
        finally:
            self._untrack_direct(agent_id, task)
            self._semaphore.release()

    async def run_agent(self, agent: Any, input_data: Any = None,
                        timeout: float = 60.0) -> Any:
        agent_id = getattr(agent, "agent_id", str(id(agent)))
        await self._semaphore.acquire()
        task = asyncio.create_task(agent.run(input_data=input_data))
        self._track_direct(agent_id, task)
        try:
            return await asyncio.wait_for(task, timeout=timeout)
        finally:
            self._untrack_direct(agent_id, task)
            self._semaphore.release()

    async def drain(self, agent_id: Optional[str] = None, *,
                    epoch: Optional[int] = None,
                    timeout: float = 5.0) -> bool:
        deadline = asyncio.get_running_loop().time() + max(0.0, timeout)
        while True:
            if self.pending(agent_id, epoch) == 0:
                worker = self._workers.get(agent_id) if agent_id else None
                if worker is None or worker.done():
                    return True
            if asyncio.get_running_loop().time() >= deadline:
                return False
            await asyncio.sleep(0.01)

    def cancel(self, agent_id: Optional[str] = None) -> None:
        if agent_id is None:
            for tasks in list(self._direct_tasks.values()):
                for task in tasks:
                    task.cancel()
            self._direct_tasks.clear()
            for tasks in list(self._reentrant_tasks.values()):
                for task in tasks:
                    task.cancel()
            self._reentrant_tasks.clear()
            self._scheduled.clear()
            for name in list(self._queues):
                self._queues[name].clear()
            for worker in list(self._workers.values()):
                worker.cancel()
            self._workers.clear()
            for run in list(self._runs.values()):
                if run.task is not None:
                    run.task.cancel()
            return
        self._queues.pop(agent_id, None)
        worker = self._workers.pop(agent_id, None)
        if worker is not None:
            worker.cancel()
        for task in self._direct_tasks.pop(agent_id, set()):
            task.cancel()
        for task in self._reentrant_tasks.pop(agent_id, set()):
            task.cancel()
        for run in list(self._runs.values()):
            if run.agent_id == agent_id and run.task is not None:
                run.task.cancel()

    def metrics(self) -> Dict[str, Any]:
        return {
            "queued": sum(len(queue) for queue in self._queues.values()),
            "running": len(self._runs) + len(self._scheduled),
            "completed": self._completed,
            "failed": self._failed,
            "dropped": dict(self._dropped),
            "epochs": {run.agent_id: run.epoch for run in self._runs.values()},
        }
