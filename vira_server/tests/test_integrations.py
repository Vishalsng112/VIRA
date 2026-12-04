"""LLM providers, plugins, generated artifacts, notifications and API tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from vira_server.api.app import create_app
from vira_server.api.persistence import apply_migrations, build_ownership_registry, database_from_settings
from vira_server.integrations.contracts import (
    GeneratedArtifactCreate,
    NotificationCreateRequest,
    PluginRegisterRequest,
)
from vira_server.integrations.providers import LLMRegistry, ProviderError, build_provider_registry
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


if __name__ == "__main__":
    unittest.main()
