"""Composition, settings, lifecycle and module ordering tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from vira_server.api.composition import DEFAULT_MODULES
from vira_server.api.kernel_host import KernelHost
from vira_server.core.contracts import ComponentContext, Health, Manifest
from vira_server.platform.container import DependencyContainer, DependencyNotRegistered
from vira_server.platform.lifecycle import ComponentSupervisor, DuplicateComponent
from vira_server.platform.modules import ModuleDescriptor, ModuleGraphError, ordered_modules
from vira_server.platform.settings import ServerSettings, load_settings


class FakeComponent:
    def __init__(self, component_id: str) -> None:
        self.manifest = Manifest(id=component_id, kind="service")
        self.started = False
        self.stopped = False

    async def start(self, context: ComponentContext) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def health(self) -> Health:
        return Health(detail="ok" if self.started else "stopped")


class FailingComponent(FakeComponent):
    async def start(self, context: ComponentContext) -> None:
        raise RuntimeError("boom")


class ContainerTests(unittest.TestCase):
    def test_singleton_and_transient_factories(self):
        container = DependencyContainer()
        counter = {"value": 0}

        def make():
            counter["value"] += 1
            return counter["value"]

        container.register("single", lambda _: make(), singleton=True)
        container.register("transient", lambda _: make())
        self.assertEqual(container.resolve("single"), 1)
        self.assertEqual(container.resolve("single"), 1)
        self.assertEqual(container.resolve("transient"), 2)
        self.assertEqual(container.resolve("transient"), 3)

    def test_missing_dependency_raises(self):
        with self.assertRaises(DependencyNotRegistered):
            DependencyContainer().resolve("missing")


class SettingsTests(unittest.TestCase):
    def test_environment_overrides_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("server:\n  api_host: 0.0.0.0\n  api_port: 9000\n")
            settings = load_settings(path, {"VIRA_API_PORT": "9100"})
        self.assertEqual(settings.api_host, "0.0.0.0")
        self.assertEqual(settings.api_port, 9100)
        self.assertEqual(settings.config_path, path)

    def test_api_docs_environment_override(self):
        settings = load_settings(None, {"VIRA_API_DOCS_ENABLED": "true"})
        self.assertTrue(settings.api_docs_enabled)

    def test_approval_ttl_environment_override(self):
        settings = load_settings(None, {"VIRA_APPROVAL_TTL_SECONDS": "900"})
        self.assertEqual(settings.approval_ttl_seconds, 900)

    def test_logging_environment_overrides(self):
        settings = load_settings(None, {
            "VIRA_LOG_JSON": "true",
            "VIRA_ACCESS_LOG": "true",
            "VIRA_UVICORN_LOG_LEVEL": "debug",
        })
        self.assertTrue(settings.log_json)
        self.assertTrue(settings.access_log)
        self.assertEqual(settings.uvicorn_log_level, "debug")

    def test_trusted_proxies_environment_override(self):
        settings = load_settings(None, {
            "VIRA_TRUSTED_PROXIES": "127.0.0.1, 10.0.0.0/8",
        })
        self.assertEqual(
            settings.trusted_proxies,
            ("127.0.0.1", "10.0.0.0/8"),
        )

    def test_ollama_environment_overrides_provider(self):
        settings = load_settings(None, {
            "VIRA_OLLAMA_URL": "http://host.docker.internal:11434",
            "VIRA_OLLAMA_MODEL": "qwen3.5:9b",
        })
        self.assertEqual(settings.default_llm_provider, "local")
        local = settings.llm_providers["local"]
        self.assertEqual(local["base_url"], "http://host.docker.internal:11434")
        self.assertEqual(local["models"], ["qwen3.5:9b"])

    def test_knowledge_environment_overrides_merge_with_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(
                "server:\n"
                "  knowledge:\n"
                "    embedding_provider: ollama\n"
                "    embedding_timeout_seconds: 12\n",
                encoding="utf-8",
            )
            settings = load_settings(path, {
                "VIRA_EMBEDDING_BASE_URL": "http://embed.example:11434",
                "VIRA_EMBEDDING_MODEL": "embed-test",
                "VIRA_RERANKER_BASE_URL": "http://rerank.example:11434",
                "VIRA_RERANKER_MODEL": "rerank-test",
            })
        self.assertEqual(settings.knowledge.embedding_provider, "ollama")
        self.assertEqual(settings.knowledge.embedding_timeout_seconds, 12)
        self.assertEqual(
            settings.knowledge.embedding_base_url,
            "http://embed.example:11434",
        )
        self.assertEqual(settings.knowledge.embedding_model, "embed-test")
        self.assertEqual(
            settings.knowledge.reranker_base_url,
            "http://rerank.example:11434",
        )
        self.assertEqual(settings.knowledge.reranker_model, "rerank-test")

    def test_defaults_are_container_safe(self):
        settings = ServerSettings()
        self.assertEqual(settings.api_host, "127.0.0.1")
        self.assertEqual(str(settings.data_dir), "/data")


class ModuleOrderTests(unittest.TestCase):
    def test_default_module_graph_is_ordered(self):
        names = [module.name for module in ordered_modules(DEFAULT_MODULES)]
        self.assertEqual(names[0], "core")
        self.assertLess(names.index("identity"), names.index("security"))
        self.assertLess(names.index("tools"), names.index("agent"))
        self.assertEqual(names[-1], "cli")

    def test_cycle_is_rejected(self):
        modules = [
            ModuleDescriptor("a", ("b",)),
            ModuleDescriptor("b", ("a",)),
        ]
        with self.assertRaises(ModuleGraphError):
            ordered_modules(modules)

    def test_unknown_dependency_is_rejected(self):
        with self.assertRaises(ModuleGraphError):
            ordered_modules([ModuleDescriptor("a", ("missing",))])


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_and_stop_are_ordered(self):
        supervisor = ComponentSupervisor()
        first = FakeComponent("first")
        second = FakeComponent("second")
        supervisor.register(first)
        supervisor.register(second)
        await supervisor.start_all()
        self.assertTrue(first.started)
        self.assertTrue(second.started)
        await supervisor.stop_all()
        self.assertTrue(first.stopped)
        self.assertTrue(second.stopped)

    async def test_duplicate_component_is_rejected(self):
        supervisor = ComponentSupervisor()
        supervisor.register(FakeComponent("same"))
        with self.assertRaises(DuplicateComponent):
            supervisor.register(FakeComponent("same"))

    async def test_failed_start_rolls_back_started_components(self):
        supervisor = ComponentSupervisor()
        first = FakeComponent("first")
        supervisor.register(first)
        supervisor.register(FailingComponent("failing"))
        with self.assertRaises(RuntimeError):
            await supervisor.start_all()
        self.assertTrue(first.stopped)


class KernelHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_host_builds_starts_and_stops(self):
        component = FakeComponent("demo")
        modules = [
            ModuleDescriptor("core"),
            ModuleDescriptor(
                "demo",
                ("core",),
                factory=lambda _: component,
                component=True,
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            host = KernelHost(ServerSettings(data_dir=Path(tmp)), modules)
            await host.boot()
            self.assertTrue(host.is_started())
            self.assertIs(host.module("demo"), component)
            self.assertIs(host.resolve("platform"), host.platform)
            self.assertIn("demo", host.health())
            self.assertIsNotNone(host.health_report())
            self.assertTrue(component.started)
            await host.shutdown()
            self.assertFalse(host.is_started())
            self.assertTrue(component.stopped)

    async def test_host_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = KernelHost(
                ServerSettings(data_dir=Path(tmp)),
                [ModuleDescriptor("core")],
            )
            await host.boot()
            await host.boot()
            self.assertTrue(host.is_started())
            await host.shutdown()


class ComposeSandboxTests(unittest.TestCase):
    def test_compose_services_have_sandbox_socket_access(self):
        root = Path(__file__).resolve().parents[2]
        for name in (
            "compose.yaml",
            "compose.release.yaml",
            "compose.host-ollama.yaml",
            "compose.release.host-ollama.yaml",
        ):
            with self.subTest(compose=name):
                data = yaml.safe_load(
                    (root / "deploy" / name).read_text(encoding="utf-8")
                )
                for service in ("vira", "worker"):
                    definition = data["services"][service]
                    self.assertIn(
                        "/var/run/docker.sock:/var/run/docker.sock",
                        definition["volumes"],
                    )
                    self.assertIn(
                        "${VIRA_DOCKER_GID:-0}",
                        definition["group_add"],
                    )


if __name__ == "__main__":
    unittest.main()
