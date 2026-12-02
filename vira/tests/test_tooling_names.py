"""Guard against unqualified tool names after the tooling migration.

The Pydantic-first migration made `namespace.tool` the only valid reference in
configuration, agent definitions, prompts and plugin examples. Short legacy
names were the cause of a real approval-policy regression, so this test treats
them as errors rather than aliases.
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

import yaml

from vira.tooling.servers import all_tools
from vira.tooling.servers.workspace.sandbox import SandboxTool

ROOT = Path(__file__).resolve().parents[2]
DEFINITIONS_DIR = ROOT / "vira" / "agent" / "definitions"
EXAMPLE_PLUGINS = ROOT / "examples" / "plugins"

LEGACY_SHORT_NAMES = {
    "sandbox", "filesystem", "web_search", "web_browse", "database_query",
    "rag_search", "knowledge_search", "insights", "context", "chat_statistics",
}

# Namespaces owned by VIRA. A reference in one of these must resolve to a real
# tool; external MCP/plugin namespaces are allowed because their tools are not
# known to this repository.
BUILTIN_NAMESPACES = {
    tool.qualified_name().split(".", 1)[0] for tool in [*all_tools(), SandboxTool]
}

_QUALIFIED = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*\.[A-Za-z0-9_.-]+$")


def _config_references(config: dict):
    for index, agent in enumerate(config.get("agents") or []):
        base = f"agents[{index}].config"
        agent_config = agent.get("config") or {}
        tools = agent_config.get("tools") or {}
        for key in ("expose", "pinned"):
            for item_index, value in enumerate(tools.get(key) or []):
                yield f"{base}.tools.{key}[{item_index}]", value
        for name in (agent_config.get("tool_timeouts") or {}):
            yield f"{base}.tool_timeouts.{name}", name
        for item_index, item in enumerate(agent_config.get("context_tools") or []):
            value = item.get("name") if isinstance(item, dict) else item
            yield f"{base}.context_tools[{item_index}]", value


def _definition_references():
    for path in sorted(DEFINITIONS_DIR.glob("*.md")):
        parts = path.read_text(encoding="utf-8").split("---", 2)
        if len(parts) < 3:
            continue
        metadata = yaml.safe_load(parts[1]) or {}
        for index, value in enumerate(metadata.get("expose") or []):
            yield f"{path.relative_to(ROOT)} expose[{index}]", value


def _example_plugin_tools():
    """Return (declared qualified names, literal tool references)."""
    declared = set()
    referenced = []
    for path in sorted(EXAMPLE_PLUGINS.glob("*/plugin.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                attrs = {}
                for statement in node.body:
                    if not isinstance(statement, ast.Assign):
                        continue
                    if not isinstance(statement.value, ast.Constant):
                        continue
                    if not isinstance(statement.value.value, str):
                        continue
                    for target in statement.targets:
                        if isinstance(target, ast.Name):
                            attrs[target.id] = statement.value.value
                if attrs.get("namespace") and attrs.get("name"):
                    declared.add(f"{attrs['namespace']}.{attrs['name']}")
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg != "expose":
                    continue
                if not isinstance(keyword.value, (ast.List, ast.Tuple)):
                    continue
                for index, item in enumerate(keyword.value.elts):
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        referenced.append(
                            (f"{path.relative_to(ROOT)} expose[{index}]", item.value)
                        )
    return declared, referenced


def _is_glob(value: str) -> bool:
    return "*" in value


class ToolNameGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = yaml.safe_load(
            (ROOT / "config.yaml").read_text(encoding="utf-8")
        )
        # SandboxTool needs a manager instance, so it is exported separately
        # from the stateless domain packs.
        cls.builtin_tools = {
            tool.qualified_name() for tool in [*all_tools(), SandboxTool]
        }
        cls.example_tools, cls.example_references = _example_plugin_tools()

    def _assert_reference(self, location: str, value) -> None:
        self.assertIsInstance(value, str, f"{location}: tool reference must be a string")
        value = value.strip()
        self.assertTrue(value, f"{location}: empty tool reference")
        self.assertEqual(value, value.strip(), f"{location}: surrounding whitespace")
        self.assertNotIn(value.lower(), LEGACY_SHORT_NAMES,
                         f"{location}: use a qualified tool name, not legacy {value!r}")
        if _is_glob(value):
            return
        self.assertRegex(value, _QUALIFIED,
                         f"{location}: expected namespace.tool, got {value!r}")

    def test_guard_rejects_legacy_and_unqualified_names(self):
        for value in ("sandbox", "web_search", "web search", "tools."):
            with self.subTest(value=value):
                with self.assertRaises(AssertionError):
                    self._assert_reference("test.reference", value)

    def test_config_references_are_qualified(self):
        references = list(_config_references(self.config))
        self.assertTrue(references, "expected at least one tool reference in config.yaml")
        for location, value in references:
            with self.subTest(location=location):
                self._assert_reference(location, value)

    def test_agent_definition_references_are_qualified(self):
        references = list(_definition_references())
        self.assertTrue(references, "expected tool references in agent definitions")
        for location, value in references:
            with self.subTest(location=location):
                self._assert_reference(location, value)

    def test_example_plugins_declare_and_reference_qualified_names(self):
        self.assertGreaterEqual(len(self.example_tools), 3, "expected example tools")
        self.assertTrue(self.example_references, "expected example agent tool references")
        for location, value in self.example_references:
            with self.subTest(location=location):
                self._assert_reference(location, value)
                self.assertIn(value, self.example_tools,
                              f"{location}: {value!r} is not declared by an example plugin")

    def test_builtin_references_resolve_to_real_tools(self):
        references = list(_config_references(self.config)) + list(_definition_references())
        for location, value in references:
            with self.subTest(location=location):
                if _is_glob(value):
                    continue
                namespace = value.split(".", 1)[0]
                if namespace in BUILTIN_NAMESPACES:
                    self.assertIn(value, self.builtin_tools,
                                  f"{location}: unknown built-in tool {value!r}")


if __name__ == "__main__":
    unittest.main()
