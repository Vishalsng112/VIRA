"""Sensors and tool providers as supervised components."""
import asyncio
import unittest

from vira.platform.kernel.controller import KernelController
from vira.platform.events import ContractRegistry, EventBus
from vira.api.kernel_integration import (
    SensorComponent,
    ToolProviderComponent,
    component_context,
    sensor_manifest,
    tool_provider_manifest,
    tool_providers,
)
from vira.platform.kernel.lifecycle import State
from vira.core.component_manifest import Manifest
from vira.platform.kernel.policy import AllowAllEventAuthorizer
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.devices.sensors.base_sensor import BaseSensor
from vira.tools.core.registry import ToolRegistry
from vira.tools.packs import DOMAINS


class FakeSensor(BaseSensor):
    EVENT_TYPE = "sensor.fake.state"

    def __init__(self, publisher, data=None):
        super().__init__("fake_sensor")
        self.publisher = publisher
        self.data = data if data is not None else {"value": 1}
        self.reads = 0

    async def start(self):
        self._running = True

    async def stop(self):
        self._running = False

    async def read(self):
        self.reads += 1
        return self.data

    async def publish_once(self):
        await self.publisher.publish(self.EVENT_TYPE, await self.read())


class SensorComponentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.contracts = ContractRegistry()
        self.bus = EventBus(
            contracts=self.contracts, queue_size=64,
            authorizer=AllowAllEventAuthorizer())
        await self.bus.start()

    async def asyncTearDown(self):
        await self.bus.stop()

    async def test_sensor_publishes_on_new_plane_and_can_restart(self):
        seen = []

        async def handler(event):
            seen.append(event.data)

        self.bus.subscribe("sensor.fake.state", handler)
        created = []

        def factory(config, publisher):
            sensor = FakeSensor(publisher, data={"value": config.get("value", 1)})
            created.append(sensor)
            return sensor

        component = SensorComponent(
            sensor_manifest("fake_sensor", ["sensor.fake.state"],
                            config_schema={"value": {"type": "integer"}}),
            factory,
            contracts=self.contracts,
            config={"value": 7},
        )
        supervisor = ComponentSupervisor(
            context_factory=lambda cid, state: component_context(
                cid, bus=self.bus, config={"value": 7}))
        supervisor.register(component)
        await supervisor.start_all()
        await created[-1].publish_once()
        await self.bus.drain()
        self.assertEqual(seen, [{"value": 7}])
        self.assertIn("sensor.fake_sensor", component.manifest.provides)
        self.assertEqual(component.manifest.produces_events,
                         ("sensor.fake.state",))

        await supervisor.restart_component("sensor.fake_sensor")
        self.assertEqual(len(created), 2)
        await created[-1].publish_once()
        await self.bus.drain()
        self.assertEqual(seen, [{"value": 7}, {"value": 7}])

        await supervisor.unregister_component("sensor.fake_sensor")
        self.assertFalse(created[-1]._running)
        self.assertEqual(supervisor.states(), {})

    async def test_invalid_sensor_manifest_is_rejected(self):
        with self.assertRaises(ValueError):
            sensor_manifest("bad", ["not-qualified"])

    async def test_builtin_process_sensor_publishes_through_event_port(self):
        from vira.api.kernel_integration import builtin_sensor_component

        seen = []

        async def handler(event):
            seen.append(event.type)

        self.bus.subscribe("sensor.process.state", handler)
        component = builtin_sensor_component({
            "name": "process_sensor",
            "enabled": True,
            "interval": 0.02,
        }, contracts=self.contracts)
        supervisor = ComponentSupervisor(
            context_factory=lambda cid, state: component_context(
                cid, bus=self.bus))
        supervisor.register(component)
        await supervisor.start_all()
        try:
            for _ in range(50):
                if seen:
                    break
                await asyncio.sleep(0.02)
        finally:
            await supervisor.stop_all()
        self.assertEqual(seen[:1], ["sensor.process.state"])

    async def test_builtin_sensor_components_from_config(self):
        from vira.api.kernel_integration import (
            builtin_sensor_component,
            builtin_sensor_components,
        )

        component = builtin_sensor_component({
            "name": "filesystem_sensor",
            "enabled": True,
            "watch_path": "./data/watch",
        }, contracts=self.contracts)
        self.assertEqual(component.manifest.id, "sensor.filesystem_sensor")
        self.assertIn("file.created", component.manifest.produces_events)
        self.assertEqual(component.manifest.kind, "sensor")
        self.assertTrue(self.contracts.supports("file.created", 1))

        components = builtin_sensor_components([
            {"name": "process_sensor", "enabled": False},
            {"name": "network_sensor", "enabled": True},
        ], contracts=self.contracts)
        self.assertEqual([item.manifest.id for item in components],
                         ["sensor.network_sensor"])
        with self.assertRaises(ValueError):
            builtin_sensor_component({"name": "unknown", "enabled": True})

    async def test_add_and_remove_sensor_live_through_controller(self):
        def factory(config, publisher):
            return FakeSensor(publisher)

        component = SensorComponent(
            sensor_manifest("fake_sensor", ["sensor.fake.state"]),
            factory, contracts=self.contracts)
        supervisor = ComponentSupervisor(
            context_factory=lambda cid, state: component_context(
                cid, bus=self.bus))
        await supervisor.start_all()
        controller = KernelController(supervisor)
        controller.register(component)

        operation = await controller.apply(controller.store.get())
        self.assertEqual(operation.status, "succeeded")
        self.assertEqual(supervisor.state("sensor.fake_sensor"), State.running)

        removed = await controller.unregister("sensor.fake_sensor")
        self.assertTrue(removed.result["removed"])
        self.assertIsNone(supervisor.registry.manifest("sensor.fake_sensor"))
        self.assertNotIn("sensor.fake_sensor", controller.store.get().components)




class CatalogStub:
    manifest = Manifest(
        id="service.catalog", kind="service", provides=("tool.catalog",))

    async def validate(self):
        return None

    async def start(self, ctx):
        return None

    async def drain(self, deadline_seconds):
        return None

    async def stop(self):
        return None

    def health(self):
        from vira.core.component import Health
        return Health.healthy()


class ToolProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_registers_and_removes_tools(self):
        domain = DOMAINS["shell"]
        registry = ToolRegistry()
        component = ToolProviderComponent(
            tool_provider_manifest(domain.MANIFEST, domain.TOOLS),
            domain.MANIFEST, domain.TOOLS, registry)

        supervisor = ComponentSupervisor()
        supervisor.register(CatalogStub())
        supervisor.register(component)
        await supervisor.start_all()
        self.assertIn("shell.run", registry.list())
        self.assertEqual(component.health().state, "healthy")

        await supervisor.restart_component(component.manifest.id)
        self.assertEqual(set(registry.list()), {"shell.run", "shell.job"})

        await supervisor.unregister_component(component.manifest.id)
        self.assertEqual(registry.list(), [])

    async def test_provider_declares_version_capabilities_and_tools(self):
        domain = DOMAINS["web"]
        manifest = tool_provider_manifest(domain.MANIFEST, domain.TOOLS)
        self.assertEqual(manifest.kind, "tool_provider")
        self.assertEqual(manifest.version, domain.MANIFEST.version)
        self.assertEqual(set(manifest.provides), set(
            tool.qualified_name() for tool in domain.TOOLS))
        self.assertIn("network.fetch", manifest.permissions)

    async def test_duplicate_tool_registration_is_rejected(self):
        domain = DOMAINS["shell"]
        registry = ToolRegistry()
        first = ToolProviderComponent(
            tool_provider_manifest(domain.MANIFEST, domain.TOOLS),
            domain.MANIFEST, domain.TOOLS, registry)
        second = ToolProviderComponent(
            tool_provider_manifest(domain.MANIFEST, domain.TOOLS,
                                   component_id="toolprovider.shell.other"),
            domain.MANIFEST, domain.TOOLS, registry)
        supervisor = ComponentSupervisor()
        supervisor.register(CatalogStub())
        supervisor.register(first)
        await supervisor.start_all()
        supervisor.register(second)
        with self.assertRaises(Exception):
            await supervisor.start_component(second.manifest.id)
        self.assertEqual(set(registry.list()), {"shell.run", "shell.job"})

    async def test_all_domain_providers_are_versioned(self):
        registry = ToolRegistry()
        providers = tool_providers(registry)
        supervisor = ComponentSupervisor()
        supervisor.register(CatalogStub())
        for provider in providers:
            supervisor.register(provider)
        await supervisor.start_all()
        self.assertEqual(
            len(registry.list()),
            sum(len(domain.TOOLS) for domain in DOMAINS.values()))
        for provider in providers:
            self.assertEqual(provider.manifest.version,
                             provider.server.version)
            self.assertTrue(provider.manifest.provides)
            provider.manifest.validate()

        await supervisor.stop_all()
        self.assertEqual(registry.list(), [])


if __name__ == "__main__":
    unittest.main()
