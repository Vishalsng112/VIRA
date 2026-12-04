"""Phase 7 cutover: the host boots on the new supervisor and event plane."""
import asyncio
import tempfile
import unittest
from pathlib import Path

import yaml

from vira.agent.base_agent import BaseAgent
from vira.platform.kernel import Event
from vira.api.kernel_host import KernelHost

ROOT = Path(__file__).resolve().parents[3]


class KernelHostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
        kernel = config.setdefault("kernel", {})
        kernel["checkpoint_dir"] = str(root / "checkpoints")
        kernel["logs_dir"] = str(root / "logs")
        kernel["plugins_dir"] = str(root / "plugins")
        config.setdefault("auth", {})["database_url"] = (
            f"sqlite:///{root / 'vira.sqlite3'}")
        config.setdefault("tools", {})["workspace_root"] = str(root / "workspace")
        config.setdefault("workspace", {})["root"] = str(root / "workspaces")
        config.setdefault("agent_scheduler", {})["enabled"] = False
        config["sensors"] = []
        config["agents"] = []
        path = root / "config.yaml"
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        self.host = KernelHost(str(path))

    async def asyncTearDown(self):
        if self.host.is_running():
            await self.host.shutdown()
        self.temp.cleanup()

    async def test_boot_uses_supervisor_and_new_event_plane(self):
        await self.host.boot()
        self.assertTrue(self.host.is_running())
        self.assertEqual(self.host.get_state(), "RUNNING")

        self.assertIsNotNone(self.host.agent_service)
        self.assertIn("service.health", self.host.supervisor.states())
        self.assertIn("service.logger", self.host.supervisor.states())
        self.assertIsNotNone(self.host.tool_service)
        self.assertIn("web.search", self.host.tool_service.list_tools())
        self.assertIn("shell.run", self.host.tool_service.list_tools())
        self.assertIn("sandbox.read", self.host.tool_service.list_tools())
        self.assertNotIn("workspace.sandbox",
                         self.host.tool_service.list_tools())
        self.assertIs(
            self.host.supervisor.capabilities.require("tool.catalog"),
            self.host.tool_service)
        self.assertIs(
            self.host.supervisor.capabilities.require("memory"),
            self.host.memory_service)
        self.assertIs(
            self.host.supervisor.capabilities.require("knowledge.read"),
            self.host.knowledge_service)
        self.assertIs(
            self.host.supervisor.capabilities.require("insights"),
            self.host.insights_service)
        self.assertIs(
            self.host.supervisor.capabilities.require("agent.control"),
            self.host.agent_service)
        self.assertIs(
            self.host.supervisor.capabilities.require("agent.runtime"),
            self.host.agent_service)
        for capability, service in (
            ("device", self.host.device_service),
            ("ingestion", self.host.ingestion_service),
            ("workflow", self.host.workflow_service),
            ("jobs", self.host.job_service),
        ):
            self.assertIs(
                self.host.supervisor.capabilities.require(capability), service)
        self.assertTrue(
            {"service.health", "service.logger", "service.agent_runtime"}
            .issubset(set(self.host.supervisor.states())))
        self.assertIn("core.agent_router", self.host.supervisor.states())

        self.assertGreaterEqual(len(self.host.route_plane), 20)
        self.assertIn("route.core", {
            provider.manifest.id for provider in self.host.route_plane})
        self.assertTrue(all(
            provider.manifest.kind == "route_provider"
            for provider in self.host.route_plane))
        self.assertIs(
            self.host.supervisor.capabilities.require("route.rag"),
            next(provider for provider in self.host.route_plane
                 if provider.manifest.id == "route.rag"))

        from fastapi.testclient import TestClient
        from vira.api.app import create_app

        client = TestClient(create_app(self.host), follow_redirects=False)
        self.assertEqual(client.get("/api/v1/system/health").status_code, 200)
        self.assertEqual(client.get("/api/v1/auth/me").status_code, 401)
        self.assertEqual(
            client.get("/api/v1/kernel/health").status_code, 401)
        self.assertEqual(client.get("/dashboard").status_code, 302)
        self.assertEqual(client.get("/chat").status_code, 302)
        self.assertIn(client.get("/setup").status_code, {200, 302})

        health = await self.host.health_check()
        self.assertTrue(health["running"])
        self.assertIn("event_bus", health)
        self.assertGreaterEqual(health["event_bus"]["capacity"], 1000)

    async def test_live_orchestrator_uses_the_supervised_agent_plane(self):
        await self.host.boot()
        orchestrator = self.host.agent_service
        self.assertIsNotNone(orchestrator)
        self.assertIs(orchestrator.router, orchestrator.plane.router)
        self.assertIs(orchestrator.runtime_scheduler, orchestrator.plane.scheduler)
        self.assertIn("core.agent_router", self.host.supervisor.states())

        class EchoAgent(BaseAgent):
            def __init__(self, runtime=None, version="1.0.0"):
                super().__init__("echo", runtime=runtime, agent_id="echo-agent",
                                 version=version,
                                 subscribed_events=["test.echo"])
                self.runs = []
                self.stopped = False

            async def execute(self, request):
                self.runs.append((self.version, request.message))
                await self.respond(response=request.message)
                return "ok"

            async def on_stop(self):
                self.stopped = True

        responses = []

        async def on_response(event):
            responses.append(event.data)

        subscription = self.host.event_bus.subscribe(
            "agent.response", on_response)
        agent = EchoAgent(orchestrator.runtime)
        await orchestrator.registry.register(agent)
        metadata = await orchestrator.registry.get_metadata("echo-agent")
        self.assertEqual(metadata.version, "1.0.0")
        self.assertIn("agent.echo-agent", self.host.supervisor.states())

        await self.host.dispatcher.publish(Event(
            "test.echo", {"message": "hello"}, source="test"))
        await self.host.event_bus.drain()
        self.assertTrue(await orchestrator.plane.drain("echo-agent", timeout=2))
        for _ in range(100):
            if responses:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(agent.runs, [("1.0.0", "hello")])
        self.assertEqual(responses[0]["response"], "hello")

        replacement = EchoAgent(orchestrator.runtime, version="2.0.0")
        await orchestrator.plane.update_agent("echo-agent", replacement)
        metadata = await orchestrator.registry.get_metadata("echo-agent")
        self.assertEqual(metadata.version, "2.0.0")
        self.assertEqual(
            self.host.supervisor.registry.manifest("agent.echo-agent").version,
            "2.0.0")
        await self.host.dispatcher.publish(Event(
            "test.echo", {"message": "updated"}, source="test"))
        await self.host.event_bus.drain()
        self.assertTrue(await orchestrator.plane.drain("echo-agent", timeout=2))
        self.assertEqual(replacement.runs, [("2.0.0", "updated")])

        self.assertTrue(await orchestrator.registry.set_enabled(
            "echo-agent", False))
        await self.host.dispatcher.publish(Event(
            "test.echo", {"message": "ignored"}, source="test"))
        await self.host.event_bus.drain()
        await asyncio.sleep(0.05)
        self.assertEqual(replacement.runs, [("2.0.0", "updated")])

        self.assertTrue(await orchestrator.registry.unregister("echo-agent"))
        self.assertNotIn("agent.echo-agent", self.host.supervisor.states())
        self.assertNotIn(
            "echo-agent",
            [item.agent_id for item in await orchestrator.registry.list_agents()])
        self.assertTrue(agent.stopped)
        self.assertTrue(replacement.stopped)
        await self.host.event_bus.unsubscribe(subscription)

    async def test_legacy_event_bus_surface_is_the_new_bus(self):
        seen = []

        async def handler(event):
            seen.append(event.type)

        subscription = self.host.event_bus.subscribe_all(handler)
        await self.host.event_bus.start()
        try:
            await self.host.event_bus.publish(Event("test.event", {"x": 1}))
            await self.host.event_bus.drain()
            self.assertEqual(seen, ["test.event"])
            self.assertGreaterEqual(self.host.event_bus.pending_events(), 0)
            self.assertEqual(self.host.event_bus.max_queue_size, 10000)
            self.assertTrue(await self.host.event_bus.unsubscribe(subscription))
        finally:
            await self.host.event_bus.stop()

    async def test_event_dict_round_trip(self):
        event = Event(
            "device.battery", {"level": 40}, source="sensor",
            device_id="dev-1", actor_user_id=2,
            source_component="battery", durable=True)
        payload = event.dict()
        rebuilt = Event.from_dict(payload)
        self.assertEqual(rebuilt.type, event.type)
        self.assertEqual(rebuilt.data, event.data)
        self.assertEqual(rebuilt.device_id, "dev-1")
        self.assertEqual(rebuilt.actor_user_id, 2)
        self.assertTrue(rebuilt.durable)


if __name__ == "__main__":
    unittest.main()
