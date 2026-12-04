"""Versioned, authorized event kernel primitives."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Awaitable, Callable

from vira_server.core.contracts import Authorization, Decision, Event
from vira_server.platform.contracts import EventAuthorizer, EventSubscription

EventHandler = Callable[[Event], Awaitable[None]]


class ContractError(ValueError):
    """An event contract or event payload is invalid."""


class EventSubscriptionDenied(PermissionError):
    """A component is not allowed to subscribe to an event type."""


class DuplicateSubscription(ValueError):
    """A component already subscribes to this event type."""


class PublishStatus(str, Enum):
    PUBLISHED = "published"
    PARTIAL = "partial"
    REJECTED = "rejected"


@dataclass(frozen=True)
class EventContract:
    event_type: str
    version: int = 1
    required_fields: tuple[str, ...] = ()
    description: str = ""

    def validate_definition(self) -> None:
        if "." not in self.event_type:
            raise ContractError(f"event type must be qualified: {self.event_type!r}")
        if self.version < 1:
            raise ContractError("event version must be positive")


class ContractRegistry:
    def __init__(self, require_contracts: bool = True) -> None:
        self.require_contracts = require_contracts
        self._contracts: dict[str, dict[int, EventContract]] = {}

    def register(self, contract: EventContract) -> None:
        contract.validate_definition()
        versions = self._contracts.setdefault(contract.event_type, {})
        if contract.version in versions:
            raise ContractError(
                f"{contract.event_type} v{contract.version} is already registered"
            )
        versions[contract.version] = contract

    def supports(self, event_type: str, version: int) -> bool:
        return version in self._contracts.get(event_type, {})

    def validate(self, event: Event) -> None:
        versions = self._contracts.get(event.type)
        if versions is None:
            if self.require_contracts:
                raise ContractError(f"no contract registered for {event.type!r}")
            return
        contract = versions.get(event.schema_version)
        if contract is None:
            raise ContractError(
                f"{event.type} v{event.schema_version} is not registered"
            )
        missing = [name for name in contract.required_fields if name not in event.payload]
        if missing:
            raise ContractError(
                f"{event.type} v{event.schema_version} missing fields: {', '.join(missing)}"
            )


@dataclass(frozen=True)
class Subscriber:
    subscription: EventSubscription
    handler: EventHandler


@dataclass(frozen=True)
class PublishResult:
    status: PublishStatus
    delivered: int = 0
    failed: tuple[str, ...] = ()
    reason: str = ""
    authorization: Authorization | None = None


@dataclass
class EventAuditRecord:
    event_id: str
    event_type: str
    decision: str
    reason: str
    actor_user_id: int | None
    delivered: int = 0
    failed: tuple[str, ...] = ()


class EventAuditLog:
    def __init__(self) -> None:
        self._records: list[EventAuditRecord] = []

    def record(self, record: EventAuditRecord) -> None:
        self._records.append(record)

    def list(self) -> list[EventAuditRecord]:
        return list(self._records)


@dataclass
class EventMetrics:
    published: int = 0
    rejected: int = 0
    delivered: int = 0
    failed: int = 0
    subscriptions: int = 0
    last_lag_seconds: float | None = None


class EventBus:
    def __init__(
        self,
        contracts: ContractRegistry | None = None,
        authorizer: EventAuthorizer | None = None,
        audit: EventAuditLog | None = None,
        handler_timeout: float = 5.0,
    ) -> None:
        self.contracts = contracts or ContractRegistry(require_contracts=False)
        self.authorizer = authorizer
        self.audit = audit or EventAuditLog()
        self.handler_timeout = handler_timeout
        self._subscribers: dict[str, Subscriber] = {}
        self._sequence = 0
        self._metrics = EventMetrics()

    def subscribe(self, event_type: str, component_id: str, handler: EventHandler) -> EventSubscription:
        if self.authorizer is not None:
            decision = self.authorizer.authorize_subscribe(event_type, component_id)
            if decision.decision is not Decision.ALLOW:
                self.audit.record(EventAuditRecord(
                    event_id="",
                    event_type=event_type,
                    decision=decision.decision.value,
                    reason=decision.reason,
                    actor_user_id=None,
                ))
                raise EventSubscriptionDenied(decision.reason)
        for item in self._subscribers.values():
            if item.subscription.event_type == event_type and item.subscription.component_id == component_id:
                raise DuplicateSubscription(f"{component_id} already subscribes to {event_type}")
        self._sequence += 1
        subscription = EventSubscription(
            subscription_id=f"sub-{self._sequence}",
            event_type=event_type,
            component_id=component_id,
        )
        self._subscribers[subscription.subscription_id] = Subscriber(
            subscription=subscription,
            handler=handler,
        )
        self._metrics.subscriptions = len(self._subscribers)
        return subscription

    def unsubscribe(self, subscription_id: str) -> bool:
        removed = self._subscribers.pop(subscription_id, None) is not None
        self._metrics.subscriptions = len(self._subscribers)
        return removed

    def subscriber_count(self, event_type: str | None = None) -> int:
        if event_type is None:
            return len(self._subscribers)
        return sum(
            item.subscription.event_type in (event_type, "*")
            for item in self._subscribers.values()
        )

    async def publish(self, event: Event) -> PublishResult:
        try:
            self.contracts.validate(event)
        except ContractError as exc:
            self._metrics.rejected += 1
            self.audit.record(EventAuditRecord(
                event_id=event.event_id,
                event_type=event.type,
                decision="rejected",
                reason=str(exc),
                actor_user_id=event.actor_user_id,
            ))
            return PublishResult(PublishStatus.REJECTED, reason=str(exc))

        authorization = None
        if self.authorizer is not None:
            authorization = self.authorizer.authorize_publish(event)
            if authorization.decision is not Decision.ALLOW:
                self._metrics.rejected += 1
                self.audit.record(EventAuditRecord(
                    event_id=event.event_id,
                    event_type=event.type,
                    decision=authorization.decision.value,
                    reason=authorization.reason,
                    actor_user_id=event.actor_user_id,
                ))
                return PublishResult(
                    PublishStatus.REJECTED,
                    reason=authorization.reason,
                    authorization=authorization,
                )

        matching = [
            item
            for item in tuple(self._subscribers.values())
            if item.subscription.event_type in (event.type, "*")
        ]
        results = await asyncio.gather(
            *(asyncio.wait_for(item.handler(event), timeout=self.handler_timeout)
              for item in matching),
            return_exceptions=True,
        )
        failed = tuple(
            item.subscription.subscription_id
            for item, result in zip(matching, results, strict=True)
            if isinstance(result, BaseException)
        )
        delivered = len(matching) - len(failed)
        self._metrics.published += 1
        self._metrics.delivered += delivered
        self._metrics.failed += len(failed)
        self._metrics.last_lag_seconds = self._lag(event)
        status = PublishStatus.PARTIAL if failed else PublishStatus.PUBLISHED
        self.audit.record(EventAuditRecord(
            event_id=event.event_id,
            event_type=event.type,
            decision="published",
            reason="event delivered",
            actor_user_id=event.actor_user_id,
            delivered=delivered,
            failed=failed,
        ))
        return PublishResult(
            status,
            delivered=delivered,
            failed=failed,
            authorization=authorization,
        )

    def metrics(self) -> EventMetrics:
        return EventMetrics(
            published=self._metrics.published,
            rejected=self._metrics.rejected,
            delivered=self._metrics.delivered,
            failed=self._metrics.failed,
            subscriptions=self._metrics.subscriptions,
            last_lag_seconds=self._metrics.last_lag_seconds,
        )

    @staticmethod
    def _lag(event: Event) -> float | None:
        try:
            occurred = datetime.fromisoformat(event.occurred_at)
            if occurred.tzinfo is None:
                occurred = occurred.replace(tzinfo=timezone.utc)
            return max(0.0, time.time() - occurred.timestamp())
        except ValueError:
            return None
