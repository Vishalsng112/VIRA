"""Provider, streaming, plugin, artifact, notification and update tests."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.core.contracts import ForbiddenError, ValidationError
from vira_server.integrations.contracts import (
    GeneratedArtifactCreate,
    LLMChatRequest,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMRole,
    ModelInfo,
    NotificationCreateRequest,
    PluginRegisterRequest,
)
from vira_server.integrations.llm import EchoProvider
from vira_server.integrations.plugins import PluginManager
from vira_server.integrations.providers import (
    AnthropicProvider,
    LLMRegistry,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderError,
)
from vira_server.integrations.service import (
    GeneratedArtifactService,
    NotificationService,
    UpdateService,
)
from vira_server.integrations.store import (
    GeneratedArtifactStore,
    LLMUsageStore,
    NotificationStore,
    PluginStore,
    UpdateStore,
)
from vira_server.platform.settings import ServerSettings
from vira_server.security.policy import PolicyEngine
from vira_server.security.service import SecurityService
from vira_server.security.store import ApprovalStore, GrantStore
from vira_server.tools.executor import ToolExecutor
from vira_server.tools.packs import build_builtin_registry
from vira_server.tools.registry import ToolRegistryImpl

PLUGIN_SOURCE = '''
from fastapi import APIRouter
from vira_server.core.contracts import StrictModel
from vira_server.tools.contracts import ToolContext, ToolMetadata
from vira_server.tools.tool import BaseTool

class PluginInput(StrictModel):
    text: str

class PluginOutput(StrictModel):
    text: str

class PluginTool(BaseTool[PluginInput, PluginOutput]):
    metadata = ToolMetadata(
        name="demo.echo",
        title="Demo echo",
        description="Plugin echo tool.",
        capabilities=("tool.execute",),
    )
    input_model = PluginInput
    output_model = PluginOutput

    async def execute(self, value, context):
        return PluginOutput(text=value.text.upper())

class Plugin:
    def setup(self, context):
        context.register_tool(PluginTool())
        context.register_sensor("demo.sensor", lambda: {"ok": True})
        context.register_agent("demo-agent", {"name": "demo"})
        router = APIRouter(prefix="/api/v1/demo")
        @router.get("/ping")
        def ping():
            return {"pong": True}
        context.register_router(router)
'''

BAD_PLUGIN_SOURCE = '''
class Plugin:
    def setup(self, context):
        from fastapi import APIRouter
        context.register_router(APIRouter(prefix="/api/v1/denied"))
'''


class FakeProvider:
    def __init__(self, text: str = "fallback", error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.calls = 0

    async def chat(self, request: LLMRequest) -> LLMResponse:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return LLMResponse(text=self.text, model=request.model)

    async def stream(self, request: LLMRequest):
        for part in [self.text[:3], self.text[3:]]:
            yield part


class ProviderParityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()
        self.usage = LLMUsageStore(self.database, self.registry)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fallback_and_usage_accounting(self):
        registry = LLMRegistry(self.usage)
        registry.register("broken", FakeProvider(error=RuntimeError("down")), [
            type("M", (), {"name": "model-a", "provider": "broken", "context_window": 0})()
        ], default=True)
        registry.register("working", FakeProvider("working answer"), [
            type("M", (), {"name": "model-b", "provider": "working", "context_window": 0})()
        ])
        response = __import__("asyncio").run(registry.chat(
            LLMRequest(
                model="model-a",
                messages=[LLMMessage(role=LLMRole.USER, content="hi")],
            )
        ))
        self.assertEqual(response.text, "working answer")
        self.assertEqual(response.provider, "working")
        summary = self.usage.summary()
        self.assertEqual(summary[0].calls, 1)
        self.assertEqual(summary[0].provider, "working")
        with self.assertRaises(ProviderError):
            __import__("asyncio").run(registry.chat(
                LLMRequest(
                    model="model-a",
                    messages=[LLMMessage(role=LLMRole.USER, content="hi")],
                ),
                fallback=False,
            ))

    def test_echo_is_not_an_automatic_fallback(self):
        registry: LLMRegistry = LLMRegistry()
        registry.register("broken", FakeProvider(error=RuntimeError("down")), [
            ModelInfo(name="model-a", provider="broken"),
        ], default=True)
        registry.register("echo", EchoProvider(), [
            ModelInfo(name="echo", provider="echo"),
        ])
        request = LLMRequest(
            model="model-a",
            messages=[LLMMessage(role=LLMRole.USER, content="hi")],
        )
        with self.assertRaises(ProviderError):
            asyncio.run(registry.chat(request))
        explicit: LLMResponse = asyncio.run(
            registry.chat(request, provider_name="echo")
        )
        self.assertEqual(explicit.provider, "echo")

    def test_ollama_models_fail_closed_without_discovery(self):
        class MissingDiscovery:
            def discover_models(self) -> list[tuple[str, int]]:
                return []

        registry: LLMRegistry = LLMRegistry()
        registry.register("local", MissingDiscovery(), [
            ModelInfo(name="model-a", provider="local", available=False),
        ], default=True)
        models: list[ModelInfo] = registry.refresh_models()
        self.assertFalse(models[0].available)
        self.assertEqual(registry.default_model(), "model-a")

        empty_registry: LLMRegistry = LLMRegistry()
        empty_registry.register("echo", EchoProvider(), [
            ModelInfo(name="echo", provider="echo"),
        ])
        empty_registry.register("local", MissingDiscovery(), [], default=True)
        self.assertEqual(empty_registry.default_model(), "")

    def test_registry_stream(self):
        registry = LLMRegistry(self.usage)
        registry.register("working", FakeProvider("streamed"), [
            type("M", (), {"name": "model", "provider": "working", "context_window": 0})()
        ], default=True)

        async def collect():
            chunks = []
            async for chunk in registry.stream(LLMRequest(
                model="model",
                messages=[LLMMessage(role=LLMRole.USER, content="hi")],
            )):
                chunks.append(chunk)
            return "".join(chunks)

        self.assertEqual(__import__("asyncio").run(collect()), "streamed")

    def test_openai_stream_and_anthropic_chat(self):
        import httpx

        class StreamResponse:
            def raise_for_status(self):
                return None

            async def aiter_lines(self):
                for line in [
                    'data: {"choices":[{"delta":{"content":"hello "}}]}',
                    'data: {"choices":[{"delta":{"content":"world"}}]}',
                    "data: [DONE]",
                ]:
                    yield line

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

        class StreamClient:
            def __init__(self, timeout):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            def stream(self, *args, **kwargs):
                return StreamResponse()

        original = httpx.AsyncClient
        httpx.AsyncClient = StreamClient
        try:
            provider = OpenAICompatibleProvider("http://model.test")
            async def collect():
                chunks = []
                async for chunk in provider.stream(LLMRequest(
                    model="m",
                    messages=[LLMMessage(role=LLMRole.USER, content="hi")],
                )):
                    chunks.append(chunk)
                return "".join(chunks)
            self.assertEqual(__import__("asyncio").run(collect()), "hello world")
        finally:
            httpx.AsyncClient = original

        class ChatResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "model": "claude",
                    "content": [
                        {"type": "text", "text": "anthropic reply"},
                        {"type": "tool_use", "id": "1", "name": "core.echo", "input": {"text": "x"}},
                    ],
                    "usage": {"input_tokens": 3, "output_tokens": 4},
                }

        class ChatClient:
            def __init__(self, timeout):
                self.timeout = timeout

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, *args, **kwargs):
                return ChatResponse()

        original = httpx.AsyncClient
        httpx.AsyncClient = ChatClient
        try:
            provider = AnthropicProvider("key")
            response = __import__("asyncio").run(provider.chat(LLMRequest(
                model="claude",
                messages=[LLMMessage(role=LLMRole.USER, content="hi")],
            )))
        finally:
            httpx.AsyncClient = original
        self.assertEqual(response.text, "anthropic reply")
        self.assertEqual(response.tool_calls[0]["name"], "core.echo")
        self.assertEqual(response.input_tokens, 3)


class IntegrationParityServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.settings = ServerSettings(data_dir=self.root / "data")
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.ownership = build_ownership_registry()

    def tearDown(self):
        sys.path = [item for item in sys.path if item != str(self.root)]
        self.tmp.cleanup()

    def test_plugin_dynamic_loading_permissions_and_routes(self):
        plugin_path = self.root / "demo_plugin.py"
        plugin_path.write_text(PLUGIN_SOURCE)
        bad_path = self.root / "bad_plugin.py"
        bad_path.write_text(BAD_PLUGIN_SOURCE)
        sys.path.insert(0, str(self.root))
        store = PluginStore(self.database, self.ownership)
        registry = ToolRegistryImpl()
        manager = PluginManager(store, registry)
        plugin = store.register(PluginRegisterRequest(
            name="demo",
            version="1.0.0",
            entrypoint="demo_plugin:Plugin",
            permissions=(
                "tools.register", "routes.register",
                "sensors.register", "agents.register",
            ),
        ))
        active = manager.activate(plugin.plugin_id)
        self.assertEqual(active.status, "active")
        self.assertIsNotNone(registry.resolve("demo.echo"))
        self.assertIn("demo.sensor", manager.sensors)
        self.assertIn("demo-agent", manager.agents)
        self.assertTrue(manager.routes)
        self.assertTrue(manager.set_enabled(plugin.plugin_id, False))
        self.assertIsNone(registry.resolve("demo.echo"))

        bad = store.register(PluginRegisterRequest(
            name="bad",
            version="1.0.0",
            entrypoint="bad_plugin:Plugin",
            permissions=("tools.register",),
        ))
        failed = manager.activate(bad.plugin_id)
        self.assertEqual(failed.status, "error")
        self.assertIn("routes.register", failed.last_error)

    def test_generated_artifact_execution(self):
        store = GeneratedArtifactStore(self.database, self.ownership)
        registry = build_builtin_registry()
        security = SecurityService(
            PolicyEngine(()),
            ApprovalStore(self.database, self.ownership),
            GrantStore(self.database, self.ownership),
        )
        from vira_server.security.contracts import PolicyRule
        security.engine.rules = (
            PolicyRule(
                rule_id="allow-core",
                effect="allow",
                capability="tool.execute",
                resource_pattern="core.*",
            ),
        )
        executor = ToolExecutor(registry, security)
        service = GeneratedArtifactService(store, executor)
        prompt = store.create(GeneratedArtifactCreate(
            name="greeting",
            kind="prompt",
            spec={"template": "Hello {{name}}"},
        ))
        from vira_server.identity.contracts import UserPrincipal
        from vira_server.tools.contracts import ToolContext
        context = ToolContext(
            principal=UserPrincipal(
                user_id=1, public_id="p", username="admin", roles=("admin",)
            ),
            user_id=1,
        )
        with self.assertRaises(ValidationError):
            __import__("asyncio").run(service.execute(
                prompt.artifact_id, {"name": "Ada"}, context
            ))
        store.approve(prompt.artifact_id)
        rendered = __import__("asyncio").run(service.execute(
            prompt.artifact_id, {"name": "Ada"}, context
        ))
        self.assertEqual(rendered.output["text"], "Hello Ada")
        tool_artifact = store.create(GeneratedArtifactCreate(
            name="echoer",
            kind="tool",
            spec={"tool": "core.echo", "arguments": {}},
        ))
        store.approve(tool_artifact.artifact_id, enable=True)
        executed = __import__("asyncio").run(service.execute(
            tool_artifact.artifact_id, {"text": "artifact"}, context
        ))
        self.assertTrue(executed.output["ok"])

    def test_notification_delivery_and_updates(self):
        store = NotificationStore(self.database, self.ownership)
        calls = []

        async def poster(url, payload, headers):
            calls.append((url, payload))
            return 200, "ok"

        settings = self.settings.model_copy(update={
            "notification_webhook_url": "https://hooks.example/notify",
        })
        service = NotificationService(store, settings, poster)
        notification = __import__("asyncio").run(service.create(
            1, NotificationCreateRequest(title="Hi", body="Body")
        ))
        self.assertTrue(notification.delivered)
        self.assertTrue(calls)

        async def failing(url, payload, headers):
            return 500, "down"

        failed = __import__("asyncio").run(
            NotificationService(store, settings, failing).create(
                1, NotificationCreateRequest(title="Fail", body="Body")
            )
        )
        self.assertFalse(failed.delivered)
        self.assertIn("down", failed.delivery_detail)

        update_store = UpdateStore(self.database, self.ownership)
        async def fetcher(url, headers):
            return 200, {"tag_name": "v2.0.0", "html_url": "https://example.com/release"}
        updates = UpdateService(
            update_store,
            self.settings.model_copy(update={
                "server_version": "1.0.0",
                "update_check_url": "https://example.com/latest",
            }),
            fetcher,
        )
        info = __import__("asyncio").run(updates.check())
        self.assertEqual(info.latest_version, "2.0.0")
        self.assertTrue(info.update_available)
        self.assertEqual(updates.latest().latest_version, "2.0.0")


class IntegrationParityApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.plugin_path = self.root / "api_plugin.py"
        self.plugin_path.write_text(PLUGIN_SOURCE)
        sys.path.insert(0, str(self.root))
        self.settings = ServerSettings(data_dir=self.root / "data")
        self.client_context = TestClient(create_app(self.settings))
        self.client = self.client_context.__enter__()
        self.client.post("/api/v1/auth/setup", json={
            "username": "admin", "password": "password123",
        })
        self.client.post("/api/v1/auth/login", json={
            "username": "admin", "password": "password123",
        })

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        sys.path = [item for item in sys.path if item != str(self.root)]
        self.tmp.cleanup()

    def test_llm_chat_stream_usage_and_plugin_route(self):
        chat = self.client.post("/api/v1/llm/chat", json={
            "model": "echo",
            "messages": [{"role": "user", "content": "hello"}],
        })
        self.assertEqual(chat.status_code, 200)
        self.assertEqual(chat.json()["text"], "Echo: hello")
        stream = self.client.post("/api/v1/llm/chat/stream", json={
            "model": "echo",
            "messages": [{"role": "user", "content": "stream"}],
        })
        self.assertEqual(stream.status_code, 200)
        self.assertIn("delta", stream.text)
        self.assertIn("done", stream.text)
        usage = self.client.get("/api/v1/llm/usage")
        self.assertEqual(usage.status_code, 200)
        self.assertTrue(usage.json())

        plugin = self.client.post("/api/v1/plugins", json={
            "name": "api-demo",
            "version": "1.0.0",
            "entrypoint": "api_plugin:Plugin",
            "permissions": [
                "tools.register", "routes.register",
                "sensors.register", "agents.register",
            ],
        })
        self.assertEqual(plugin.status_code, 200)
        self.assertEqual(plugin.json()["status"], "active")
        ping = self.client.get("/api/v1/demo/ping")
        self.assertEqual(ping.status_code, 200)
        self.assertTrue(ping.json()["pong"])

    def test_provider_configuration_editing(self):
        listed = self.client.get("/api/v1/models/providers")
        self.assertEqual(listed.status_code, 200)
        saved = self.client.post("/api/v1/models/providers", json={
            "name": "test-local",
            "type": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "models": ["qwen3.5:9b"],
            "context_window": 32768,
            "options": {"num_ctx": 16384, "top_p": 0.9, "seed": 7},
            "keep_alive": "30m",
            "think": False,
        })
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["name"], "test-local")
        self.assertEqual(saved.json()["options"]["num_ctx"], 16384)
        self.assertEqual(saved.json()["keep_alive"], "30m")
        self.assertIs(saved.json()["think"], False)
        partial = self.client.post("/api/v1/models/providers", json={
            "name": "test-local",
            "type": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "models": ["qwen3.5:9b"],
            "context_window": 32768,
        })
        self.assertEqual(partial.status_code, 200)
        self.assertEqual(partial.json()["options"]["num_ctx"], 16384)
        self.assertEqual(partial.json()["keep_alive"], "30m")
        self.assertIs(partial.json()["think"], False)
        names = [item["name"] for item in self.client.get("/api/v1/models/providers").json()]
        self.assertIn("test-local", names)

    def test_generated_execution_notifications_and_updates(self):
        artifact = self.client.post("/api/v1/generated", json={
            "name": "templated",
            "kind": "prompt",
            "spec": {"template": "Hello {{name}}"},
        })
        artifact_id = artifact.json()["artifact_id"]
        denied = self.client.post(f"/api/v1/generated/{artifact_id}/execute", json={
            "payload": {"name": "Ada"},
        })
        self.assertEqual(denied.status_code, 422)
        self.client.post(
            f"/api/v1/generated/{artifact_id}/approve",
            params={"enable": True},
        )
        executed = self.client.post(f"/api/v1/generated/{artifact_id}/execute", json={
            "payload": {"name": "Ada"},
        })
        self.assertEqual(executed.status_code, 200)
        self.assertEqual(executed.json()["output"]["text"], "Hello Ada")
        notification = self.client.post("/api/v1/notifications", json={
            "title": "Hello", "body": "World",
        })
        self.assertEqual(notification.status_code, 200)
        self.assertIn("delivered", notification.json())
        self.assertEqual(self.client.get("/api/v1/updates").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/updates/check").status_code, 200)


if __name__ == "__main__":
    unittest.main()
