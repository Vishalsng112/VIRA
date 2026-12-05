"""LLM providers, plugins, generated artifacts, notifications and API tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from httpx import Response

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.integrations.contracts import (
    GeneratedArtifactCreate,
    LLMMessage,
    LLMRequest,
    LLMRole,
    ModelInfo,
    NotificationCreateRequest,
    PluginRegisterRequest,
)
from vira_server.integrations.providers import (
    LLMRegistry,
    OllamaProvider,
    ProviderError,
    build_provider_registry,
)
from vira_server.integrations.store import (
    GeneratedArtifactStore,
    NotificationStore,
    PluginError,
    PluginStore,
)
from vira_server.platform.settings import ServerSettings


class ProviderTests(unittest.TestCase):
    def test_default_provider_and_models(self):
        registry = build_provider_registry(ServerSettings())
        self.assertIn("echo", registry.models()[0].name)
        provider, model, instance = registry.resolve("echo")
        self.assertEqual((provider, model), ("echo", "echo"))
        self.assertIsNotNone(instance)

    def test_unknown_provider(self):
        with self.assertRaises(ProviderError):
            LLMRegistry().get("missing")

    def test_model_selection_marks_active_model(self):
        from vira_server.integrations.contracts import ModelInfo
        from vira_server.integrations.llm import EchoProvider

        registry = LLMRegistry()
        registry.register("one", EchoProvider(), [
            ModelInfo(name="a", provider="one"),
        ], default=True)
        registry.register("two", EchoProvider(), [
            ModelInfo(name="b", provider="two"),
            ModelInfo(name="c", provider="two"),
        ])
        self.assertTrue(any(item.default for item in registry.models()))
        self.assertEqual(registry.select("two", "c"), "c")
        active = [item.name for item in registry.models() if item.default]
        self.assertEqual(active, ["c"])
        with self.assertRaises(ProviderError):
            registry.select("two", "missing")

    def test_configured_openai_provider(self):
        settings = ServerSettings(
            default_llm_provider="local",
            llm_providers={
                "local": {
                    "type": "openai",
                    "base_url": "http://model.local",
                    "models": ["model-a"],
                },
            },
        )
        registry = build_provider_registry(settings)
        names = [model.name for model in registry.models()]
        self.assertIn("model-a", names)
        self.assertEqual(registry.default_name(), "local")

    def test_configured_ollama_models_start_unavailable(self):
        settings = ServerSettings(
            default_llm_provider="local",
            llm_providers={
                "local": {
                    "type": "ollama",
                    "base_url": "http://model.local",
                    "models": ["model-a"],
                },
            },
        )
        registry = build_provider_registry(settings)
        local: ModelInfo = next(
            item for item in registry.models() if item.provider == "local"
        )
        self.assertFalse(local.available)
        self.assertTrue(any(item.name == "echo" for item in registry.models()))

    def test_ollama_provider_options_are_final(self):
        provider = OllamaProvider(
            "http://model.local",
            options={"num_ctx": 16384, "temperature": 0.7, "num_predict": 2048},
            keep_alive="30m",
            think=False,
            context_window=4096,
        )
        payload = provider._payload(LLMRequest(
            model="qwen3.5:9b",
            messages=[LLMMessage(role=LLMRole.USER, content="hi")],
            temperature=0.1,
            max_tokens=64,
        ))
        self.assertEqual(payload["options"], {
            "temperature": 0.7,
            "num_predict": 2048,
            "num_ctx": 16384,
        })
        self.assertEqual(payload["keep_alive"], "30m")
        self.assertIs(payload["think"], False)

    def test_ollama_context_window_is_num_ctx_fallback(self):
        provider = OllamaProvider("http://model.local", context_window=32768)
        payload = provider._payload(LLMRequest(
            model="qwen3.5:9b",
            messages=[LLMMessage(role=LLMRole.USER, content="hi")],
        ))
        self.assertEqual(payload["options"]["num_ctx"], 32768)
        self.assertNotIn("temperature", payload["options"])
        self.assertNotIn("keep_alive", payload)
        self.assertNotIn("think", payload)

        explicit_temperature = OllamaProvider("http://model.local")._payload(LLMRequest(
            model="qwen3.5:9b",
            messages=[LLMMessage(role=LLMRole.USER, content="hi")],
            temperature=0.5,
        ))
        self.assertEqual(explicit_temperature["options"]["temperature"], 0.5)

        explicit = OllamaProvider(
            "http://model.local",
            options={"num_ctx": 8192},
            context_window=32768,
        )._payload(LLMRequest(
            model="qwen3.5:9b",
            messages=[LLMMessage(role=LLMRole.USER, content="hi")],
        ))
        self.assertEqual(explicit["options"]["num_ctx"], 8192)

    def test_ollama_discovers_installed_models(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"models": [
                    {"name": "gemma4:12b", "capabilities": ["completion", "tools"],
                     "details": {"context_length": 262144}},
                    {"model": "qwen3.6:27b-q4_K_M", "capabilities": ["completion"],
                     "details": {"context_length": 262144}},
                    {"name": "qwen3-embedding:0.6b", "capabilities": ["embedding"],
                     "details": {"context_length": 32768}},
                    {"name": "gemma4:12b"},
                ]}

        class Client:
            def __init__(self, timeout):
                self.timeout = timeout

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return None

            def get(self, url):
                self.url = url
                return Response()

        original = httpx.Client
        httpx.Client = Client
        try:
            provider = OllamaProvider("http://model.local")
            self.assertEqual(provider.discover_models(), [
                ("gemma4:12b", 262144),
                ("qwen3.6:27b-q4_K_M", 262144),
            ])
        finally:
            httpx.Client = original

    def test_registry_refresh_uses_discovered_models(self):
        class DiscoveryProvider:
            def discover_models(self):
                return [("model-a", 8192), ("model-b", 4096)]

        registry = LLMRegistry()
        registry.register("local", DiscoveryProvider(), [
            ModelInfo(name="model-a", provider="local", context_window=8192),
            ModelInfo(name="stale", provider="local", context_window=4096),
        ], default=True)
        models = registry.refresh_models()
        self.assertEqual([item.name for item in models], ["model-a", "model-b"])
        self.assertEqual([item.context_window for item in models], [8192, 4096])
        self.assertTrue(all(item.available for item in models))
        self.assertEqual(registry.default_model(), "model-a")
        with self.assertRaises(ProviderError):
            registry.select("local", "stale")

    def test_configured_ollama_provider_options(self):
        settings = ServerSettings(
            default_llm_provider="local",
            llm_providers={
                "local": {
                    "type": "ollama",
                    "base_url": "http://model.local",
                    "models": ["model-a"],
                    "context_window": 4096,
                    "options": {"num_ctx": 8192, "top_p": 0.9},
                    "keep_alive": 0,
                    "think": False,
                },
            },
        )
        registry = build_provider_registry(settings)
        payload = registry.get("local")._payload(LLMRequest(
            model="model-a",
            messages=[LLMMessage(role=LLMRole.USER, content="hi")],
        ))
        self.assertEqual(payload["options"]["num_ctx"], 8192)
        self.assertEqual(payload["options"]["top_p"], 0.9)
        self.assertEqual(payload["keep_alive"], 0)
        self.assertIs(payload["think"], False)


class IntegrationStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
        apply_migrations(self.settings)
        self.database = database_from_settings(self.settings)
        self.registry = build_ownership_registry()

    def tearDown(self):
        self.tmp.cleanup()

    def test_plugin_registration_and_permissions(self):
        store = PluginStore(self.database, self.registry)
        plugin = store.register(PluginRegisterRequest(
            name="weather",
            version="1.0.0",
            entrypoint="example.weather:Plugin",
            permissions=("tools.register",),
        ))
        self.assertEqual(store.list_plugins()[0].plugin_id, plugin.plugin_id)
        self.assertTrue(store.set_enabled(plugin.plugin_id, False))
        with self.assertRaises(PluginError):
            store.register(PluginRegisterRequest(
                name="bad",
                version="1.0.0",
                entrypoint="bad:Plugin",
                permissions=("root.everything",),
            ))

    def test_generated_artifact_approval(self):
        store = GeneratedArtifactStore(self.database, self.registry)
        artifact = store.create(GeneratedArtifactCreate(
            name="summarizer",
            kind="agent",
            spec={"system_prompt": "summarize"},
        ))
        self.assertEqual(store.list_artifacts()[0].status, "proposed")
        self.assertTrue(store.approve(artifact.artifact_id, enable=True))
        self.assertEqual(store.list_artifacts()[0].status, "enabled")

    def test_notifications(self):
        store = NotificationStore(self.database, self.registry)
        notification = store.create(1, NotificationCreateRequest(title="Hi", body="Body"))
        self.assertEqual(store.list_for_user(1)[0].notification_id, notification.notification_id)
        self.assertTrue(store.mark_read(notification.notification_id, 1))
        self.assertTrue(store.list_for_user(1)[0].read)


class IntegrationApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = ServerSettings(data_dir=Path(self.tmp.name))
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
        self.tmp.cleanup()

    def test_models_plugins_generated_and_notifications(self):
        models = self.client.get("/api/v1/models")
        self.assertEqual(models.status_code, 200)
        self.assertEqual(models.json()[0]["name"], "echo")
        plugin = self.client.post("/api/v1/plugins", json={
            "name": "demo",
            "version": "1.0.0",
            "entrypoint": "demo:Plugin",
            "permissions": ["tools.register"],
        })
        self.assertEqual(plugin.status_code, 200)
        listed_plugins = self.client.get("/api/v1/plugins")
        self.assertEqual(listed_plugins.status_code, 200)
        artifact = self.client.post("/api/v1/generated", json={
            "name": "helper",
            "kind": "tool",
            "spec": {},
        })
        self.assertEqual(artifact.status_code, 200)
        approved = self.client.post(
            f"/api/v1/generated/{artifact.json()['artifact_id']}/approve",
            params={"enable": True},
        )
        self.assertEqual(approved.status_code, 200)
        notification = self.client.post("/api/v1/notifications", json={
            "title": "Hello",
            "body": "World",
        })
        self.assertEqual(notification.status_code, 200)
        listed = self.client.get("/api/v1/notifications")
        self.assertEqual(listed.status_code, 200)
        read = self.client.post(
            f"/api/v1/notifications/{notification.json()['notification_id']}/read"
        )
        self.assertEqual(read.status_code, 200)

    def test_models_report_unreachable_ollama_as_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            settings = ServerSettings(
                data_dir=Path(tmp),
                default_llm_provider="local",
                llm_providers={
                    "local": {
                        "type": "ollama",
                        "base_url": "http://127.0.0.1:1",
                        "models": ["qwen3.5:9b"],
                    },
                },
            )
            with TestClient(create_app(settings)) as client:
                client.post("/api/v1/auth/setup", json={
                    "username": "admin", "password": "password123",
                })
                client.post("/api/v1/auth/login", json={
                    "username": "admin", "password": "password123",
                })
                models: Response = client.get("/api/v1/models")
                self.assertEqual(models.status_code, 200)
                local = next(
                    item for item in models.json() if item["provider"] == "local"
                )
                self.assertFalse(local["available"])

                chat: Response = client.post("/api/v1/llm/chat", json={
                    "fallback": False,
                    "messages": [{"role": "user", "content": "hi"}],
                })
                self.assertEqual(chat.status_code, 502)
                self.assertEqual(
                    chat.json()["error"]["code"],
                    "integration.unavailable",
                )
                self.assertTrue(chat.json()["error"]["retryable"])

                selected: Response = client.post("/api/v1/models/select", json={
                    "provider": "missing",
                })
                self.assertEqual(selected.status_code, 502)
                self.assertEqual(
                    selected.json()["error"]["code"],
                    "integration.unavailable",
                )


if __name__ == "__main__":
    unittest.main()
