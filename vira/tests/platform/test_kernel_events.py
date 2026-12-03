"""Phase 2: contracts, epochs, bounded queues and copy-on-write dispatch."""
import asyncio
import unittest

from vira.platform.events import (
    ContractError,
    ContractRegistry,
    Event,
    EventBus,
    EventContract,
)
from vira.platform.kernel.policy import AllowAllEventAuthorizer


def contracts(*types):
    registry = ContractRegistry()
    for event_type in types:
        registry.register(EventContract(event_type))
    return registry


class ContractTests(unittest.TestCase):
    def test_register_and_validate(self):
        registry = contracts("test.event")
        event = Event("test.event", {"value": 1}, schema_version=1)
        registry.validate(event)
        self.assertTrue(registry.supports("test.event", 1))
        self.assertFalse(registry.supports("test.event", 2))

    def test_unknown_type_is_rejected(self):
        registry = contracts("test.event")
        with self.assertRaises(ContractError):
            registry.validate(Event("unknown.event"))

    def test_unknown_version_is_rejected(self):
        registry = contracts("test.event")
        with self.assertRaises(ContractError):
            registry.validate(Event("test.event", schema_version=2))

    def test_required_fields(self):
        registry = ContractRegistry()
        registry.register(EventContract("test.event", required_fields=("value",)))
        with self.assertRaises(ContractError):
            registry.validate(Event("test.event", {}))
        registry.validate(Event("test.event", {"value": 1}))

    def test_duplicate_contract_is_rejected(self):
        registry = contracts("test.event")
        with self.assertRaises(ContractError):
            registry.register(EventContract("test.event"))


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.registry = contracts("test.event", "other.event")
        self.bus = EventBus(
            contracts=self.registry, queue_size=8,
            authorizer=AllowAllEventAuthorizer())
        await self.bus.start()

    async def asyncTearDown(self):
        await self.bus.stop()

    async def test_delivery_and_fifo_order(self):
        seen = []

        async def handler(event):
            seen.append(event.data["n"])

        self.bus.subscribe("test.event", handler)
        for index in range(5):
            await self.bus.publish(Event("test.event", {"n": index}))
        await self.bus.drain()
        self.assertEqual(seen, [0, 1, 2, 3, 4])

    async def test_only_matching_subscribers_run(self):
        seen = []

        async def other(event):
            seen.append("other")

        async def match(event):
            seen.append("match")

        for _ in range(50):
            self.bus.subscribe("other.event", other)
        self.bus.subscribe("test.event", match)
        await self.bus.publish(Event("test.event"))
        await self.bus.drain()
        self.assertEqual(seen, ["match"])

    async def test_wildcard_receives_everything(self):
        seen = []

        async def wildcard(event):
            seen.append(event.type)

        self.bus.subscribe_all(wildcard)
        await self.bus.publish(Event("test.event"))
        await self.bus.publish(Event("other.event"))
        await self.bus.drain()
        self.assertEqual(seen, ["test.event", "other.event"])

    async def test_bounded_queue_drops_new(self):
        gate = asyncio.Event()
        started = asyncio.Event()

        async def slow(event):
            started.set()
            await gate.wait()

        subscriber = self.bus.subscribe(
            "test.event", slow, queue_size=1, drop_policy="drop_new")
        await self.bus.publish(Event("test.event", {"n": 1}))
        await started.wait()
        await self.bus.publish(Event("test.event", {"n": 2}))
        await self.bus.publish(Event("test.event", {"n": 3}))
        metrics = self.bus.metrics()[subscriber]
        self.assertGreaterEqual(metrics["dropped"], 1)
        gate.set()
        await self.bus.drain()

    async def test_drop_oldest_keeps_latest(self):
        gate = asyncio.Event()
        started = asyncio.Event()
        seen = []

        async def slow(event):
            started.set()
            await gate.wait()
            seen.append(event.data["n"])

        subscriber = self.bus.subscribe(
            "test.event", slow, queue_size=1, drop_policy="drop_oldest")
        await self.bus.publish(Event("test.event", {"n": 1}))
        await started.wait()
        await self.bus.publish(Event("test.event", {"n": 2}))
        await self.bus.publish(Event("test.event", {"n": 3}))
        gate.set()
        await self.bus.drain()
        self.assertEqual(seen, [1, 3])
        self.assertGreaterEqual(self.bus.metrics()[subscriber]["dropped"], 1)

    async def test_handler_error_is_isolated(self):
        seen = []

        async def broken(event):
            raise RuntimeError("bad handler")

        async def healthy(event):
            seen.append(event.data["n"])

        broken_id = self.bus.subscribe("test.event", broken)
        self.bus.subscribe("test.event", healthy)
        await self.bus.publish(Event("test.event", {"n": 1}))
        await self.bus.drain()
        self.assertEqual(seen, [1])
        self.assertEqual(self.bus.metrics()[broken_id]["errors"], 1)

    async def test_epoch_changes_on_subscription_mutation(self):
        first = self.bus.epoch
        subscriber = self.bus.subscribe("test.event", lambda event: asyncio.sleep(0))
        self.assertGreater(self.bus.epoch, first)
        event = Event("test.event")
        await self.bus.publish(event)
        self.assertEqual(event.epoch, self.bus.epoch)
        await self.bus.unsubscribe(subscriber)
        self.assertGreater(self.bus.epoch, event.epoch)

    async def test_unsubscribe_drains_then_stops_delivery(self):
        seen = []

        async def handler(event):
            await asyncio.sleep(0.02)
            seen.append(event.data["n"])

        subscriber = self.bus.subscribe("test.event", handler)
        await self.bus.publish(Event("test.event", {"n": 1}))
        await self.bus.unsubscribe(subscriber, drain=True)
        self.assertEqual(seen, [1])
        await self.bus.publish(Event("test.event", {"n": 2}))
        await self.bus.drain()
        self.assertEqual(seen, [1])

    async def test_stop_drains_queued_work(self):
        seen = []

        async def handler(event):
            await asyncio.sleep(0.01)
            seen.append(event.data["n"])

        self.bus.subscribe("test.event", handler)
        for index in range(3):
            await self.bus.publish(Event("test.event", {"n": index}))
        await self.bus.stop()
        self.assertEqual(seen, [0, 1, 2])


if __name__ == "__main__":
    unittest.main()
