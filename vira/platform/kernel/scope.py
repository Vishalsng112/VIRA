"""Cancellation trees and per-component task quotas."""
from __future__ import annotations

import asyncio
import uuid
from typing import Coroutine, List, Optional, Set


class ScopeCancelled(RuntimeError):
    def __init__(self, name: str) -> None:
        super().__init__(f"scope {name!r} is cancelled")


class QuotaExceeded(RuntimeError):
    def __init__(self, name: str, limit: int) -> None:
        super().__init__(f"scope {name!r} exceeded task quota {limit}")
        self.scope = name
        self.limit = limit


class CancellationScope:
    """A parent/child cancellation tree with an optional task quota.

    Components receive one scope. Cancelling a component scope cancels its
    children and every task spawned through it, so stop/removal cannot leak
    background work.
    """

    def __init__(self, name: str, *, parent: Optional["CancellationScope"] = None,
                 max_tasks: int = 0) -> None:
        self.name = name or str(uuid.uuid4())
        self.parent = parent
        self.max_tasks = max(0, int(max_tasks))
        self._children: Set[CancellationScope] = set()
        self._tasks: Set[asyncio.Task] = set()
        self._cancelled = False
        if parent is not None:
            parent._children.add(self)

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    @property
    def task_count(self) -> int:
        return len(self._tasks)

    @property
    def children(self) -> List["CancellationScope"]:
        return list(self._children)

    def child(self, name: str = "", *, max_tasks: int = 0) -> "CancellationScope":
        if self._cancelled:
            raise ScopeCancelled(self.name)
        return CancellationScope(
            name or f"{self.name}.child", parent=self, max_tasks=max_tasks)

    def spawn(self, coro: Coroutine, *, name: str = "") -> asyncio.Task:
        if self._cancelled:
            coro.close()
            raise ScopeCancelled(self.name)
        if self.max_tasks and len(self._tasks) >= self.max_tasks:
            coro.close()
            raise QuotaExceeded(self.name, self.max_tasks)
        task = asyncio.create_task(coro, name=name or f"{self.name}.task")
        self._tasks.add(task)
        task.add_done_callback(self._done)
        return task

    def _done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled():
            try:
                task.exception()
            except Exception:
                pass

    async def cancel(self, timeout: float = 5.0) -> None:
        if not self._cancelled:
            self._cancelled = True
        children = list(self._children)
        for child in children:
            await child.cancel(timeout=timeout)
            self._children.discard(child)
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            done, pending = await asyncio.wait(
                tasks, timeout=max(0.0, float(timeout)))
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.wait(
                    pending, timeout=max(0.0, float(timeout)))
        self._tasks.clear()
        if self.parent is not None:
            self.parent._children.discard(self)
