"""Kernel paths resolve from the config file, not the process cwd."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from vira.platform.config.manager import ConfigManager
from vira.api.kernel_host import KernelHost


class KernelPathTests(unittest.TestCase):
    def test_relative_paths_use_the_config_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config.yaml"
            config.write_text("kernel:\n  plugins_dir: ./vira/integrations/plugins\n", encoding="utf-8")
            manager = ConfigManager(str(config))
            asyncio.run(manager.initialize())
            self.assertEqual(manager.base_dir, root)
            kernel = KernelHost(str(config))
            kernel.config_manager = manager
            self.assertEqual(
                Path(kernel._resolve_path("./vira/integrations/plugins")),
                root / "vira" / "integrations" / "plugins",
            )


if __name__ == "__main__":
    unittest.main()
