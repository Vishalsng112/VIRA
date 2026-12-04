"""Phase 6: epoch-scoped agents, O(1) routing and drain semantics."""
import asyncio
import unittest

from vira.agent.base_agent import BaseAgent
from vira.agent.plane import AgentPlane, AgentScheduler
from vira.platform.events import ContractRegistry, Event, EventBus, EventContract
from vira.platform.kernel.lifecycle import State
from vira.platform.kernel.policy import AllowAllEventAuthorizer
from vira.platform.kernel.supervisor import ComponentSupervisor


class RecordingAgent(BaseAgent):
    def __init__(self, agent_id="worker", name="worker", version="1.0.0",
                 events=("test.event",), reentrant=False, gate=None):
        super().__init__(
            name, version=version, agent_id=agent_id,
            subscribed_events=list(events))
        self.reentrant = reentrant
        self.runs = []
        self.can_checks = 0
        self.started = False
        self.stopped = False
        self.started_event = asyncio.Event()
        self.gate = gate

    async def execute(self, request):
        self.runs.append((self.version, request.input))
        self.started_event.set()
        if self.gate is not None:
            await self.gate.wait()
        return {"response": self.version}

    async def can_handle(self, event):
        self.can_checks += 1
        return await super().can_handle(event)

    async def on_start(self):
        self.started = True

    async def on_stop(self):
        self.stopped = True


class AgentPlaneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.contracts = ContractRegistry()
        for event_type in ("test.event", "other.event"):
            self.contracts.register(EventContract(event_type))
        self.bus = EventBus(
            contracts=self.contracts, queue_size=256,
            authorizer=AllowAllEventAuthorizer())
        await self.bus.start()
        self.supervisor = ComponentSupervisor()
        self.plane = AgentPlane(self.supervisor, self.bus)
        await self.plane.start()

    async def asyncTearDown(self):
        await self.plane.stop()
        await self.bus.stop()

    async def _publish(self, event_type="test.event", data=None):
        await self.bus.publish(Event(event_type, data or {"message": "hello"}))
        await self.bus.drain()

    async def test_router_uses_event_index_not_registry_scan(self):
        others = [
            RecordingAgent(f"other-{index}", name=f"other{index}",
                           events=("other.event",))
            for index in range(100)
        ]
        for agent in others:
            await self.plane.add_agent(agent)
        target = RecordingAgent("target", name="target")
        await self.plane.add_agent(target)

        snapshot = self.plane.directory.snapshot
        self.assertEqual(len(snapshot.for_event("test.event")), 1)
        self.assertEqual(snapshot.for_event("test.event")[0].agent_id, "target")

        await self._publish("test.event")
        await self.plane.drain()

        self.assertEqual(target.runs, [("1.0.0", {"message": "hello"})])
        self.assertTrue(all(agent.can_checks == 0 for agent in others))
        self.assertTrue(all(agent.runs == [] for agent in others))

    async def test_wildcard_agent_receives_multiple_types(self):
        agent = RecordingAgent(
            "wild", name="wild", events=("*",))
        await self.plane.add_agent(agent)
        self.assertEqual(len(self.plane.directory.snapshot.wildcard), 1)

        await self._publish("test.event")
        await self._publish("other.event")
        await self.plane.drain()
        self.assertEqual(len(agent.runs), 2)

    async def test_update_drains_old_runs_and_routes_new_work_to_new_version(self):
        gate = asyncio.Event()
        first = RecordingAgent("worker", version="1.0.0", gate=gate)
        await self.plane.add_agent(first)
        old_epoch = self.plane.directory.get("worker").epoch

        await self._publish("test.event", {"message": "first"})
        await asyncio.wait_for(first.started_event.wait(), timeout=2)
        # Accepted while v1 is busy: this must be retargeted to v2 on update.
        await self._publish("test.event", {"message": "queued"})

        second = RecordingAgent("worker", version="2.0.0")
        component = await self.plane.update_agent("worker", second)
        self.assertEqual(component.manifest.version, "2.0.0")
        record = self.plane.directory.get("worker")
        self.assertEqual(record.version, "2.0.0")
        self.assertGreater(record.epoch, old_epoch)
        self.assertEqual(
            self.supervisor.registry.manifest(component.manifest.id).version,
            "2.0.0")

        await self._publish("test.event", {"message": "after update"})
        gate.set()
        drained = await self.plane.drain(timeout=3)
        self.assertTrue(drained)

        self.assertEqual(first.runs, [("1.0.0", {"message": "first"})])
        self.assertEqual(second.runs, [
            ("2.0.0", {"message": "queued"}),
            ("2.0.0", {"message": "after update"}),
        ])
        self.assertTrue(first.stopped)
        self.assertFalse(second.stopped)

    async def test_removal_hides_agent_then_drains_in_flight_run(self):
        gate = asyncio.Event()
        agent = RecordingAgent("worker", gate=gate)
        await self.plane.add_agent(agent)
        await self._publish("test.event", {"message": "in flight"})
        await asyncio.wait_for(agent.started_event.wait(), timeout=2)

        removal = asyncio.create_task(self.plane.remove_agent("worker"))
        for _ in range(100):
            if self.plane.directory.get("worker") is None:
                break
            await asyncio.sleep(0.01)
        self.assertIsNone(self.plane.directory.get("worker"))

        await self._publish("test.event", {"message": "after removal"})
        self.assertEqual(len(agent.runs), 1)

        gate.set()
        self.assertTrue(await asyncio.wait_for(removal, timeout=3))
        self.assertTrue(agent.stopped)
        self.assertEqual(self.plane.records(), [])
        self.assertEqual(self.plane.scheduler.pending(), 0)
        self.assertIsNone(
            self.supervisor.registry.manifest(component_id(agent)))
        self.assertNotIn(component_id(agent), self.supervisor.states())

    async def test_removal_drops_queued_work_but_finishes_in_flight(self):
        gate = asyncio.Event()
        agent = RecordingAgent("worker", gate=gate)
        await self.plane.add_agent(agent)

        for index in range(3):
            await self._publish("test.event", {"message": index})
        await asyncio.wait_for(agent.started_event.wait(), timeout=2)
        self.assertEqual(self.plane.scheduler.pending("worker"), 3)

        removal = asyncio.create_task(self.plane.remove_agent("worker"))
        for _ in range(100):
            if self.plane.directory.get("worker") is None:
                break
            await asyncio.sleep(0.01)
        gate.set()
        self.assertTrue(await asyncio.wait_for(removal, timeout=3))

        self.assertEqual(len(agent.runs), 1)
        self.assertGreaterEqual(
            self.plane.scheduler.metrics()["dropped"]["worker"], 2)

    async def test_restart_and_live_add(self):
        agent = RecordingAgent("worker")
        await self.plane.add_agent(agent)
        await self._publish("test.event", {"message": "one"})
        await self.plane.drain()
        self.assertEqual(len(agent.runs), 1)

        await self.plane.restart_agent("worker")
        self.assertEqual(self.supervisor.state(component_id(agent)),
                         State.running)
        await self._publish("test.event", {"message": "two"})
        await self.plane.drain()
        self.assertEqual(len(agent.runs), 2)

    async def test_health_and_scheduler_metrics(self):
        agent = RecordingAgent("worker")
        await self.plane.add_agent(agent)
        await self._publish("test.event")
        await self.plane.drain()

        health = self.plane.health()
        self.assertEqual(health["status"], "healthy")
        self.assertEqual(health["agents"]["worker"]["version"], "1.0.0")
        self.assertEqual(health["scheduler"]["completed"], 1)
        self.assertGreaterEqual(health["directory_epoch"], 1)

    async def test_reentrant_agents_run_concurrently(self):
        gate = asyncio.Event()
        agent = RecordingAgent("worker", reentrant=True, gate=gate)
        await self.plane.add_agent(agent)

        await self._publish("test.event", {"message": "a"})
        await self._publish("test.event", {"message": "b"})
        for _ in range(100):
            if len(agent.runs) == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(len(agent.runs), 2)
        gate.set()
        self.assertTrue(await self.plane.drain(timeout=3))


def component_id(agent):
    from vira.agent.plane import component_id_for_agent
    return component_id_for_agent(agent.agent_id)


if __name__ == "__main__":
    unittest.main()
