"""SDK conformance: service, tool-provider and route-provider components."""
import tempfile
import unittest
from pathlib import Path

from fastapi import APIRouter

from vira.identity.auth import auth, database
from vira.core.component import Health
from vira.api.kernel_integration import ToolProviderComponent, tool_provider_manifest
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.knowledge.rag.component import RagService
from vira.tools.core.policy import ToolPolicy
from vira.tools.packs import DOMAINS
from vira.tools.core.service import ToolService
from vira.agent.tooling.toolbox import Toolbox
from vira.sdk import (
    BaseRouteProvider,
    BaseToolProvider,
    Capability,
    CapabilityResolver,
    Manifest,
    QuotaSpec,
    Requirement,
    RouteContract,
    ServiceComponent,
    assert_component_contract,
    assert_provides,
)


class EchoService(ServiceComponent):
    manifest = Manifest(
        id="service.echo",
        kind="service",
        version="1.0.0",
        provides=(Capability("echo", version=1, kind="port"),),
        quotas=QuotaSpec(max_tasks=4, max_queue=16),
    )

    async def start(self, ctx):
        await super().start(ctx)
        ctx.services.provide("echo", self, version=1,
                             owner=ctx.component_id)

    def echo(self, value):
        return value


class EchoConsumer(ServiceComponent):
    manifest = Manifest(
        id="service.consumer",
        kind="service",
        requires=(Requirement("echo", ">=1,<2"),),
    )

    async def start(self, ctx):
        await super().start(ctx)
        self.echo_port = ctx.services.require("echo", version=1)


class EchoTools(BaseToolProvider):
    manifest = Manifest(
        id="toolprovider.echo",
        kind="tool_provider",
        provides=(Capability("tool.echo", version=1, kind="tool"),),
    )

    async def start(self, ctx):
        await super().start(ctx)
        ctx.services.provide("tool.echo", self, owner=ctx.component_id)

    async def tools(self):
        return [{"name": "echo.echo"}]

    async def invoke(self, name, arguments, context=None):
        return {"ok": True, "data": arguments}


class EchoRoutes(BaseRouteProvider):
    manifest = Manifest(
        id="route.echo",
        kind="route_provider",
        provides=(Capability("route.echo", version=1, kind="route"),),
        routes=(RouteContract(prefix="/api/v1/echo", auth="user"),),
    )

    async def start(self, ctx):
        await super().start(ctx)
        ctx.services.provide("route.echo", self, owner=ctx.component_id)

    def router(self, services=None):
        router = APIRouter(prefix="/api/v1/echo")

        @router.get("/ping")
        async def ping():
            return {"ok": True}

        return router


class SdkConformanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_components_start_in_capability_order_and_release(self):
        supervisor = ComponentSupervisor()
        service = EchoService()
        consumer = EchoConsumer()
        tools = EchoTools()
        routes = EchoRoutes()
        for component in (consumer, routes, tools, service):
            assert_component_contract(component)
            supervisor.register(component)
        assert_provides(service, "echo")
        assert_provides(tools, "tool.echo")

        order = await supervisor.start_all()
        self.assertLess(order.index("service.echo"),
                        order.index("service.consumer"))
        self.assertIs(consumer.echo_port, service)
        self.assertIs(supervisor.capabilities.require("echo"), service)
        self.assertIs(supervisor.capabilities.require("tool.echo"), tools)
        self.assertIs(supervisor.capabilities.require("route.echo"), routes)
        self.assertEqual(service.echo("x"), "x")
        envelope = await tools.invoke("echo.echo", {"x": 1})
        self.assertEqual(envelope["data"], {"x": 1})
        self.assertEqual(
            [route.path for route in routes.router().routes],
            ["/api/v1/echo/ping"])

        await supervisor.stop_all()
        self.assertFalse(supervisor.capabilities.has("echo"))
        self.assertFalse(supervisor.capabilities.has("tool.echo"))
        self.assertFalse(supervisor.capabilities.has("route.echo"))

    async def test_manifest_v2_validation(self):
        Manifest(
            id="service.test", kind="service",
            provides=(Capability("test.read", 1, "port"),),
            quotas=QuotaSpec(max_tasks=2),
            routes=(RouteContract("/api/v1/test"),),
        ).validate()
        with self.assertRaises(Exception):
            Capability("Bad Capability").validate()
        with self.assertRaises(Exception):
            QuotaSpec(max_tasks=-1).validate()
        with self.assertRaises(Exception):
            RouteContract("no-leading-slash").validate()

    async def test_resolver_rejects_conflicting_owners(self):
        resolver = CapabilityResolver()
        resolver.provide("x", object(), owner="a")
        resolver.provide("x", object(), owner="a")
        with self.assertRaises(ValueError):
            resolver.provide("x", object(), owner="b")
        self.assertIsNone(resolver.optional("missing"))
        self.assertEqual(len(resolver.bindings()), 1)


class ToolServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_service_owns_provider_lifecycle(self):
        supervisor = ComponentSupervisor()
        service = ToolService()
        domain = DOMAINS["shell"]
        provider = ToolProviderComponent(
            tool_provider_manifest(domain.MANIFEST, domain.TOOLS),
            domain.MANIFEST, domain.TOOLS, service.registry)
        supervisor.register(service)
        supervisor.register(provider)
        await supervisor.start_all()

        self.assertIs(supervisor.capabilities.require("tool.catalog"), service)
        self.assertIs(supervisor.capabilities.require("tool.invoke"), service)
        self.assertEqual(set(service.list_tools()), {"shell.run", "shell.job"})
        self.assertIn("shell.run", {item["name"] for item in service.metadata()})
        self.assertGreater(service.version, 0)
        spec = service.tool_spec("shell.run")
        self.assertEqual(spec["name"], "shell.run")
        self.assertIn("actions", spec)
        self.assertEqual(service.tool_actions("shell.run"), ["execute"])

        self.assertTrue(await supervisor.unregister_component(
            provider.manifest.id))
        self.assertEqual(service.list_tools(), [])
        self.assertTrue(supervisor.capabilities.has("tool.catalog"))

        await supervisor.stop_all()
        self.assertFalse(supervisor.capabilities.has("tool.catalog"))
        self.assertFalse(supervisor.capabilities.has("tool.invoke"))


class ToolboxPortTests(unittest.IsolatedAsyncioTestCase):
    async def test_toolbox_uses_catalog_port_without_registry(self):
        spec = {
            "name": "echo.echo", "title": "Echo",
            "description": "Echo a value", "when_to_use": "tests",
            "when_not_to_use": "", "parameters": {"type": "object"},
            "provider": "local", "category": "local", "tags": ["test"],
            "aliases": [], "side_effects": "none", "capabilities": [],
            "environment": "host", "resource_kind": "none", "risk": "low",
            "actions": ["execute"], "idempotent": True,
        }

        class PortExecutor:
            version = 7

            def list_tools(self):
                return ["echo.echo"]

            def tool_spec(self, name):
                return spec if name == "echo.echo" else None

            def tool_actions(self, name):
                return ["execute"]

            async def execute(self, name, **kwargs):
                return {"ok": True, "name": name}

        class Runtime:
            tool_executor = PortExecutor()

            async def use_tool(self, agent_id, name, required_action=None, **params):
                return {"agent_id": agent_id, "name": name,
                        "action": required_action, "params": params}

            def tool_actions(self, name):
                return ["execute"]

        box = Toolbox(Runtime(), ToolPolicy(pinned=["echo.echo"]))
        self.assertEqual(box.names, ["echo.echo"])
        self.assertEqual(box.pinned, ["echo.echo"])
        self.assertEqual(box.get("echo.echo")["title"], "Echo")
        self.assertEqual(box.registry_version(), 7)
        self.assertEqual(
            await box.call("agent-1", "echo.echo", value=3),
            {"agent_id": "agent-1", "name": "echo.echo",
             "action": "execute", "params": {"value": 3}})


class RagServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DB_PATH
        database.DB_PATH = Path(self.temp.name) / "rag.sqlite3"
        database.init_db()
        auth.create_admin("root", "rootpass1")

    async def asyncTearDown(self):
        database.DB_PATH = self.old_path
        self.temp.cleanup()

    async def test_rag_component_matches_module_service(self):
        supervisor = ComponentSupervisor()
        component = RagService()
        supervisor.register(component)
        await supervisor.start_all()
        port = supervisor.capabilities.require("rag")
        self.assertIs(port, component)

        document = await port.ingest(
            1, "Notes", "Photoshop layer masking and adjustment layers.",
            source="test")
        self.assertEqual(document["chunks"], 1)
        self.assertIn("photoshop",
                      (await port.search(1, "photoshop masking", limit=1))[0]
                      ["content"].lower())
        docs = port.list_documents(1)
        self.assertEqual([item["id"] for item in docs], [document["id"]])
        self.assertTrue(port.delete_document(1, document["id"]))
        self.assertEqual(port.list_documents(1), [])

        await supervisor.stop_all()
        self.assertFalse(supervisor.capabilities.has("rag"))


if __name__ == "__main__":
    unittest.main()
