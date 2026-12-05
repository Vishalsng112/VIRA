"""Import boundaries and contract availability for the new server package."""

from __future__ import annotations

import ast
import importlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = ROOT

ALLOWED = {
    "core": set(),
    "platform": {"core"},
    "sdk": {"core", "tools"},
    "identity": {"core", "platform"},
    "security": {"core", "platform", "identity"},
    "knowledge": {"core", "platform", "identity"},
    "execution": {"core", "platform", "identity"},
    "devices": {"core", "platform", "security", "identity"},
    "tools": {"core", "platform", "security", "identity", "knowledge", "execution", "devices"},
    "integrations": {"core", "platform", "identity", "devices", "tools"},
    "agent": {"core", "platform", "security", "identity", "knowledge", "execution", "tools", "integrations"},
    "operations": {"core", "platform", "identity", "security", "knowledge", "execution", "devices", "tools", "integrations", "agent"},
    "evaluation": {"core", "platform", "identity", "security", "knowledge", "execution", "devices", "tools", "integrations", "agent", "operations"},
    "client_api": {"*"},
    "api": {"*"},
    "cli": {"*"},
    "tests": {"*"},
}


def _module_package(path: Path) -> str:
    relative = path.relative_to(PACKAGE_ROOT)
    return relative.parts[0]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("vira_server."):
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.startswith("vira_server."):
                found.add(node.module)
    return found


class ImportBoundaryTests(unittest.TestCase):
    def test_new_package_does_not_import_legacy_package(self):
        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            for name in _imports(path):
                self.assertFalse(
                    name == "vira" or name.startswith("vira."),
                    f"{path} imports legacy {name}",
                )

    def test_module_dependencies_follow_the_contract_order(self):
        for path in PACKAGE_ROOT.rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            if path in {PACKAGE_ROOT / "__init__.py", PACKAGE_ROOT / "__main__.py"}:
                continue
            source = _module_package(path)
            allowed = ALLOWED[source]
            if "*" in allowed:
                continue
            for name in _imports(path):
                target = name.split(".")[1]
                if target == source:
                    continue
                self.assertIn(
                    target,
                    allowed,
                    f"{path} imports {target}; allowed {sorted(allowed)}",
                )


class ContractAvailabilityTests(unittest.TestCase):
    def test_every_module_exposes_contracts(self):
        packages = [
            "core", "platform", "sdk", "identity", "security",
            "knowledge", "execution", "devices", "tools",
            "integrations", "agent", "operations", "evaluation",
            "client_api", "api", "cli",
        ]
        for package in packages:
            with self.subTest(package=package):
                module = importlib.import_module(f"vira_server.{package}.contracts")
                self.assertIsNotNone(module)

    def test_strict_model_rejects_unknown_fields(self):
        from vira_server.core.contracts import StrictModel
        from pydantic import ValidationError

        class Sample(StrictModel):
            value: int

        with self.assertRaises(ValidationError):
            Sample(value=1, unknown=True)


if __name__ == "__main__":
    unittest.main()
