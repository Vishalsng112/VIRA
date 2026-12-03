"""Plugin SDK, trust and quota conformance."""
import asyncio
import hashlib
import tempfile
import unittest
from pathlib import Path

from vira.api.kernel_integration import sensor_component
from vira.platform.kernel.scope import QuotaExceeded
from vira.integrations.plugins.manager import PluginManager
from vira.sdk.plugin_manifest import ManifestError, PluginManifest
from vira.sdk import Plugin, PluginManifest as SdkPluginManifest


class PluginSdkTests(unittest.IsolatedAsyncioTestCase):
    def test_sdk_exports_plugin_surface(self):
        self.assertIs(SdkPluginManifest, PluginManifest)
        self.assertTrue(hasattr(Plugin, "setup"))

    def test_manifest_requires_an_entrypoint(self):
        with self.assertRaises(ManifestError):
            PluginManifest(id="acme.test", name="Test", version="1.0.0").validate()

    async def test_discovery_ignores_loose_python_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "loose_plugin.py").write_text(
                "from vira.sdk import Plugin\n"
                "class LoosePlugin(Plugin):\n"
                "    pass\n",
                encoding="utf-8",
            )
            manager = PluginManager(str(root))
            self.assertEqual(manager.discover(), {})

    async def test_plugin_sensor_becomes_a_component(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = PluginManager(tmp)

            def factory(config, events):
                return None

            manager.register_sensor(
                "acme.demo", "demo", factory, {"interval": 1},
                event_types=["sensor.demo.state"])
            configs = manager.pending_sensors()
            self.assertEqual(len(configs), 1)
            component = sensor_component(configs[0])
            self.assertEqual(component.manifest.id, "sensor.plugin.acme.demo.demo")
            self.assertEqual(component.manifest.produces_events,
                             ("sensor.demo.state",))

    def test_manifest_trust_and_quota_fields(self):
        manifest = PluginManifest(
            id="acme.test", name="Test", version="1.0.0",
            entrypoint="plugin.py:Plugin",
            trust="sha256:" + "a" * 64,
            quotas={"max_tasks": 2},
        ).validate()
        self.assertEqual(manifest.quotas["max_tasks"], 2)
        self.assertEqual(manifest.as_dict()["trust"], manifest.trust)
        with self.assertRaises(ManifestError):
            PluginManifest(
                id="acme.bad", name="Bad", version="1.0.0",
                entrypoint="plugin.py:Plugin", trust="md5:nope").validate()

    async def test_trust_hash_and_task_quota(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root / "plugin.py"
            entry.write_text("class Plugin: pass\n", encoding="utf-8")
            digest = hashlib.sha256(entry.read_bytes()).hexdigest()
            manifest = PluginManifest(
                id="acme.test", name="Test", version="1.0.0",
                entrypoint="plugin.py:Plugin", directory=str(root),
                trust="sha256:" + digest, quotas={"max_tasks": 1},
            ).validate()
            PluginManager._check_trust(manifest)

            manager = PluginManager(str(root))
            manager._manifests[manifest.id] = manifest

            async def handler():
                await asyncio.sleep(0.01)

            task = manager.schedule(manifest.id, handler, 60)
            with self.assertRaises(QuotaExceeded):
                manager.schedule(manifest.id, handler, 60)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

            bad = PluginManifest(
                id="acme.bad", name="Bad", version="1.0.0",
                entrypoint="plugin.py:Plugin", directory=str(root),
                trust="sha256:" + "0" * 64,
            ).validate()
            with self.assertRaises(ManifestError):
                PluginManager._check_trust(bad)


if __name__ == "__main__":
    unittest.main()
