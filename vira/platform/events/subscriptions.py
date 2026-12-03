"""Copy-on-write subscriptions with per-subscriber bounded queues."""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from vira.platform.events.contracts import Event

Callback = Callable[[Event], Awaitable[None]]
DropPolicy = str  # drop_new | drop_oldest | block


@dataclass
class Subscriber:
    id: str
    event_type: Optional[str]
    callback: Callback
    component_id: str
    queue: asyncio.Queue
    drop_policy: str = "drop_new"
    task: Optional[asyncio.Task] = None
    dropped: int = 0
    delivered: int = 0
    errors: int = 0


@dataclass(frozen=True)
class SubscriptionSnapshot:
    epoch: int
    by_type: Dict[str, Tuple[Subscriber, ...]]
    wildcard: Tuple[Subscriber, ...]


class SubscriptionTable:
    """Mutable table; snapshots are immutable and swapped atomically."""

    def __init__(self) -> None:
        self._by_type: Dict[str, List[Subscriber]] = {}
        self._wildcard: List[Subscriber] = []
        self._by_id: Dict[str, Subscriber] = {}
        self._epoch = 0

    @property
    def epoch(self) -> int:
        return self._epoch

    def add(self, event_type: Optional[str], callback: Callback, *,
            component_id: str = "", queue_size: int = 256,
            drop_policy: str = "drop_new") -> Subscriber:
        if drop_policy not in {"drop_new", "drop_oldest", "block"}:
            raise ValueError(f"unknown drop policy: {drop_policy}")
        subscriber = Subscriber(
            id=str(uuid.uuid4()),
            event_type=event_type,
            callback=callback,
            component_id=component_id,
            queue=asyncio.Queue(maxsize=max(1, int(queue_size))),
            drop_policy=drop_policy,
        )
        self._by_id[subscriber.id] = subscriber
        if event_type is None:
            self._wildcard.append(subscriber)
        else:
            self._by_type.setdefault(event_type, []).append(subscriber)
        self._epoch += 1
        return subscriber

    def remove(self, subscriber_id: str) -> Optional[Subscriber]:
        subscriber = self._by_id.pop(subscriber_id, None)
        if subscriber is None:
            return None
        if subscriber.event_type is None:
            self._wildcard = [item for item in self._wildcard
                              if item.id != subscriber_id]
        else:
            items = [item for item in self._by_type.get(subscriber.event_type, [])
                     if item.id != subscriber_id]
            if items:
                self._by_type[subscriber.event_type] = items
            else:
                self._by_type.pop(subscriber.event_type, None)
        self._epoch += 1
        return subscriber

    def get(self, subscriber_id: str) -> Optional[Subscriber]:
        return self._by_id.get(subscriber_id)

    def subscribers(self) -> List[Subscriber]:
        return list(self._by_id.values())

    def snapshot(self) -> SubscriptionSnapshot:
        return SubscriptionSnapshot(
            epoch=self._epoch,
            by_type={name: tuple(items) for name, items in self._by_type.items()},
            wildcard=tuple(self._wildcard),
        )
