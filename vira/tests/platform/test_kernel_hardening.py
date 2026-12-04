"""Phase 8 hardening: cancellation trees, quotas and failure injection."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from vira.agent.base_agent import BaseAgent
from vira.agent.plane import AgentPlane, AgentRecord, AgentScheduler
from vira.core.component import Health
from vira.platform.kernel.controller import KernelController
from vira.platform.events import ContractRegistry, Event, EventBus, EventContract
from vira.core.component_manifest import Manifest
from vira.platform.kernel.policy import AllowAllEventAuthorizer
from vira.platform.kernel.scope import CancellationScope, QuotaExceeded
from vira.platform.kernel.state import DesiredComponent, DesiredState, DesiredStateStore, OperationJournal
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.tests.platform.test_kernel_supervisor import Dummy


class ScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_cascades_to_children_and_tasks(self):
        root = CancellationScope("root")
        child = root.child("child")
        grandchild = child.child("grandchild")
        started = asyncio.Event()
        cancelled = []

        async def forever(scope_name):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(scope_name)

        tasks = [
            root.spawn(forever("root")),
            child.spawn(forever("child")),
            grandchild.spawn(forever("grandchild")),
        ]
        for _ in range(50):
            if len(cancelled) == 3:
                break
            await asyncio.sleep(0.01)
        self.assertTrue(started.is_set())
        await root.cancel(timeout=1)
        self.assertTrue(root.cancelled)
        self.assertTrue(all(task.done() for task in tasks))
        self.assertEqual(sorted(cancelled), ["child", "grandchild", "root"])

    async def test_task_quota_rejects_excess_work(self):
        scope = CancellationScope("quota", max_tasks=2)
        gate = asyncio.Event()

        async def wait():
            await gate.wait()

        first = scope.spawn(wait())
        second = scope.spawn(wait())
        with self.assertRaises(QuotaExceeded):
            scope.spawn(wait())
        self.assertEqual(scope.task_count, 2)
        gate.set()
        await asyncio.gather(first, second)
        await scope.cancel(timeout=1)


class SpawningComponent:
    def __init__(self, component_id="spawner", fail=False):
        self.manifest = Manifest(id=component_id, kind="module")
        self.fail = fail
        self.cancelled = False
        self.started = asyncio.Event()

    async def validate(self):
        return None

    async def start(self, ctx):
        self.task = ctx.scope.spawn(self._loop())
        await asyncio.sleep(0)

    async def _loop(self):
        self.started.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.cancelled = True

    async def drain(self, deadline_seconds):
        return None

    async def stop(self):
        return None

    def health(self):
        return Health.healthy()


class SupervisorHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_cancels_component_task_tree(self):
        supervisor = ComponentSupervisor()
        component = SpawningComponent()
        supervisor.register(component)
        await supervisor.start_all()
        await asyncio.wait_for(component.started.wait(), timeout=1)
        scope = supervisor.scope("spawner")
        self.assertIsNotNone(scope)
        self.assertEqual(scope.task_count, 1)
        await supervisor.stop_all(deadline_seconds=1)
        self.assertTrue(component.cancelled)
        self.assertIsNone(supervisor.scope("spawner"))

    async def test_failed_start_rollback_cancels_started_component_tasks(self):
        supervisor = ComponentSupervisor()
        first = SpawningComponent("first")
        second = SpawningComponent("second", fail=True)
        supervisor.register(first)

        async def broken_start(ctx):
            raise RuntimeError("boom")

        second.start = broken_start
        supervisor.register(second)
        with self.assertRaises(Exception):
            await supervisor.start_all()
        self.assertTrue(first.cancelled)
        self.assertIsNone(supervisor.scope("first"))

    async def test_scope_quota_is_enforced_per_component(self):
        supervisor = ComponentSupervisor(max_tasks_per_component=1)
        component = SpawningComponent()
        supervisor.register(component)
        await supervisor.start_all()
        scope = supervisor.scope("spawner")
        with self.assertRaises(QuotaExceeded):
            scope.spawn(asyncio.sleep(0))
        await supervisor.stop_all(deadline_seconds=1)


class EventBusHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_slow_subscriber_stop_is_bounded(self):
        bus = EventBus(
            contracts=ContractRegistry(require_contracts=False),
            queue_size=2,
            authorizer=AllowAllEventAuthorizer(),
        )
        await bus.start()
        started = asyncio.Event()
        gate = asyncio.Event()

        async def slow(event):
            started.set()
            await gate.wait()

        bus.subscribe("slow.event", slow)
        await bus.publish(Event("slow.event"))
        await asyncio.wait_for(started.wait(), timeout=1)
        loop = asyncio.get_running_loop()
        before = loop.time()
        await asyncio.wait_for(bus.stop(timeout=0.1), timeout=1)
        self.assertLess(loop.time() - before, 1.0)
        gate.set()

    async def test_full_queue_accounts_for_drops(self):
        bus = EventBus(
            contracts=ContractRegistry(require_contracts=False),
            queue_size=1,
            drop_policy="drop_new",
            authorizer=AllowAllEventAuthorizer(),
        )
        await bus.start()
        started = asyncio.Event()
        gate = asyncio.Event()

        async def slow(event):
            started.set()
            await gate.wait()

        subscriber = bus.subscribe("slow.event", slow)
        await bus.publish(Event("slow.event"))
        await asyncio.wait_for(started.wait(), timeout=1)
        for _ in range(4):
            await bus.publish(Event("slow.event"))
        metrics = bus.metrics()[subscriber]
        self.assertGreaterEqual(metrics["dropped"], 3)
        gate.set()
        await bus.stop(timeout=1)


class SchedulerHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_agent_queue_drops_oldest_and_drains(self):
        scheduler = AgentScheduler(max_queue_per_agent=2)

        class BlockingAgent:
            def __init__(self):
                self.runs = []
                self.started = asyncio.Event()
                self.gate = asyncio.Event()

            async def handle(self, event):
                self.runs.append(event.data)
                self.started.set()
                await self.gate.wait()

        agent = BlockingAgent()
        record = AgentRecord(
            agent_id="blocked", component_id="agent.blocked",
            name="blocked", version="1.0.0", agent=agent,
            manifest=Manifest(id="agent.blocked", kind="agent"),
            subscribed_events=("perf.event",))
        scheduler.submit(record, Event("perf.event", {"n": 0}))
        await asyncio.wait_for(agent.started.wait(), timeout=1)
        for index in range(1, 6):
            scheduler.submit(record, Event("perf.event", {"n": index}))
        self.assertGreaterEqual(scheduler.metrics()["dropped"].get("blocked", 0), 3)
        agent.gate.set()
        self.assertTrue(await scheduler.drain("blocked", timeout=2))
        self.assertEqual(len(agent.runs), 3)


class AgentUpdateHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.contracts = ContractRegistry()
        self.contracts.register(EventContract("perf.event"))
        self.bus = EventBus(
            contracts=self.contracts, queue_size=64,
            authorizer=AllowAllEventAuthorizer())
        await self.bus.start()
        self.plane = AgentPlane(ComponentSupervisor(), self.bus)
        await self.plane.start()

    async def asyncTearDown(self):
        await self.plane.stop()
        await self.bus.stop()

    async def test_update_then_remove_during_in_flight_run(self):
        class SlowAgent(BaseAgent):
            def __init__(self, agent_id, version):
                super().__init__("slow", version=version, agent_id=agent_id,
                                 subscribed_events=["perf.event"])
                self.runs = []
                self.started = asyncio.Event()
                self.gate = asyncio.Event()
                self.stopped = False

            async def execute(self, request):
                self.runs.append(self.version)
                self.started.set()
                await self.gate.wait()
                return "ok"

            async def on_stop(self):
                self.stopped = True

        first = SlowAgent("worker", "1.0.0")
        await self.plane.add_agent(first)
        await self.bus.publish(Event("perf.event"))
        await self.bus.drain()
        await asyncio.wait_for(first.started.wait(), timeout=1)

        second = SlowAgent("worker", "2.0.0")
        await self.plane.update_agent("worker", second)
        removal = asyncio.create_task(self.plane.remove_agent("worker"))
        for _ in range(100):
            if self.plane.directory.get("worker") is None:
                break
            await asyncio.sleep(0.01)
        first.gate.set()
        second.gate.set()
        self.assertTrue(await asyncio.wait_for(removal, timeout=2))
        self.assertTrue(first.stopped)
        self.assertTrue(second.stopped)
        self.assertEqual(self.plane.scheduler.pending(), 0)


class AuditHardeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_audit_review_and_interrupted_recovery(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        supervisor = ComponentSupervisor()
        supervisor.register(Dummy("a"))
        controller = KernelController(
            supervisor,
            store=DesiredStateStore(str(root / "desired.json")),
            journal=OperationJournal(str(root / "journal.json")),
        )
        desired = DesiredState.from_dict({
            "components": {"a": {"enabled": True}},
        })
        operation = await controller.apply(desired)
        review = controller.review(operation.id)
        self.assertTrue(review["can_rollback"])
        self.assertEqual(review["status"], "succeeded")
        self.assertEqual(controller.audit()[0]["id"], operation.id)

        await controller.rollback(operation.id)
        audit = controller.audit()
        statuses = {item["id"]: item["status"] for item in audit}
        self.assertEqual(statuses[operation.id], "rolled_back")

        running = controller.journal.create("apply", [], {}, {})
        running.status = "running"
        controller.journal.update(running)
        recovered = controller.recover_interrupted()
        self.assertIn(running.id, recovered)
        self.assertEqual(controller.review(running.id)["status"], "failed")


if __name__ == "__main__":
    unittest.main()
