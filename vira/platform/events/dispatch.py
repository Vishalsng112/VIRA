"""Copy-on-write event dispatch with optional contract validation."""
from __future__ import annotations

import asyncio
from typing import Callable, Dict, Optional

from loguru import logger

from vira.security.policy import Decision, PolicyDecision

from vira.platform.events.contracts import ContractRegistry, Event
from vira.platform.events.subscriptions import (
    Callback,
    DropPolicy,
    Subscriber,
    SubscriptionSnapshot,
    SubscriptionTable,
)


class EventDenied(PermissionError):
    def __init__(self, reason: str, policy_id: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.policy_id = policy_id


class _DenyAll:
    def authorize_publish(self, event: Event) -> PolicyDecision:
        return PolicyDecision(Decision.deny, "event publishing is disabled",
                              "event/default-deny")

    def authorize_subscribe(self, event_type: str,
                            component_id: str) -> PolicyDecision:
        return PolicyDecision(Decision.deny, "event subscription is disabled",
                              "event/default-deny")


class EventDispatcher:
    def __init__(self, contracts: Optional[ContractRegistry] = None,
                 queue_size: int = 256,
                 drop_policy: DropPolicy = "drop_new",
                 authorizer=None) -> None:
        self._authorizer = authorizer or _DenyAll()
        self._denied = 0
        self._table = SubscriptionTable()
        self._snapshot: SubscriptionSnapshot = self._table.snapshot()
        self._contracts = contracts or ContractRegistry()
        self._queue_size = max(1, int(queue_size))
        self._capacity = self._queue_size
        self._drop_policy = drop_policy
        self._running = False
        self._tasks: Dict[str, asyncio.Task] = {}

    @property
    def epoch(self) -> int:
        return self._snapshot.epoch

    @property
    def subscriber_count(self) -> int:
        return len(self._table.subscribers())

    @property
    def max_queue_size(self) -> int:
        return self._capacity

    def pending_events(self) -> int:
        return sum(item.queue.qsize() for item in self._table.subscribers())

    @property
    def snapshot(self) -> SubscriptionSnapshot:
        return self._snapshot

    async def start(self) -> None:
        self._running = True
        for subscriber in self._table.subscribers():
            self._ensure_worker(subscriber)

    async def stop(self, timeout: float = 5.0) -> None:
        self._running = False
        await self.drain(timeout=timeout)
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()

    def subscribe(self, event_type: str, callback: Callback, *,
                  component_id: str = "", queue_size: Optional[int] = None,
                  drop_policy: Optional[DropPolicy] = None) -> str:
        decision = self._authorizer.authorize_subscribe(event_type, component_id)
        if decision.denied:
            self._denied += 1
            raise EventDenied(decision.reason, decision.policy_id)
        subscriber = self._table.add(
            event_type, callback, component_id=component_id,
            queue_size=queue_size or self._queue_size,
            drop_policy=drop_policy or self._drop_policy,
        )
        self._snapshot = self._table.snapshot()
        if self._running:
            self._ensure_worker(subscriber)
        return subscriber.id

    def subscribe_all(self, callback: Callback, *,
                      component_id: str = "", queue_size: Optional[int] = None,
                      drop_policy: Optional[DropPolicy] = None) -> str:
        decision = self._authorizer.authorize_subscribe("*", component_id)
        if decision.denied:
            self._denied += 1
            raise EventDenied(decision.reason, decision.policy_id)
        subscriber = self._table.add(
            None, callback, component_id=component_id,
            queue_size=queue_size or self._queue_size,
            drop_policy=drop_policy or self._drop_policy,
        )
        self._snapshot = self._table.snapshot()
        if self._running:
            self._ensure_worker(subscriber)
        return subscriber.id

    async def unsubscribe(self, subscriber_id: str, *,
                          drain: bool = True, timeout: float = 5.0) -> bool:
        subscriber = self._table.remove(subscriber_id)
        if subscriber is None:
            return False
        self._snapshot = self._table.snapshot()
        task = self._tasks.pop(subscriber.id, None)
        if drain and task is not None:
            try:
                await asyncio.wait_for(subscriber.queue.join(), timeout=timeout)
            except asyncio.TimeoutError:
                logger.warning("drain timed out for subscriber {}", subscriber.id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return True

    async def publish(self, event: Event) -> int:
        if not self._running:
            return 0
        decision = self._authorizer.authorize_publish(event)
        if decision.denied:
            self._denied += 1
            raise EventDenied(decision.reason, decision.policy_id)
        self._contracts.validate(event)
        snapshot = self._snapshot
        event.epoch = snapshot.epoch
        targets = (
            snapshot.by_type.get(event.type, ())
            + snapshot.wildcard
        )
        delivered = 0
        for subscriber in targets:
            if await self._enqueue(subscriber, event):
                delivered += 1
        return delivered

    async def _enqueue(self, subscriber: Subscriber, event: Event) -> bool:
        queue = subscriber.queue
        if not queue.full():
            queue.put_nowait(event)
            return True
        policy = subscriber.drop_policy
        if policy == "drop_oldest":
            try:
                queue.get_nowait()
                queue.task_done()
                subscriber.dropped += 1
            except asyncio.QueueEmpty:
                pass
            try:
                queue.put_nowait(event)
                return True
            except asyncio.QueueFull:
                subscriber.dropped += 1
                return False
        if policy == "block":
            await queue.put(event)
            return True
        subscriber.dropped += 1
        return False

    def _ensure_worker(self, subscriber: Subscriber) -> None:
        if subscriber.task is not None and not subscriber.task.done():
            return
        subscriber.task = asyncio.create_task(self._worker(subscriber))
        self._tasks[subscriber.id] = subscriber.task

    async def _worker(self, subscriber: Subscriber) -> None:
        while True:
            try:
                event = await subscriber.queue.get()
            except asyncio.CancelledError:
                return
            try:
                await subscriber.callback(event)
                subscriber.delivered += 1
            except asyncio.CancelledError:
                subscriber.queue.task_done()
                return
            except Exception as exc:
                subscriber.errors += 1
                logger.error("subscriber {} failed: {}", subscriber.id, exc)
            finally:
                try:
                    subscriber.queue.task_done()
                except ValueError:
                    pass

    async def drain(self, timeout: float = 5.0) -> None:
        pending = [item.queue.join() for item in self._table.subscribers()]
        if not pending:
            return
        try:
            await asyncio.wait_for(asyncio.gather(*pending), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning("event plane drain timed out")

    def metrics(self) -> Dict[str, Dict[str, int]]:
        result = {
            item.id: {
                "queued": item.queue.qsize(),
                "delivered": item.delivered,
                "dropped": item.dropped,
                "errors": item.errors,
            }
            for item in self._table.subscribers()
        }
        result["__global__"] = {"denied": self._denied}
        return result
