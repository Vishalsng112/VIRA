"""Phase 13: device, sensor, workflow and job service components."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from vira.agent_orchestration.workflow_component import WorkflowService
from vira.auth import auth, database
from vira.devices.component import device_component, ingestion_component
from vira.jobs.component import JobService
from vira.kernel.component import Health
from vira.kernel.integration import SensorComponent, sensor_manifest
from vira.kernel.supervisor import ComponentSupervisor
from vira.sdk import Capability, Manifest, ServiceComponent
from vira.sensors.base_sensor import BaseSensor


class FakeEngine:
    def __init__(self):
        self.created = []
        self.started = []
        self.cancelled = []

    async def create(self, workflow, user_id=None):
        self.created.append((workflow, user_id))
        return workflow

    async def start(self, workflow_id):
        self.started.append(workflow_id)
        return workflow_id

    async def resume(self, workflow_id, retry_failed=False):
        self.started.append(workflow_id)
        return workflow_id

    async def resume_all(self):
        return 0

    async def cancel(self, workflow_id):
        self.cancelled.append(workflow_id)
        return True


class RuntimeStub(ServiceComponent):
    manifest = Manifest(
        id="service.runtime_stub", kind="service",
        provides=(Capability("agent.runtime", version=1, kind="port"),),
    )

    async def start(self, ctx):
        await super().start(ctx)
        ctx.services.provide("agent.runtime", self, owner=ctx.component_id)


class FakeAgentService:
    def __init__(self, engine):
        self.workflow_engine = engine


class FakeSensor(BaseSensor):
    def __init__(self, publisher):
        super().__init__("fake")
        self.publisher = publisher
        self.published = []
        self.started = False
        self.stopped = False

    async def start(self):
        self.started = True
        self._running = True

    async def stop(self):
        self.stopped = True
        self._running = False

    async def read(self):
        return {"value": 1}

    async def publish_once(self):
        await self.publisher.publish_event("sensor.fake.state", {"value": 1})


class Publisher:
    def __init__(self):
        self.events = []

    async def publish(self, event):
        self.events.append((event.type, event.data))
        return 1

    async def publish_event(self, event_type, data=None):
        self.events.append((event_type, data))
        return 1


class DeviceServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_device_and_ingestion_components(self):
        supervisor = ComponentSupervisor()
        device = device_component()
        ingestion = ingestion_component()
        supervisor.register(device)
        supervisor.register(ingestion)
        await supervisor.start_all()
        self.assertIs(supervisor.capabilities.require("device"), device)
        self.assertIs(supervisor.capabilities.require("ingestion"), ingestion)
        self.assertTrue(hasattr(device, "authorize"))
        self.assertTrue(hasattr(ingestion, "ingest_local"))
        await supervisor.stop_all()
        self.assertFalse(supervisor.capabilities.has("device"))


class WorkflowServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_workflow_component_wraps_engine(self):
        engine = FakeEngine()
        supervisor = ComponentSupervisor()
        supervisor.register(RuntimeStub())
        workflow = WorkflowService(FakeAgentService(engine))
        supervisor.register(workflow)
        await supervisor.start_all()
        self.assertIs(supervisor.capabilities.require("workflow"), workflow)
        await workflow.create("wf", 1)
        await workflow.start_workflow("wf")
        await workflow.cancel("wf")
        self.assertEqual(engine.created, [("wf", 1)])
        self.assertEqual(engine.started, ["wf"])
        self.assertEqual(engine.cancelled, ["wf"])


class JobServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = Path(self.temp.name) / "jobs.sqlite3"
        database.init_db()

    async def asyncTearDown(self):
        database.DB_PATH = self.old_path
        self.temp.cleanup()

    async def test_job_component_owns_queue(self):
        supervisor = ComponentSupervisor()
        service = JobService()
        supervisor.register(service)
        await supervisor.start_all()
        self.assertIs(supervisor.capabilities.require("jobs"), service)
        job_id = service.enqueue("test.job", {"x": 1}, dedupe_key="once")
        self.assertIsNotNone(job_id)
        self.assertIsNone(service.enqueue("test.job", {}, dedupe_key="once"))
        claimed = service.claim("worker", limit=1)
        self.assertEqual(len(claimed), 1)
        service.complete(job_id, "worker")
        self.assertEqual(service.stats()["done"], 1)


class SensorComponentPublisherTests(unittest.IsolatedAsyncioTestCase):
    async def test_sensor_uses_injected_publisher(self):
        publisher = Publisher()
        component = SensorComponent(
            sensor_manifest("fake", ["sensor.fake.state"]),
            lambda config, port: FakeSensor(port),
            publisher=publisher)
        supervisor = ComponentSupervisor()
        supervisor.register(component)
        await supervisor.start_all()
        sensor = component.sensor
        self.assertTrue(sensor.started)
        await sensor.publish_once()
        self.assertEqual(publisher.events,
                         [("sensor.fake.state", {"value": 1})])
        await supervisor.stop_all()
        self.assertTrue(sensor.stopped)


if __name__ == "__main__":
    unittest.main()
