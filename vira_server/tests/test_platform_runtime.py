"""Event bus, state, scheduler, health and platform runtime tests."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from vira_server.core.contracts import (
    Authorization,
    ComponentContext,
    Decision,
    Event,
    Health,
    HealthState,
    Manifest,
)
from vira_server.platform.database import Database
from vira_server.platform.events import (
    ContractRegistry,
    DuplicateSubscription,
    EventBus,
    EventContract,
    EventSubscriptionDenied,
    PublishStatus,
)
from vira_server.platform.health import HealthService
from vira_server.platform.lifecycle import ComponentSupervisor
from vira_server.platform.registry import ComponentRegistry, DuplicateComponent
from vira_server.platform.runtime import PlatformRuntime
from vira_server.platform.scheduler import AsyncScheduler
from vira_server.platform.settings import ServerSettings
from vira_server.platform.state import InMemoryStateStore


class FakeComponent:
    def __init__(self, component_id: str, state: HealthState = HealthState.HEALTHY) -> None:
        self.manifest = Manifest(id=component_id, kind="service")
        self._state = state
        self.started = False
        self.stopped = False

    async def start(self, context: ComponentContext) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def health(self) -> Health:
        return Health(state=self._state)


class AllowAuthorizer:
    def authorize_publish(self, event):
        return Authorization(decision=Decision.ALLOW, reason="allowed", rule_id="allow")

    def authorize_subscribe(self, event_type, component_id):
        return Authorization(decision=Decision.ALLOW, reason="allowed", rule_id="allow")


class DenyAuthorizer:
    def authorize_publish(self, event):
        return Authorization(decision=Decision.DENY, reason="denied", rule_id="deny")

    def authorize_subscribe(self, event_type, component_id):
        return Authorization(decision=Decision.DENY, reason="denied", rule_id="deny")


class EventBusTests(unittest.IsolatedAsyncioTestCase):
    async def test_publish_delivers_to_matching_and_wildcard(self):
        bus = EventBus()
        received: list[str] = []

        async def exact(event: Event) -> None:
            received.append(f"exact:{event.type}")

        async def wildcard(event: Event) -> None:
            received.append(f"all:{event.type}")

        bus.subscribe("device.event", "devices", exact)
        bus.subscribe("*", "platform", wildcard)
        result = await bus.publish(Event(event_id="e1", type="device.event", occurred_at="now"))
        self.assertEqual(result.delivered, 2)
        self.assertEqual(result.failed, ())
        self.assertEqual(received, ["exact:device.event", "all:device.event"])

    async def test_failed_subscriber_is_isolated(self):
        bus = EventBus()
        received: list[str] = []

        async def failing(event: Event) -> None:
            raise RuntimeError("subscriber failed")

        async def working(event: Event) -> None:
            received.append(event.event_id)

        failed = bus.subscribe("sample", "a", failing)
        bus.subscribe("sample", "b", working)
        result = await bus.publish(Event(event_id="e1", type="sample", occurred_at="now"))
        self.assertEqual(result.delivered, 1)
        self.assertEqual(result.failed, (failed.subscription_id,))
        self.assertEqual(received, ["e1"])

    async def test_contract_validation_rejects_unknown_event(self):
        bus = EventBus(contracts=ContractRegistry())
        result = await bus.publish(Event(
            event_id="e1", type="unknown.event", occurred_at="2026-12-04T00:00:00+00:00"
        ))
        self.assertEqual(result.status, PublishStatus.REJECTED)
        self.assertEqual(result.delivered, 0)
        self.assertEqual(bus.metrics().rejected, 1)

    async def test_contract_payload_validation(self):
        registry = ContractRegistry()
        registry.register(EventContract(
            event_type="device.event",
            version=1,
            required_fields=("device_id",),
        ))
        bus = EventBus(contracts=registry)
        result = await bus.publish(Event(
            event_id="e1", type="device.event", occurred_at="2026-12-04T00:00:00+00:00"
        ))
        self.assertEqual(result.status, PublishStatus.REJECTED)
        self.assertIn("missing fields", result.reason)

    async def test_unauthorized_publish_is_rejected(self):
        registry = ContractRegistry()
        registry.register(EventContract(event_type="device.event"))
        bus = EventBus(contracts=registry, authorizer=DenyAuthorizer())
        result = await bus.publish(Event(
            event_id="e1", type="device.event", occurred_at="2026-12-04T00:00:00+00:00"
        ))
        self.assertEqual(result.status, PublishStatus.REJECTED)
        self.assertEqual(result.reason, "denied")

    async def test_unauthorized_subscribe_is_rejected(self):
        bus = EventBus(authorizer=DenyAuthorizer())

        async def handler(event):
            return None

        with self.assertRaises(EventSubscriptionDenied):
            bus.subscribe("device.event", "devices", handler)

    async def test_duplicate_subscription_is_rejected(self):
        bus = EventBus(authorizer=AllowAuthorizer())

        async def handler(event):
            return None

        bus.subscribe("device.event", "devices", handler)
        with self.assertRaises(DuplicateSubscription):
            bus.subscribe("device.event", "devices", handler)

    async def test_slow_subscriber_times_out(self):
        registry = ContractRegistry()
        registry.register(EventContract(event_type="device.event"))
        bus = EventBus(
            contracts=registry,
            authorizer=AllowAuthorizer(),
            handler_timeout=0.01,
        )

        async def slow(event):
            await asyncio.sleep(0.1)

        bus.subscribe("device.event", "slow", slow)
        result = await bus.publish(Event(
            event_id="e1", type="device.event", occurred_at="2026-12-04T00:00:00+00:00"
        ))
        self.assertEqual(result.status, PublishStatus.PARTIAL)
        self.assertEqual(len(result.failed), 1)
        self.assertEqual(bus.metrics().failed, 1)

    async def test_audit_records_accept_and_reject(self):
        registry = ContractRegistry()
        registry.register(EventContract(event_type="device.event"))
        bus = EventBus(contracts=registry, authorizer=AllowAuthorizer())

        async def handler(event):
            return None

        bus.subscribe("device.event", "devices", handler)
        await bus.publish(Event(
            event_id="e1", type="device.event", occurred_at="2026-12-04T00:00:00+00:00"
        ))
        await bus.publish(Event(
            event_id="e2", type="missing.event", occurred_at="2026-12-04T00:00:00+00:00"
        ))
        records = bus.audit.list()
        self.assertEqual(records[0].decision, "published")
        self.assertEqual(records[1].decision, "rejected")

    async def test_unsubscribe(self):
        bus = EventBus()

        async def handler(event: Event) -> None:
            return None

        subscription = bus.subscribe("sample", "a", handler)
        self.assertTrue(bus.unsubscribe(subscription.subscription_id))
        self.assertFalse(bus.unsubscribe(subscription.subscription_id))
        self.assertEqual(bus.subscriber_count(), 0)


class StateStoreTests(unittest.TestCase):
    def test_state_operations(self):
        store = InMemoryStateStore({"initial": 1})
        self.assertEqual(store.get("initial"), 1)
        store.set("value", 2)
        self.assertEqual(store.get("value"), 2)
        self.assertEqual(store.snapshot(), {"initial": 1, "value": 2})
        self.assertTrue(store.delete("value"))
        self.assertFalse(store.delete("value"))


class SchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_schedule_runs_handler(self):
        completed = asyncio.Event()
        received: list[tuple[str, dict]] = []

        async def handler(job_id: str, payload: dict) -> None:
            received.append((job_id, payload))
            completed.set()

        scheduler = AsyncScheduler(handler)
        run_at = (datetime.now(timezone.utc) + timedelta(milliseconds=20)).isoformat()
        scheduler.schedule("job-1", run_at, {"value": 1})
        await asyncio.wait_for(completed.wait(), timeout=1)
        self.assertEqual(received, [("job-1", {"value": 1})])
        self.assertEqual(scheduler.pending(), ())

    async def test_cancel_and_duplicate(self):
        async def handler(job_id: str, payload: dict) -> None:
            return None

        scheduler = AsyncScheduler(handler)
        run_at = (datetime.now(timezone.utc) + timedelta(seconds=10)).isoformat()
        scheduler.schedule("job-1", run_at, {})
        with self.assertRaises(ValueError):
            scheduler.schedule("job-1", run_at, {})
        self.assertTrue(scheduler.cancel("job-1"))
        self.assertFalse(scheduler.cancel("job-1"))


class RegistryTests(unittest.TestCase):
    def test_duplicate_component_is_rejected(self):
        registry = ComponentRegistry()
        registry.register(FakeComponent("same"))
        with self.assertRaises(DuplicateComponent):
            registry.register(FakeComponent("same"))


class HealthTests(unittest.TestCase):
    def test_health_aggregates_components(self):
        supervisor = ComponentSupervisor()
        supervisor.register(FakeComponent("ok"))
        report = HealthService(supervisor).report()
        self.assertEqual(report.state, HealthState.HEALTHY)
        self.assertIn("ok", report.components)

    def test_degraded_component_degrades_report(self):
        supervisor = ComponentSupervisor()
        supervisor.register(FakeComponent("slow", HealthState.DEGRADED))
        report = HealthService(supervisor).report()
        self.assertEqual(report.state, HealthState.DEGRADED)


class PlatformRuntimeTests(unittest.TestCase):
    def test_runtime_exposes_platform_services(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = PlatformRuntime(ServerSettings(data_dir=Path(tmp)))
            self.assertTrue(runtime.database.health())
            self.assertIsNotNone(runtime.events)
            self.assertIsNotNone(runtime.scheduler)
            self.assertEqual(runtime.health().state, HealthState.HEALTHY)


if __name__ == "__main__":
    unittest.main()
