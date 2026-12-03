"""Tool registry ownership and duplicate-name integrity."""
from __future__ import annotations

import unittest

from vira.tools.core.registry import DuplicateTool, ToolRegistry


class _Duck:
    def __init__(self, name: str = "duck") -> None:
        self.name = name


class ToolRegistryIntegrityTests(unittest.TestCase):
    def test_duplicate_qualified_tool_is_rejected(self):
        registry = ToolRegistry()
        registry.register(_Duck("one"), qualified_name="demo.tool", owner="a")
        with self.assertRaises(DuplicateTool):
            registry.register(_Duck("two"), qualified_name="demo.tool", owner="b")
        self.assertEqual(registry.get("demo.tool").name, "one")

    def test_explicit_replace_changes_the_owner(self):
        registry = ToolRegistry()
        registry.register(_Duck("one"), qualified_name="demo.tool", owner="a")
        registry.register(_Duck("two"), qualified_name="demo.tool",
                          owner="b", replace=True)
        self.assertEqual(registry.get("demo.tool").name, "two")
        self.assertFalse(registry.unregister("demo.tool", owner="a"))
        self.assertIsNotNone(registry.get("demo.tool"))
        self.assertTrue(registry.unregister("demo.tool", owner="b"))
        self.assertIsNone(registry.get("demo.tool"))

    def test_owner_can_only_remove_its_own_tool(self):
        registry = ToolRegistry()
        registry.register(_Duck("one"), qualified_name="demo.one", owner="a")
        registry.register(_Duck("two"), qualified_name="demo.two", owner="b")
        self.assertEqual(registry.remove_by_provider("a"), 0)
        self.assertIsNotNone(registry.get("demo.one"))
        registry.unregister("demo.one", owner="a")
        self.assertIsNone(registry.get("demo.one"))
        self.assertIsNotNone(registry.get("demo.two"))

    def test_version_changes_only_on_real_mutations(self):
        registry = ToolRegistry()
        self.assertEqual(registry.version, 0)
        registry.register(_Duck(), qualified_name="demo.tool")
        self.assertEqual(registry.version, 1)
        with self.assertRaises(DuplicateTool):
            registry.register(_Duck(), qualified_name="demo.tool")
        self.assertEqual(registry.version, 1)
        registry.unregister("demo.tool")
        self.assertEqual(registry.version, 2)


if __name__ == "__main__":
    unittest.main()
