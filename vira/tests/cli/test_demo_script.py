"""The demo script must keep working after tooling moves."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load_demo():
    spec = importlib.util.spec_from_file_location(
        "vira_demo_script", ROOT / "scripts" / "demo.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class DemoTests(unittest.TestCase):
    def test_safety_check_uses_the_current_database_validator(self):
        demo = _load_demo()
        self.assertTrue(demo.safety_check())


if __name__ == "__main__":
    unittest.main()
